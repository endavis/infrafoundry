"""Plan and apply corosync link changes (#1830, #2187).

Apply follows Proxmox's "Adding Redundant Links" procedure: re-plan, read
``/etc/pve/corosync.conf`` on one node, build and check the new text, write it with a
checksum guard and a backup, then poll until the cluster is quorate and every link is up.

corosync ignores an address changed in place, so a re-address is two writes: remove the link,
wait until every node has taken that over, add the link again. A removal is the first write
only. Before each of these writes every node is asked for its running state. There is no
automatic rollback, and corosync is never restarted.
"""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import shlex
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from infrafoundry.core.exceptions import APIError
from infrafoundry.core.types import ResourceOutcome
from infrafoundry.providers.proxmox.api_client import ProxmoxClient
from infrafoundry.providers.proxmox.corosync import conf
from infrafoundry.providers.proxmox.corosync.live import (
    parse_cfgtool_addresses,
    parse_cfgtool_status,
    parse_running_version,
    read_live,
)
from infrafoundry.providers.proxmox.corosync.plan import CorosyncPlan, diff
from infrafoundry.providers.proxmox.corosync.spec import CorosyncSpec
from infrafoundry.providers.proxmox.corosync.ssh import CorosyncSshError, NodeSsh

logger = logging.getLogger(__name__)

CONF_PATH = "/etc/pve/corosync.conf"
BACKUP_NAME = "corosync.conf.infrafoundry-bak"
CHANGED_EXIT = 13
TRUNCATED_EXIT = 14
_UP = {"connected", "localhost"}
_STATUS = "corosync-cfgtool -s"
_PROBE = f"corosync-cmapctl -g totem.config_version && {_STATUS}"
_HA_IDLE = {"disabled", "ignored"}


@dataclass
class _Step:
    """One write of corosync.conf."""

    old: str
    new: str
    removes: int | None = None
    """The link this write takes out; None for an addition."""


@dataclass
class CorosyncApplyResult:
    """What an apply did."""

    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    counts: dict[str, int] = field(default_factory=lambda: {"create": 0, "update": 0, "delete": 0})
    completed: list[str] = field(default_factory=list)
    outcomes: list[ResourceOutcome] = field(default_factory=list)

    @property
    def success(self) -> bool:
        """True when nothing was refused and no step failed."""
        return not self.refusals and self.error is None


def build_remote_script(expected_sha: str, new_sha: str, backup: bool = True) -> str:
    """Build the remote script that checks both checksums, backs up and swaps the file.

    The new content arrives on stdin. The old file's checksum must be *expected_sha* (exit code
    13 means it changed since it was read) and what arrived must have the checksum *new_sha*
    (exit code 14 means the input was cut short or altered). In both cases ``corosync.conf``
    is left alone, and the ``.new`` file never outlives the script. With ``backup=False`` an
    existing backup is kept as it is.
    """
    q = shlex.quote
    return "\n".join(
        [
            "set -eu",
            "cd /etc/pve",
            "trap 'rm -f corosync.conf.new' EXIT",
            'actual=$(sha256sum corosync.conf | cut -d" " -f1)',
            f'[ "$actual" = {q(expected_sha)} ] || {{ echo "corosync.conf changed" >&2; '
            f"exit {CHANGED_EXIT}; }}",
            *([f"cp corosync.conf {q(BACKUP_NAME)}"] if backup else []),
            "umask 077",
            f"cat > {q('corosync.conf.new')}",
            f'received=$(sha256sum {q("corosync.conf.new")} | cut -d" " -f1)',
            f'[ "$received" = {q(new_sha)} ] || {{ echo "the new corosync.conf arrived '
            f'incomplete or altered; corosync.conf was not changed" >&2; exit {TRUNCATED_EXIT}; }}',
            f"mv {q('corosync.conf.new')} corosync.conf",
        ]
    )


class CorosyncManager:
    """Plans against the API and applies over SSH."""

    def __init__(
        self,
        client: ProxmoxClient,
        ssh: NodeSsh,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        timeout: float = 120,
        interval: float = 5,
    ) -> None:
        """Wire the API client, the SSH runner and the (injectable) clock."""
        self._client = client
        self._ssh = ssh
        self._sleep = sleep
        self._clock = clock
        self._timeout = timeout
        self._interval = interval

    def plan(self, spec: CorosyncSpec) -> CorosyncPlan:
        """Diff *spec* against the live cluster; writes nothing."""
        plan = diff(spec, read_live(self._client, spec.nodes))
        if plan.guarded:
            plan.warnings.extend(self._ha_warnings())
        return plan

    def _ha_warnings(self) -> list[str]:
        fence = "a node that loses quorum fences itself"
        try:
            data = self._client.get_json("cluster/ha/resources").get("data")
        except APIError as exc:
            logger.debug("reading HA resources failed: %s", type(exc).__name__)
            data = None
        if not isinstance(data, list):
            return [f"the HA resources could not be read; if any are active, {fence}"]
        active = [
            str(r.get("sid"))
            for r in data
            if isinstance(r, dict) and str(r.get("state")) not in _HA_IDLE
        ]
        if not active:
            return []
        return [f"HA resources are active ({', '.join(active)}): {fence}"]

    def apply(self, spec: CorosyncSpec) -> CorosyncApplyResult:
        """Make the planned changes; see the module docstring."""
        result = CorosyncApplyResult()
        plan = self.plan(spec)
        result.warnings.extend(plan.warnings)
        if plan.refusals:
            result.refusals = list(plan.refusals)
            return result
        if not plan.has_changes:
            return result

        host = spec.nodes[spec.edit_node].host
        link = next(iter(plan.guarded), None)
        try:
            text = self._ssh.run(host, f"cat {CONF_PATH}", what="reading corosync.conf")
            steps, block = _build_steps(text, spec, plan)
        except conf.CorosyncChangeRefused as exc:
            result.refusals.append(str(exc))
            return result
        except conf.CorosyncConfError as exc:
            result.error = f"corosync.conf could not be edited: {exc}"
            return result
        except CorosyncSshError as exc:
            result.error = str(exc)
            return result
        if not steps:
            return result
        for step in steps:
            problem = _check_new(step, spec)
            if problem:
                result.error = f"refusing to write corosync.conf: {problem}"
                return result

        for index, step in enumerate(steps):
            if link is not None:
                problem = self._ready(spec, step, link, wait=index > 0)
                if problem is not None and index == 0:
                    result.refusals.append(f"refusing to change link {link}: {problem}")
                    return result
                if problem is not None:
                    result.error = (
                        f"the cluster did not take over the removal of link {link} within "
                        f"{self._timeout:g}s ({problem}), so it was not added again. Restart "
                        "corosync on a node that did not take the change over, then apply "
                        f"again. {_stranded(spec, link, block)}"
                    )
                    return result
            error = self._write(host, step, backup=index == 0)
            if error is not None:
                if index > 0 and link is not None:
                    error = (
                        f"link {link} was removed, but the write that adds it again failed: "
                        f"{error}. {_stranded(spec, link, block)}"
                    )
                elif link is not None:
                    error = f"{error}. {_stranded(spec, link, block)}"
                result.error = error
                return result
            result.completed.append("write corosync.conf")

        detail = self._wait(lambda: self._verify_once(spec, plan, steps[-1]))
        if detail is not None:
            result.error = self._unverified(spec, steps[-1], detail)
            return result
        result.completed.append("verify links")
        result.counts = dict(plan.counts)
        result.outcomes.append(
            ResourceOutcome(f"proxmox_corosync.{spec.name}", "update", spec.name)
        )
        return result

    def _write(self, host: str, step: _Step, backup: bool) -> str | None:
        """Write one step; return None on success, else what went wrong."""
        old_sha = hashlib.sha256(step.old.encode()).hexdigest()
        new_sha = hashlib.sha256(step.new.encode()).hexdigest()
        try:
            self._ssh.run(
                host,
                build_remote_script(old_sha, new_sha, backup=backup),
                stdin=step.new,
                what="writing corosync.conf",
            )
        except CorosyncSshError as exc:
            if exc.returncode == CHANGED_EXIT:
                return "corosync.conf changed concurrently; re-run the plan"
            if exc.returncode == TRUNCATED_EXIT:
                return (
                    "the new corosync.conf did not arrive intact on the node; corosync.conf "
                    "was not changed, re-run the apply"
                )
            if exc.returncode is None:
                return f"{exc}; the write may have happened, check the plan"
            return str(exc)
        return None

    def _unverified(self, spec: CorosyncSpec, step: _Step, detail: str) -> str:
        if step.removes is None:
            what, advice = (
                "the links were",
                "Do not copy the backup back: corosync ignores an address changed in place. "
                "Correct the address, set allow_readdress: true on that link and apply again.",
            )
        else:
            what, advice = (
                f"the removal of link {step.removes} was",
                "Restart corosync on a node that did not take the change over.",
            )
        return (
            f"{what} not verified within {self._timeout:g}s ({detail}). "
            f"The previous file is /etc/pve/{BACKUP_NAME} on {spec.edit_node}. Check "
            "'pvecm status' and 'corosync-cfgtool -s' on every node before changing anything "
            f"else; nothing was rolled back and corosync was not restarted. {advice}"
        )

    def _wait(self, check: Callable[[], str | None]) -> str | None:
        """Poll *check* until it passes; return None on success, else the last failure."""
        start = self._clock()
        while True:
            detail = check()
            if detail is None:
                return None
            if self._clock() - start >= self._timeout:
                return detail
            self._sleep(self._interval)

    def _ready(self, spec: CorosyncSpec, step: _Step, link: int, wait: bool) -> str | None:
        """Check the running cluster before a write that removes or re-adds *link*."""
        if wait:
            return self._wait(lambda: self._ready_once(spec, step, link))
        return self._ready_once(spec, step, link)

    def _ready_once(self, spec: CorosyncSpec, step: _Step, link: int) -> str | None:
        try:
            if not read_live(self._client, []).quorate:
                return "the cluster is not quorate"
            root = conf.parse(step.old)
            version = conf.config_version(root)
            addresses = conf.node_addresses(root)
            others = conf.link_numbers(root) - {link}
            if set(addresses) != set(spec.nodes):
                return "the nodes in corosync.conf are not the declared nodes"
            if not others:
                return f"there is no link besides link {link}"
            for name, node in spec.nodes.items():
                output = self._ssh.run(node.host, _PROBE, what="reading the corosync state")
                running = parse_running_version(output)
                if running != version:
                    return (
                        f"'{name}' runs config_version {running or 'unknown'}, the file has "
                        f"{version}: it missed a change, or ignores an address changed in place"
                    )
                status = parse_cfgtool_status(output)
                live = parse_cfgtool_addresses(output)
                if step.removes is None and (link in status or link in live):
                    return f"'{name}' still runs link {link}"
                for other in sorted(others):
                    problem = _peers_problem(name, other, status, len(spec.nodes))
                    if problem:
                        return problem
                    expected = addresses[name].get(other)
                    if expected is None or not _same_address(live.get(other), expected):
                        return (
                            f"'{name}' link {other} runs {live.get(other) or 'no address'}, "
                            f"the file has {expected or 'no address'}"
                        )
        except (APIError, CorosyncSshError, conf.CorosyncConfError) as exc:
            logger.debug("corosync readiness check failed: %s", type(exc).__name__)
            return str(exc)
        return None

    def _verify_once(self, spec: CorosyncSpec, plan: CorosyncPlan, step: _Step) -> str | None:
        guarded = bool(plan.guarded)
        try:
            live = read_live(self._client, [])
            if not live.quorate:
                return "the cluster is not quorate"
            for name, node in spec.nodes.items():
                for link, address in node.addresses.items():
                    if live.nodes.get(name, {}).get(link) != address:
                        return f"node '{name}' does not report {address} on link {link} yet"
            gone = step.removes
            if gone is not None and any(gone in per for per in live.nodes.values()):
                return f"the API still reports link {gone}"
            version = conf.config_version(conf.parse(step.new))
            for name, node in spec.nodes.items():
                output = self._ssh.run(
                    node.host, _PROBE if guarded else _STATUS, what="corosync-cfgtool"
                )
                if guarded and parse_running_version(output) != version:
                    return f"'{name}' does not run config_version {version} yet"
                status = parse_cfgtool_status(output)
                running = parse_cfgtool_addresses(output)
                if gone is not None and (gone in status or gone in running):
                    return f"'{name}' still runs link {gone}"
                for link in spec.link_map:
                    problem = _peers_problem(name, link, status, len(spec.nodes))
                    if problem:
                        return problem
                added = {*plan.add_links, *plan.add_addresses.get(name, {}), *plan.readdress}
                for link in sorted(added):
                    expected, reported = node.addresses.get(link), running.get(link)
                    if expected is None or not _is_ip(expected):
                        continue
                    # A re-added link must report its address; a plain addition only
                    # must not report a different one.
                    required = link in plan.guarded
                    if (required or _is_ip(reported)) and not _same_address(reported, expected):
                        return (
                            f"'{name}' link {link} runs {reported or 'no address'}, not {expected}"
                        )
        except (APIError, CorosyncSshError) as exc:
            logger.debug("corosync verify attempt failed: %s", type(exc).__name__)
            return str(exc)
        return None


def _is_ip(value: str | None) -> bool:
    try:
        ipaddress.ip_address(value or "")
    except ValueError:
        return False
    return True


def _same_address(running: str | None, expected: str) -> bool:
    if running is None:
        return False
    if _is_ip(running) and _is_ip(expected):
        return ipaddress.ip_address(running) == ipaddress.ip_address(expected)
    return running == expected


def _peers_problem(
    name: str, link: int, status: dict[int, dict[int, str]], nodes: int
) -> str | None:
    peers = status.get(link)
    if not peers or len(peers) < nodes:
        return f"'{name}' has not reported every peer on link {link}"
    down = sorted(p for p, s in peers.items() if s not in _UP)
    if down:
        return f"'{name}' link {link}: peer(s) {down} not connected"
    return None


def _build_steps(
    text: str, spec: CorosyncSpec, plan: CorosyncPlan
) -> tuple[list[_Step], conf.Section | None]:
    """Build every text the run will write, and return the interface block it takes out."""
    link = next(iter([*plan.readdress, *plan.remove]), None)
    if link is None:
        new = conf.add_links(text, spec.link_map, spec.address_map)
        return ([_Step(text, new)] if new != text else []), None
    removed, block = conf.remove_link(text, link)
    steps = [_Step(text, removed, removes=link)]
    if link in plan.readdress:
        blocks = {link: block} if block is not None else None
        added = conf.add_links(removed, spec.link_map, spec.address_map, blocks=blocks)
        steps.append(_Step(removed, added))
    return steps, block


def _stranded(spec: CorosyncSpec, link: int, block: conf.Section | None) -> str:
    """Say where the run left things when it stopped around a re-address or removal."""
    parts = [f"The file from before the run is /etc/pve/{BACKUP_NAME} on {spec.edit_node}."]
    if link in spec.link_map:
        parts.append(
            f"If link {link} is out of corosync.conf, leave allow_readdress: true on it and "
            "apply again."
        )
        if block is not None:
            shown = conf.serialize(conf.Section("", [block]))
            parts.append(f"Its interface block was:\n{shown}")
    return " ".join(parts)


def _check_new(step: _Step, spec: CorosyncSpec) -> str | None:
    """Return a problem with the new text of a step, or None when it is sound."""
    try:
        old_root, new_root = conf.parse(step.old), conf.parse(step.new)
        if conf.config_version(new_root) != conf.config_version(old_root) + 1:
            return "config_version was not raised by one"
        links = conf.link_numbers(new_root)
        blocks = conf.interface_numbers(new_root)
        if len(blocks) != len(set(blocks)):
            return "a link has two interface blocks"
        addresses = conf.node_addresses(new_root)
        gone = step.removes
        if gone is not None:
            if links != conf.link_numbers(old_root) - {gone}:
                return f"more or less than link {gone} was removed"
            expected = {
                name: {link: a for link, a in per.items() if link != gone}
                for name, per in conf.node_addresses(old_root).items()
            }
            if addresses != expected:
                return f"an address of another link than {gone} changed"
            return None
        if not set(spec.link_map) <= links:
            return "a declared link is missing"
        for name, node in spec.nodes.items():
            for link, address in node.addresses.items():
                if addresses.get(name, {}).get(link) != address:
                    return f"node '{name}' has no {address} on link {link}"
    except conf.CorosyncConfError as exc:
        return str(exc)
    return None
