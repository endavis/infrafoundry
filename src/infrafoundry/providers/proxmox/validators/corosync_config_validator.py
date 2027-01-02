"""Offline validation of the ``corosync`` resource (#1830)."""

from __future__ import annotations

import ipaddress
import re
from typing import Any, override

from infrafoundry.core.protocols import SpecializedValidator
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.proxmox.validators.context import ProxmoxConfigContext

_RING_RE = re.compile(r"^ring(\d+)_addr$")
_HOSTNAME_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9-]{1,63})*$")
MAX_LINK = 7


def _is_address(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return bool(_HOSTNAME_RE.match(value))
    return True


class CorosyncConfigValidator(SpecializedValidator[ProxmoxConfigContext]):
    """Checks the links, node addresses and ``edit_node`` of the one corosync resource."""

    def __init__(self, report: ValidationReport) -> None:
        """Initialize with the report to add results to."""
        self.report = report

    @override
    def validate(self, context: ProxmoxConfigContext) -> None:
        """Validate the corosync resources.

        Args:
            context: Validation context carrying the inputs this validator checks.
        """
        resources = context.corosync
        if len(resources) > 1:
            self._error(
                "proxmox_corosync_count",
                "Only one corosync resource is allowed per environment, found "
                f"{len(resources)}: {sorted(r.name for r in resources)}",
            )
        for resource in resources:
            self._validate(resource.name, resource.config or {})

    def _validate(self, name: str, config: dict[str, Any]) -> None:
        prefix = f"proxmox_corosync_{name}"
        links: set[int] = set()
        for entry in config.get("links") or []:
            number = entry.get("link") if isinstance(entry, dict) else None
            if isinstance(entry, dict) and not isinstance(
                entry.get("allow_readdress", False), bool
            ):
                self._error(
                    f"{prefix}_allow_readdress",
                    f"corosync '{name}': allow_readdress must be true or false",
                )
            if (
                not isinstance(number, int)
                or isinstance(number, bool)
                or not 0 <= number <= MAX_LINK
            ):
                self._error(
                    f"{prefix}_link",
                    f"corosync '{name}': link must be an integer from 0 to {MAX_LINK}, "
                    f"got {number!r}",
                )
            elif number in links:
                self._error(f"{prefix}_link_duplicate", f"corosync '{name}': link {number} twice")
            else:
                links.add(number)
        if not links:
            self._error(f"{prefix}_links", f"corosync '{name}': declare at least one link")
        self._validate_remove_links(name, config.get("remove_links"), links)

        nodes = config.get("nodes")
        if not isinstance(nodes, dict) or not nodes:
            self._error(
                f"{prefix}_nodes", f"corosync '{name}': 'nodes' must be a non-empty mapping"
            )
            return
        seen: dict[int, dict[str, str]] = {}
        for node_name, node in nodes.items():
            node = node if isinstance(node, dict) else {}
            declared = {
                int(m.group(1)): value
                for key, value in node.items()
                if (m := _RING_RE.match(str(key)))
            }
            for link in sorted(links - set(declared)):
                self._error(
                    f"{prefix}_node_{node_name}_ring{link}_addr",
                    f"corosync '{name}': node '{node_name}' has no ring{link}_addr",
                )
            for link, address in declared.items():
                if link not in links:
                    self._error(
                        f"{prefix}_node_{node_name}_ring{link}_undeclared",
                        f"corosync '{name}': node '{node_name}' has ring{link}_addr "
                        f"but link {link} is not declared",
                    )
                    continue
                if not _is_address(address):
                    self._error(
                        f"{prefix}_node_{node_name}_ring{link}_addr",
                        f"corosync '{name}': node '{node_name}' ring{link}_addr "
                        f"'{address}' is not an IP address or hostname",
                    )
                    continue
                owner = seen.setdefault(link, {}).setdefault(str(address), str(node_name))
                if owner != str(node_name):
                    self._error(
                        f"{prefix}_ring{link}_duplicate",
                        f"corosync '{name}': link {link} address {address} is used by "
                        f"'{owner}' and '{node_name}'",
                    )
        edit_node = config.get("edit_node")
        if edit_node is not None and edit_node not in nodes:
            self._error(
                f"{prefix}_edit_node",
                f"corosync '{name}': edit_node '{edit_node}' is not in nodes",
            )

    def _validate_remove_links(self, name: str, value: Any, declared: set[int]) -> None:
        if value is None:
            return
        check = f"proxmox_corosync_{name}_remove_links"
        if not isinstance(value, list):
            self._error(check, f"corosync '{name}': remove_links must be a list of link numbers")
            return
        seen: set[int] = set()
        for number in value:
            if type(number) is not int or not 0 <= number <= MAX_LINK:
                problem = f"{number!r} is not an integer from 0 to {MAX_LINK}"
            elif number == 0:
                problem = (
                    "link 0 cannot be removed, because every node needs a ring0_addr and link "
                    "numbers start at 0; use allow_readdress to move it"
                )
            elif number in declared:
                problem = f"link {number} is also declared in links"
            elif number in seen:
                problem = f"link {number} twice"
            else:
                seen.add(number)
                continue
            self._error(check, f"corosync '{name}': remove_links: {problem}")

    def _error(self, check_name: str, message: str) -> None:
        self.report.add_check(
            check_name=check_name, passed=False, message=message, level=ValidationLevel.ERROR
        )
