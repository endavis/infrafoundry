"""Report guest-address changes that a Proxmox apply only records as a tag change (#1900).

With ``ip_tags`` (the default) a VM's IPv4 addresses are rendered into its Proxmox ``tags``.
Changing the configured address therefore plans as an in-place tag edit while the guest keeps
its old address. These helpers compare the IPv4 tags the ``.tf`` files declare with those in
state, so the runner can say so. They are pure: they read ``.tf`` files and already-parsed
``terraform show -json`` output and never run terraform.
"""

import ipaddress
import json
import re
from pathlib import Path
from typing import Any

_VM_TYPE = "proxmox_virtual_environment_vm"
_RESOURCE_RE = re.compile(r'^resource\s+"([^"]+)"\s+"([^"]+)"')
_BLOCK_END_RE = re.compile(r"^\}")
# A resource's own ``tags`` sits two spaces in; nested blocks are deeper.
_TOP_TAGS_RE = re.compile(r"^  tags\s*=\s*(\[.*\])\s*$")


def _ipv4_only(tags: Any) -> list[str]:
    """Return the sorted IPv4-literal entries of ``tags``."""
    found: set[str] = set()
    for tag in tags if isinstance(tags, list) else []:
        try:
            ipaddress.IPv4Address(str(tag))
        except ValueError:
            continue
        found.add(str(tag))
    return sorted(found)


def declared_vm_ip_tags(tf_dir: Path) -> dict[str, list[str]]:
    """Map each declared VM resource address to its IPv4 tags.

    Args:
        tf_dir: Terraform working directory.

    Returns:
        Resource address to sorted IPv4 tags; VMs without an IPv4 tag are absent.
    """
    declared: dict[str, list[str]] = {}
    for tf_file in tf_dir.glob("*.tf"):
        current: str | None = None
        for line in tf_file.read_text(encoding="utf-8").splitlines():
            match = _RESOURCE_RE.match(line)
            if match:
                current = (
                    f"{match.group(1)}.{match.group(2)}" if match.group(1) == _VM_TYPE else None
                )
                continue
            if current is None:
                continue
            if _BLOCK_END_RE.match(line):
                current = None
                continue
            tags = _TOP_TAGS_RE.match(line)
            if tags:
                try:
                    parsed = json.loads(tags.group(1))
                except json.JSONDecodeError:
                    continue
                ipv4 = _ipv4_only(parsed)
                if ipv4:
                    declared[current] = ipv4
    return declared


def _walk_module(module: dict[str, Any], tags: dict[str, list[str]]) -> None:
    for resource in module.get("resources", []) or []:
        if resource.get("mode") != "managed" or resource.get("type") != _VM_TYPE:
            continue
        address = resource.get("address")
        if address:
            tags[str(address)] = _ipv4_only((resource.get("values") or {}).get("tags"))
    for child in module.get("child_modules", []) or []:
        _walk_module(child, tags)


def state_vm_ip_tags(show_json: dict[str, Any]) -> dict[str, list[str]]:
    """Map each managed VM address in ``terraform show -json`` to its IPv4 tags (may be empty)."""
    tags: dict[str, list[str]] = {}
    root = (show_json.get("values") or {}).get("root_module")
    if isinstance(root, dict):
        _walk_module(root, tags)
    return tags


def guest_address_changes(
    declared: dict[str, list[str]], state: dict[str, list[str]]
) -> list[tuple[str, list[str], list[str]]]:
    """Return ``(address, deployed, configured)`` for VMs whose IPv4 tags differ.

    Only VMs in state with at least one deployed IPv4 tag are compared, so a new VM or a VM
    that is first given tags is not reported.
    """
    changes: list[tuple[str, list[str], list[str]]] = []
    for address, configured in declared.items():
        deployed = state.get(address)
        if deployed and deployed != configured:
            changes.append((address, deployed, configured))
    return changes


def guest_address_warning(provider: str, changes: list[tuple[str, list[str], list[str]]]) -> str:
    """Build the warning for guests whose configured address differs from the deployed one."""
    lines = [
        f"Warning: {provider}: this run changes only the Proxmox tag of these VMs; "
        "the guest keeps its address:"
    ]
    lines.extend(
        f"  {address}: configured guest address {', '.join(configured)} differs from the "
        f"deployed {', '.join(deployed)}"
        for address, deployed, configured in changes
    )
    lines.append(
        "A cloud-init VM with a static address must be redeployed (destroyed and recreated) "
        "to take its new address, because lifecycle.ignore_changes on network_data_file_id "
        "keeps a changed network-data file from reaching an existing VM; appliances are "
        "redeployed too. See docs/guides/renumbering.md."
    )
    return "\n".join(lines)
