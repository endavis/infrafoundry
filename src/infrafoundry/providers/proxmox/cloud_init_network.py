"""Opt-in cloud-init network config (NoCloud network-config v2) for Proxmox VMs (#1876).

Proxmox builds the cloud-init network config from ``ipconfigN`` and renames NIC 0 to ``eth0``
(``set-name``). On an image whose initramfs already brought the NIC up (Ubuntu 26.04) the rename
fails and the config never applies. With ``cloud_init_network: true`` InfraFoundry writes its own
network config instead: NIC 0 matched by MAC, no ``set-name``.
"""

from __future__ import annotations

import ipaddress
from typing import Any

import yaml

_OPT_IN_KEY = "cloud_init_network"


def _opted_in(config: dict[str, Any]) -> bool:
    return config.get(_OPT_IN_KEY) is True


def _first_nic(config: dict[str, Any]) -> dict[str, Any] | None:
    """Return NIC 0 as a dict, accepting a single dict or a list of dicts."""
    network = config.get("network")
    if isinstance(network, dict):
        return network
    if isinstance(network, list) and network and isinstance(network[0], dict):
        return network[0]
    return None


def _first_nic_mac(config: dict[str, Any]) -> str | None:
    """Return NIC 0's MAC address lowercased, or ``None`` when it has none."""
    nic = _first_nic(config)
    if nic is None:
        return None
    mac = nic.get("macaddr")
    if not isinstance(mac, str) or not mac.strip():
        return None
    return mac.strip().lower()


def _nameservers(config: dict[str, Any]) -> dict[str, Any]:
    """Return the ``nameservers`` block built from ``cloud_init_dns`` (possibly empty)."""
    dns = config.get("cloud_init_dns")
    if not isinstance(dns, dict):
        return {}
    servers = dns.get("servers")
    result: dict[str, Any] = {}
    if isinstance(servers, list) and servers:
        result["addresses"] = [str(s) for s in servers]
    domain = dns.get("domain")
    if isinstance(domain, str) and domain:
        result["search"] = [domain]
    return result


def _static_parts(ipconfig: str) -> tuple[str, str | None] | None:
    """Parse ``ip=<v4>/<len>[,gw=<v4>]`` into ``(address/len, gateway)``, or ``None``."""
    fields: dict[str, str] = {}
    for part in ipconfig.split(","):
        key, _, value = part.strip().partition("=")
        fields[key] = value.strip()
    cidr = fields.get("ip", "")
    if "/" not in cidr:
        return None
    try:
        interface = ipaddress.IPv4Interface(cidr)
    except ValueError:
        return None
    gateway = fields.get("gw")
    if gateway:
        try:
            gateway = str(ipaddress.IPv4Address(gateway))
        except ValueError:
            return None
    return str(interface), gateway or None


def _addressing(config: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """Return ``(addressing keys, None)`` or ``(None, reason it cannot be expressed)``."""
    ipconfig = config.get("ipconfig")
    if ipconfig is None:
        if config.get("clone") is not None:
            return {"dhcp4": True}, None
        return None, "ipconfig is not set and the VM is not a clone"
    if not isinstance(ipconfig, str):
        return None, "ipconfig is not a string"
    if "dhcp" in ipconfig:
        return {"dhcp4": True}, None
    if not ipconfig.startswith("ip="):
        return None, f"ipconfig '{ipconfig}' is neither dhcp nor a static ip=..."
    parts = _static_parts(ipconfig)
    if parts is None:
        return None, f"ipconfig '{ipconfig}' is not ip=<ipv4>/<prefix length>[,gw=<ipv4>]"
    if not _nameservers(config).get("addresses"):
        return None, "a static ipconfig needs cloud_init_dns.servers"
    address, gateway = parts
    result: dict[str, Any] = {"addresses": [address]}
    if gateway:
        result["routes"] = [{"to": "default", "via": gateway}]
    return result, None


def fallback_reason(config: dict[str, Any]) -> str | None:
    """Explain why an opted-in VM gets no network data, or ``None``.

    Returns ``None`` when the VM is not opted in or when network data is rendered.

    Args:
        config: The VM config (after cloud-init processing, so user-data is visible).

    Returns:
        The reason the opt-in is not honoured, or ``None``.
    """
    if not _opted_in(config):
        return None
    if config.get("iso") is not None:
        return "the VM boots from an iso and has no cloud-init"
    if config.get("cloud_init_user_data") is None and config.get("tailscale_module_config") is None:
        return "the VM has no cloud-init user-data to share a snippets file with"
    if _first_nic_mac(config) is None:
        return "network[0] has no macaddr to match"
    _, reason = _addressing(config)
    return reason


def build_network_data(config: dict[str, Any]) -> str | None:
    """Render the NoCloud network config for NIC 0, or ``None`` when it does not apply.

    Args:
        config: The VM config (after cloud-init processing, so user-data is visible).

    Returns:
        The YAML text, with ``${`` and ``%{`` escaped for a Terraform heredoc, or ``None``.
    """
    if not _opted_in(config) or fallback_reason(config) is not None:
        return None
    mac = _first_nic_mac(config)
    addressing, _ = _addressing(config)
    if mac is None or addressing is None:
        return None
    nic: dict[str, Any] = {"match": {"macaddress": mac}, **addressing}
    nameservers = _nameservers(config)
    if nameservers:
        nic["nameservers"] = nameservers
    text = yaml.safe_dump({"version": 2, "ethernets": {"net0": nic}}, sort_keys=False)
    return text.replace("${", "$${").replace("%{", "%%{")
