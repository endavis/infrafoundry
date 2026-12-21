"""Plan and apply corosync link additions (#1830).

Apply follows Proxmox's "Adding Redundant Links" procedure: re-plan, read
``/etc/pve/corosync.conf`` on one node, build and check the new text, write it with a
checksum guard and a backup, then poll until the cluster is quorate and every link is up.
There is no automatic rollback.
"""

from __future__ import annotations

import hashlib
import logging
import shlex
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from infrafoundry.core.exceptions import APIError
from infrafoundry.core.types import ResourceOutcome
from infrafoundry.providers.proxmox.api_client import ProxmoxClient
from infrafoundry.providers.proxmox.corosync import conf
from infrafoundry.providers.proxmox.corosync.live import parse_cfgtool_status, read_live
from infrafoundry.providers.proxmox.corosync.plan import CorosyncPlan, diff
from infrafoundry.providers.proxmox.corosync.spec import CorosyncSpec
from infrafoundry.providers.proxmox.corosync.ssh import CorosyncSshError, NodeSsh

logger = logging.getLogger(__name__)

CONF_PATH = "/etc/pve/corosync.conf"
BACKUP_NAME = "corosync.conf.infrafoundry-bak"
CHANGED_EXIT = 13
TRUNCATED_EXIT = 14
_UP = {"connected", "localhost"}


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


def build_remote_script(expected_sha: str, new_sha: str) -> str:
    """Build the remote script that checks both checksums, backs up and swaps the file.

    The new content arrives on stdin. The old file's checksum must be *expected_sha* (exit code
    13 means it changed since it was read) and what arrived must have the checksum *new_sha*
    (exit code 14 means the input was cut short or altered). In both cases ``corosync.conf``
    is left alone, and the ``.new`` file never outlives the script.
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
            f"cp corosync.conf {q(BACKUP_NAME)}",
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
        return diff(spec, read_live(self._client, spec.nodes))

    def apply(self, spec: CorosyncSpec) -> CorosyncApplyResult:
        """Add the declared links and addresses; see the module docstring."""
        result = CorosyncApplyResult()
        plan = self.plan(spec)
        result.warnings.extend(plan.warnings)
        if plan.refusals:
            result.refusals = list(plan.refusals)
            return result
        if not plan.has_changes:
            return result

        host = spec.nodes[spec.edit_node].host
        try:
            text = self._ssh.run(host, f"cat {CONF_PATH}", what="reading corosync.conf")
            sha = hashlib.sha256(text.encode()).hexdigest()
            new_text = conf.add_links(text, spec.link_map, spec.address_map)
            if new_text == text:
                return result
            problem = _check_new(text, new_text, spec)
            if problem:
                result.error = f"refusing to write corosync.conf: {problem}"
                return result
            new_sha = hashlib.sha256(new_text.encode()).hexdigest()
            self._ssh.run(
                host,
                build_remote_script(sha, new_sha),
                stdin=new_text,
                what="writing corosync.conf",
            )
        except conf.CorosyncChangeRefused as exc:
            result.refusals.append(str(exc))
            return result
        except conf.CorosyncConfError as exc:
            result.error = f"corosync.conf could not be edited: {exc}"
            return result
        except CorosyncSshError as exc:
            if exc.returncode == CHANGED_EXIT:
                result.error = "corosync.conf changed concurrently; re-run the plan"
            elif exc.returncode == TRUNCATED_EXIT:
                result.error = (
                    "the new corosync.conf did not arrive intact on the node; corosync.conf "
                    "was not changed, re-run the apply"
                )
            else:
                result.error = str(exc)
            return result
        result.completed.append("write corosync.conf")

        detail = self._wait_verified(spec)
        if detail is not None:
            result.error = (
                f"the links were not verified within {self._timeout:g}s ({detail}). "
                f"The previous file is /etc/pve/{BACKUP_NAME} on {spec.edit_node}. Check "
                "'pvecm status' and 'corosync-cfgtool -s' on every node before changing anything "
                "else; nothing was rolled back and corosync was not restarted."
            )
            return result
        result.completed.append("verify links")
        result.counts = dict(plan.counts)
        result.outcomes.append(
            ResourceOutcome(f"proxmox_corosync.{spec.name}", "update", spec.name)
        )
        return result

    def _wait_verified(self, spec: CorosyncSpec) -> str | None:
        """Poll until verified; return None on success, else the last failure."""
        start = self._clock()
        while True:
            detail = self._verify_once(spec)
            if detail is None:
                return None
            if self._clock() - start >= self._timeout:
                return detail
            self._sleep(self._interval)

    def _verify_once(self, spec: CorosyncSpec) -> str | None:
        try:
            live = read_live(self._client, [])
            if not live.quorate:
                return "the cluster is not quorate"
            for name, node in spec.nodes.items():
                for link, address in node.addresses.items():
                    if live.nodes.get(name, {}).get(link) != address:
                        return f"node '{name}' does not report {address} on link {link} yet"
            for name, node in spec.nodes.items():
                status = parse_cfgtool_status(
                    self._ssh.run(node.host, "corosync-cfgtool -s", what="corosync-cfgtool")
                )
                for link in spec.link_map:
                    peers = status.get(link)
                    if not peers or len(peers) < len(spec.nodes):
                        return f"'{name}' has not reported every peer on link {link}"
                    down = sorted(p for p, s in peers.items() if s not in _UP)
                    if down:
                        return f"'{name}' link {link}: peer(s) {down} not connected"
        except (APIError, CorosyncSshError) as exc:
            logger.debug("corosync verify attempt failed: %s", type(exc).__name__)
            return str(exc)
        return None


def _check_new(old: str, new: str, spec: CorosyncSpec) -> str | None:
    """Return a problem with the new text, or None when it is sound."""
    try:
        old_root, new_root = conf.parse(old), conf.parse(new)
        if conf.config_version(new_root) != conf.config_version(old_root) + 1:
            return "config_version was not raised by one"
        links = conf.link_numbers(new_root)
        if not set(spec.link_map) <= links:
            return "a declared link is missing"
        interfaces = len(new_root.sections("totem")[0].sections("interface"))
        if interfaces and interfaces != len(links):
            return "the interface blocks do not match the links"
        addresses = conf.node_addresses(new_root)
        for name, node in spec.nodes.items():
            for link, address in node.addresses.items():
                if addresses.get(name, {}).get(link) != address:
                    return f"node '{name}' has no {address} on link {link}"
    except conf.CorosyncConfError as exc:
        return str(exc)
    return None
