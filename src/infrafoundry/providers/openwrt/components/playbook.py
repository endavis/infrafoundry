"""Builders for the generated ``openwrt.yml`` playbook.

The playbook is built as Python dicts and dumped with ``yaml.safe_dump``, never from a
text template, so a user value cannot break the YAML or inject a task.

Shape of a run (one play against the inventory's single device):

1. Preflight: fail when UCI changes are already pending, so a run never commits
   someone else's staged edits.
2. A block of staging tasks (``community.openwrt.uci``, ``replace: false``), one per
   resource, named ``infrafoundry|<type>|<name>`` and tagged with the resource name.
3. In the same block, outside check mode and only when something was staged, the
   commit tail: replay the staged changes into an rpcd session, ``ubus call uci apply``
   with rollback, reconnect, then ``ubus call uci confirm``. A device that cannot be
   reached afterwards reverts by itself after the timeout.
4. A rescue that reverts the staging when the apply was not reached, reports
   ``INFRAFOUNDRY_ROLLBACK_PENDING`` when the device did not confirm, and reports an unknown
   result when the connection was lost during the confirm. A change the device confirmed is
   never reported as rolled back: the session cleanup after it ignores a lost connection.

A ``glinet.host_allowlist`` resource does not take this path. Its tasks go in a block of
their own, ahead of the preflight, and use the plain ``uci`` CLI over ``ansible.builtin.raw``:
a read, a ``debug`` task that reports the before/after (it also plans in check mode), and,
outside check mode and only when the list differs, a delete, ``add_list`` per host and
``uci commit`` that reverts itself on failure. It needs neither ucode nor the ubus rollback.
A run with only such resources renders no generic block at all.

A CLI call has no ubus session, so the tail creates one, grants it the uci scope and
replays the CLI-staged changes into it with a ucode helper (``files/handover.uc``)
through the ubus ``uci`` API, then applies in that session. Copying the staged files into
the session's save dir does not work on stock OpenWrt 25.12: rpcd no longer names that
directory after the session id and does not expose it.
"""

from __future__ import annotations

import json
import shlex
from importlib import resources
from typing import Any

import yaml

from ..schema import SPECS, Desired, mac_variants
from ..settings import OpenWrtSettings

TASK_PREFIX = "infrafoundry"
ROLLBACK_MARKER = "INFRAFOUNDRY_ROLLBACK_PENDING"
PLAYBOOK_NAME = "openwrt.yml"
CONFIGS = ("network", "dhcp", "firewall")
DIFF_KEY = "infrafoundry_diff"
"""Key of the ``debug`` message that carries a plain-uci resource's before/after."""
SESSION_GRACE = 300
"""Seconds the rpcd session outlives the rollback timeout."""

UCI = "community.openwrt.uci"
RAW = "ansible.builtin.raw"
COPY = "community.openwrt.copy"
HELPER_PATH = "/tmp/infrafoundry-handover-{{ infrafoundry_session | default('none') }}.uc"  # nosec B108  # device path named after the random session id
"""Where the replay helper is placed on the device for the duration of the run.

Named after the rpcd session id (32 random hex characters, validated when the
session is created), so the path in the device's shared /tmp is not predictable.
Before a session exists the name resolves to ``-none``, which nothing created.
"""
_ALWAYS = ["always"]
_NOT_CHECK = "not ansible_check_mode"
_APPLIED = "(infrafoundry_applied | default(false) | bool)"
_CONFIRMED = "(infrafoundry_confirmed | default(false) | bool)"
_CONFIRM_UNKNOWN = "(infrafoundry_confirm.unreachable | default(false) | bool)"
_SESSION_RE = "^[0-9a-f]{32}$"


def task_name(item: Desired) -> str:
    """Return the task name that identifies a resource in the run's JSON output."""
    if item.absent:
        return f"{TASK_PREFIX}|absent|{item.type_name}|{item.name}"
    return f"{TASK_PREFIX}|{item.type_name}|{item.name}"


def staging_task(item: Desired) -> dict[str, Any]:
    """Return the task that sets one resource's options without replacing the section."""
    spec = item.spec
    args: dict[str, Any] = {
        "command": "section",
        "config": spec.config,
        "type": spec.section_type,
        "value": dict(item.values),
        "replace": False,
    }
    if spec.named:
        args["name"] = item.key
    else:
        args["find"] = {spec.find_option: item.key}
    return {"name": task_name(item), UCI: args, "tags": [item.name]}


def absent_task(item: Desired) -> dict[str, Any]:
    """Return the task that deletes one resource's section when it exists."""
    spec = item.spec
    args: dict[str, Any] = {"command": "absent", "config": spec.config, "type": spec.section_type}
    if spec.named:
        args["section"] = item.key
    else:
        args["find"] = {spec.find_option: item.key}
    return {"name": task_name(item), UCI: args, "tags": [item.name]}


def lease_guard_tasks(item: Desired, index: int) -> list[dict[str, Any]]:
    """Return the guards that fail the run when a lease cannot be matched safely.

    A ``find`` by MAC adopts a lease made in the vendor UI. It fails when more than one
    ``host`` section carries the MAC, or when one carries the other-case form of it
    (``uci`` compares strings exactly, so it would create a second lease).
    """
    mac = item.key
    guards: list[dict[str, Any]] = []
    checks: list[tuple[str, str, str]] = [("duplicate", mac, "> 1")]
    for position, variant in enumerate(v for v in mac_variants(mac) if v != mac):
        checks.append((f"case-{position}", variant, "> 0"))
    for label, value, condition in checks:
        register = f"infrafoundry_guard_{index}_{label.replace('-', '_')}"
        guards.append(
            {
                "name": f"{TASK_PREFIX}|guard|{item.name}|{label}",
                UCI: {
                    "command": "find_all",
                    "config": "dhcp",
                    "type": "host",
                    "find": {"mac": value},
                },
                "register": register,
                "changed_when": False,
                "tags": [item.name],
            }
        )
        message = (
            f"more than one dhcp host section has MAC {mac}; remove the duplicates first"
            if label == "duplicate"
            else f"a dhcp host section already has MAC {value}, the other-case form of {mac}; "
            "use one spelling"
        )
        guards.append(
            {
                "name": f"{TASK_PREFIX}|guard|{item.name}|{label}-fail",
                "ansible.builtin.fail": {"msg": message},
                "when": f"({register}.result_list | default([])) | length {condition}",
                "tags": [item.name],
            }
        )
    return guards


def _pending_var(config: str) -> str:
    """The Ansible variable holding ``config``'s pending changes.

    Ansible variable names take no ``-``, and GL.iNet's ``oui-httpd`` config has one.
    """
    return f"infrafoundry_pending_{config.replace('-', '_')}"


def preflight_tasks(configs: tuple[str, ...] = CONFIGS) -> list[dict[str, Any]]:
    """Return the tasks that refuse to run when UCI changes are already pending."""
    tasks: list[dict[str, Any]] = [
        {
            "name": f"{TASK_PREFIX}|preflight|{config}",
            UCI: {"command": "changes", "config": config},
            "register": _pending_var(config),
            "changed_when": False,
            "tags": list(_ALWAYS),
        }
        for config in configs
    ]
    pending = " or ".join(
        f"(({_pending_var(config)}.changes | default({{}})) | length > 0)" for config in configs
    )
    tasks.append(
        {
            "name": f"{TASK_PREFIX}|preflight|fail",
            "ansible.builtin.fail": {
                "msg": "UCI changes are already pending on the device "
                f"({', '.join(configs)}); commit or revert them before this run"
            },
            "when": pending,
            "tags": list(_ALWAYS),
        }
    )
    return tasks


def _ubus(method: str, payload: str) -> str:
    return f"ubus call {method} '{payload}'"


def _session_payload(extra: str = "") -> str:
    return '{"ubus_rpc_session":"{{ infrafoundry_session }}"' + extra + "}"


def _helper_content() -> str:
    """Return the replay helper's source, wrapped so Jinja leaves it untouched."""
    source = (
        resources.files("infrafoundry.providers.openwrt")
        .joinpath("files", "handover.uc")
        .read_text(encoding="utf-8")
    )
    return "{% raw %}" + source + "{% endraw %}"


def _remove_helper() -> dict[str, Any]:
    return {
        "name": f"{TASK_PREFIX}|commit|remove-helper",
        RAW: f"rm -f {HELPER_PATH}",
        "changed_when": False,
        "failed_when": False,
        "ignore_unreachable": True,
    }


def _raw(name: str, command: str, **extra: Any) -> dict[str, Any]:
    task: dict[str, Any] = {"name": f"{TASK_PREFIX}|commit|{name}", RAW: command}
    task.update(extra)
    return task


def commit_tail(settings: OpenWrtSettings) -> list[dict[str, Any]]:
    """Return the tasks that commit the staged changes with rollback and confirm them.

    Args:
        settings: Supplies the rollback timeout and the reconnect timeout.
    """
    timeout = settings.rollback_timeout
    grant = (
        '{"ubus_rpc_session":"{{ infrafoundry_session }}","scope":"uci",'
        '"objects":[["*","read"],["*","write"]]}'
    )
    apply_payload = _session_payload(f',"rollback":true,"timeout":{timeout}')
    inner: list[dict[str, Any]] = [
        _raw(
            "create-session",
            "ubus call session create "
            f"'{{\"timeout\":{timeout + SESSION_GRACE}}}' | jsonfilter -e @.ubus_rpc_session",
            register="infrafoundry_session_raw",
            changed_when=False,
            failed_when=(
                "(infrafoundry_session_raw.stdout | default('') | trim) "
                f"is not match('{_SESSION_RE}')"
            ),
        ),
        {
            "name": f"{TASK_PREFIX}|commit|remember-session",
            "ansible.builtin.set_fact": {
                "infrafoundry_session": "{{ infrafoundry_session_raw.stdout | trim }}"
            },
        },
        _raw("grant-session", _ubus("session grant", grant), changed_when=False),
        {
            "name": f"{TASK_PREFIX}|commit|copy-helper",
            COPY: {"content": _helper_content(), "dest": HELPER_PATH, "mode": "0600"},
        },
        _raw(
            "replay-staged",
            # The helper removes itself before the apply: once the apply runs the
            # device may be unreachable, so a later cleanup step may never run.
            f"ucode {HELPER_PATH} {{{{ infrafoundry_session }}}} {','.join(CONFIGS)}; "
            f"rc=$?; rm -f {HELPER_PATH}; exit $rc",
        ),
        _raw(
            "apply-with-rollback",
            _ubus("uci apply", apply_payload),
            register="infrafoundry_apply",
            ignore_unreachable=True,
            failed_when=False,
        ),
        {
            "name": f"{TASK_PREFIX}|commit|record-apply",
            "ansible.builtin.set_fact": {
                "infrafoundry_applied": "{{ (infrafoundry_apply.unreachable | default(false)) "
                "or ((infrafoundry_apply.rc | default(1)) == 0) }}"
            },
        },
        {
            "name": f"{TASK_PREFIX}|commit|apply-failed",
            "ansible.builtin.fail": {
                "msg": "ubus uci apply did not run; nothing was committed: "
                "{{ infrafoundry_apply.stderr | default('') | trim }}"
            },
            "when": "not (infrafoundry_applied | bool)",
        },
        {
            "name": f"{TASK_PREFIX}|commit|use-new-address",
            "ansible.builtin.set_fact": {"ansible_host": "{{ infrafoundry_reconnect_host }}"},
            "when": "infrafoundry_reconnect_host is defined",
        },
        {
            "name": f"{TASK_PREFIX}|commit|reset-connection",
            "ansible.builtin.meta": "reset_connection",
        },
        {
            "name": f"{TASK_PREFIX}|commit|wait-for-device",
            "community.openwrt.wait_for_connection": {
                "timeout": settings.reconnect_timeout,
                "connect_timeout": settings.connect_timeout,
            },
        },
        # ``ignore_unreachable`` keeps the host in the play when the connection drops during
        # the confirm, so the next two tasks can tell "confirmed" from "result unknown".
        _raw(
            "confirm",
            _ubus("uci confirm", _session_payload()),
            register="infrafoundry_confirm",
            ignore_unreachable=True,
        ),
        {
            "name": f"{TASK_PREFIX}|commit|record-confirm",
            "ansible.builtin.set_fact": {"infrafoundry_confirmed": True},
            "when": "not (infrafoundry_confirm.unreachable | default(false))",
        },
        {
            "name": f"{TASK_PREFIX}|commit|confirm-unknown",
            "ansible.builtin.fail": {
                "msg": "the connection was lost while the device was asked to confirm; whether "
                "it confirmed is unknown, and it reverts the change by itself unless it did"
            },
            "when": "infrafoundry_confirm.unreachable | default(false)",
        },
        # The change is confirmed here: a lost connection must not fail the run.
        _raw(
            "destroy-session",
            _ubus("session destroy", _session_payload()),
            changed_when=False,
            failed_when=False,
            ignore_unreachable=True,
        ),
    ]
    return [
        {
            "name": f"{TASK_PREFIX}|commit|detect-staged",
            RAW: "for c in " + " ".join(CONFIGS) + "; do if [ -s /tmp/.uci/$c ]; then echo $c; fi; "
            "done; true",
            "register": "infrafoundry_staged_raw",
            "changed_when": False,
            "when": _NOT_CHECK,
            "tags": list(_ALWAYS),
        },
        {
            "name": f"{TASK_PREFIX}|commit|staged",
            "ansible.builtin.set_fact": {
                "infrafoundry_staged": "{{ infrafoundry_staged_raw.stdout_lines | default([]) }}"
            },
            "when": _NOT_CHECK,
            "tags": list(_ALWAYS),
        },
        {
            "name": f"{TASK_PREFIX}|commit|tail",
            "block": inner,
            "always": [_remove_helper()],
            "when": f"{_NOT_CHECK} and ((infrafoundry_staged | default([])) | length > 0)",
            "tags": list(_ALWAYS),
        },
    ]


def rescue_tasks(settings: OpenWrtSettings) -> list[dict[str, Any]]:
    """Return the rescue: revert unapplied staging, or report what the device will do."""
    guard = f"{_NOT_CHECK} and not {_APPLIED}"
    return [
        {
            "name": f"{TASK_PREFIX}|rescue|revert-staged",
            UCI: {"command": "revert", "config": "{{ item }}"},
            "loop": list(CONFIGS),
            "when": guard,
            "ignore_errors": True,
            "ignore_unreachable": True,
            "tags": list(_ALWAYS),
        },
        {
            "name": f"{TASK_PREFIX}|rescue|revert-session",
            RAW: _ubus("uci revert", _session_payload(',"config":"{{ item }}"')),
            "loop": list(CONFIGS),
            "when": f"{guard} and infrafoundry_session is defined",
            "ignore_errors": True,
            "ignore_unreachable": True,
            "tags": list(_ALWAYS),
        },
        {
            "name": f"{TASK_PREFIX}|rescue|destroy-session",
            RAW: _ubus("session destroy", _session_payload()),
            "when": f"{guard} and infrafoundry_session is defined",
            "ignore_errors": True,
            "ignore_unreachable": True,
            "tags": list(_ALWAYS),
        },
        {**_remove_helper(), "name": f"{TASK_PREFIX}|rescue|remove-helper", "tags": list(_ALWAYS)},
        {
            "name": f"{TASK_PREFIX}|rescue|rollback-pending",
            "ansible.builtin.fail": {
                "msg": f"{ROLLBACK_MARKER}: the device did not confirm within "
                f"{settings.rollback_timeout} s and reverts the change by itself"
            },
            "when": f"{_APPLIED} and not {_CONFIRMED} and not {_CONFIRM_UNKNOWN}",
            "tags": list(_ALWAYS),
        },
        {
            "name": f"{TASK_PREFIX}|rescue|confirm-unknown",
            "ansible.builtin.fail": {
                "msg": "the connection was lost while the device was asked to confirm; whether "
                "it confirmed is unknown, and it reverts the change by itself unless it did"
            },
            "when": f"{_APPLIED} and not {_CONFIRMED} and {_CONFIRM_UNKNOWN}",
            "tags": list(_ALWAYS),
        },
        {
            "name": f"{TASK_PREFIX}|rescue|failed-after-confirm",
            "ansible.builtin.fail": {
                "msg": "the device confirmed the change and keeps it; a later step failed: "
                "{{ ansible_failed_result.msg | default('') }}"
            },
            "when": f"{_APPLIED} and {_CONFIRMED}",
            "tags": list(_ALWAYS),
        },
        {
            "name": f"{TASK_PREFIX}|rescue|failed-before-apply",
            "ansible.builtin.fail": {
                "msg": "the run failed before the change was applied; staged changes were "
                "reverted: {{ ansible_failed_result.msg | default('') }}"
            },
            "when": f"not {_APPLIED}",
            "tags": list(_ALWAYS),
        },
    ]


def _allowlist_changed(register: str, entries: tuple[str, ...]) -> str:
    """Return the Jinja condition that is true when the device's list differs from ``entries``.

    ``uci get`` prints a list option as one space-separated line, so the comparison splits
    on whitespace (which also drops carriage returns) and is sensitive to order.
    """
    return f"(({register}.stdout | default('')) | trim).split() != {json.dumps(list(entries))}"


def _allow_raw(item: Desired, step: str, command: str, **extra: Any) -> dict[str, Any]:
    task: dict[str, Any] = {
        "name": f"{TASK_PREFIX}|host-allowlist|{item.name}|{step}",
        RAW: command,
        "tags": [item.name],
    }
    task.update(extra)
    return task


def host_allowlist_tasks(item: Desired, index: int) -> list[dict[str, Any]]:
    """Return the block that sets a device's admin page host allowlist with the ``uci`` CLI.

    The tasks use ``ansible.builtin.raw``, so they need neither ucode nor the ubus rollback
    (GL.iNet firmware based on OpenWrt 21.02 has no ucode). The change cannot cut the
    management connection, so a failed edit is reverted inline instead.

    Args:
        item: The ``glinet.host_allowlist`` resource.
        index: Its position in the run, to make the register names unique.
    """
    spec = item.spec
    config = spec.config
    option = f"{config}.{item.key}.{spec.list_option}"
    guard = f"infrafoundry_allowlist_{index}_guard"
    pending = f"infrafoundry_allowlist_{index}_pending"
    current = f"infrafoundry_allowlist_{index}_current"
    read_only: dict[str, Any] = {"check_mode": False, "changed_when": False}
    changed = _allowlist_changed(current, item.entries)
    apply_when = f"{_NOT_CHECK} and ({changed})"
    adds = " && ".join(f"uci add_list {shlex.quote(f'{option}={host}')}" for host in item.entries)
    apply_command = (
        f"{{ uci -q delete {shlex.quote(option)} || [ $? -eq 1 ]; }} && {adds} "
        f"&& uci commit {shlex.quote(config)} "
        f"|| {{ rc=$?; uci -q revert {shlex.quote(config)}; exit $rc; }}"
    )
    tasks: list[dict[str, Any]] = [
        _allow_raw(
            item,
            "guard",
            f"uci -q get {shlex.quote(f'{config}.{item.key}')}",
            register=guard,
            failed_when=False,
            **read_only,
        ),
        {
            "name": f"{TASK_PREFIX}|host-allowlist|{item.name}|guard-missing",
            "ansible.builtin.fail": {
                "msg": f"device has no {config}.{item.key} section (not a GL.iNet firmware); "
                f"{spec.type_name} needs it"
            },
            "when": f"{guard}.rc | default(0) == 1",
            "tags": [item.name],
        },
        {
            "name": f"{TASK_PREFIX}|host-allowlist|{item.name}|guard-error",
            "ansible.builtin.fail": {
                "msg": f"could not run uci on the device (rc {{{{ {guard}.rc }}}}): "
                f"{{{{ {guard}.stderr | default('') | trim }}}}"
            },
            "when": f"{guard}.rc | default(0) not in [0, 1]",
            "tags": [item.name],
        },
        _allow_raw(
            item,
            "preflight",
            f"uci -q changes {shlex.quote(config)}",
            register=pending,
            **read_only,
        ),
        {
            "name": f"{TASK_PREFIX}|host-allowlist|{item.name}|preflight-fail",
            "ansible.builtin.fail": {
                "msg": f"UCI changes are already pending on the device ({config}); "
                "commit or revert them before this run"
            },
            "when": f"({pending}.stdout | default('') | trim) | length > 0",
            "tags": [item.name],
        },
        _allow_raw(
            item,
            "read",
            f"uci -q get {shlex.quote(option)} || [ $? -eq 1 ]",
            register=current,
            **read_only,
        ),
        {
            "name": task_name(item),
            "ansible.builtin.debug": {
                "msg": {
                    DIFF_KEY: {
                        "before": {
                            spec.list_option: f"{{{{ {current}.stdout | default('') | trim }}}}"
                        },
                        "after": {spec.list_option: " ".join(item.entries)},
                    }
                }
            },
            "changed_when": changed,
            "tags": [item.name],
        },
        _allow_raw(item, "apply", apply_command, when=apply_when),
    ]
    if spec.reload_service is not None:
        tasks.append(
            _allow_raw(
                item,
                "reload",
                f"/etc/init.d/{shlex.quote(spec.reload_service)} reload",
                when=apply_when,
            )
        )
    return tasks


def uses_modules(items: list[Desired]) -> bool:
    """Return whether the run renders the generic block, which needs the ucode modules.

    Args:
        items: Objects to stage or delete.
    """
    plain = [item for item in items if item.spec.plain_uci]
    return len(plain) < len(items) or not plain


def build_playbook(settings: OpenWrtSettings, items: list[Desired]) -> list[dict[str, Any]]:
    """Return the play for one run.

    Args:
        settings: Device settings (rollback timeout).
        items: Objects to stage or delete, in run order.
    """
    order = {name: index for index, name in enumerate(SPECS)}
    ordered = sorted(items, key=lambda i: (i.absent, order[i.type_name]))
    plain = [item for item in ordered if item.spec.plain_uci]
    if any(item.absent for item in plain):
        # The schema rejects ``absent`` on these types; never render a delete for one.
        raise ValueError("a plain-uci item cannot be absent")
    allowlist_blocks: list[dict[str, Any]] = [
        {
            "name": f"{TASK_PREFIX}|host-allowlist|{item.name}",
            "block": host_allowlist_tasks(item, index),
            "tags": [item.name],
        }
        for index, item in enumerate(ordered)
        if item.spec.plain_uci
    ]
    tasks: list[dict[str, Any]] = list(allowlist_blocks)
    if uses_modules(ordered):
        staging: list[dict[str, Any]] = []
        for index, item in enumerate(ordered):
            if item.spec.plain_uci:
                continue
            if item.absent:
                staging.append(absent_task(item))
                continue
            if item.type_name == "dhcp.host":
                staging.extend(lease_guard_tasks(item, index))
            staging.append(staging_task(item))
        block: dict[str, Any] = {
            "name": f"{TASK_PREFIX}|run",
            "block": [*staging, *commit_tail(settings)],
            "rescue": rescue_tasks(settings),
        }
        tasks.extend([*preflight_tasks(), block])
    return [
        {
            "name": "infrafoundry openwrt",
            "hosts": "all",
            "gather_facts": False,
            "tasks": tasks,
        }
    ]


def dump_playbook(play: list[dict[str, Any]]) -> str:
    """Render the play as YAML text."""
    return yaml.safe_dump(play, sort_keys=False, width=100)
