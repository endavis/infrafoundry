"""Runner for the address a Proxmox node uses for itself (#2188).

``ProxmoxNodeAddressRunner`` acts only for ``provider.name == "proxmox"`` and only when there
is a ``node_address`` resource or a managed ``node_address`` row. It edits the node's hosts
file through the Proxmox API and restarts the services that use the address over SSH, one node
at a time. It runs after the corosync runner and before Terraform.
"""

from __future__ import annotations

from infrafoundry.core.runners.proxmox_node_network_runner import ProxmoxNodeRunnerBase


class ProxmoxNodeAddressRunner(ProxmoxNodeRunnerBase):
    """Plans and applies the address Proxmox nodes use for themselves."""

    _tool_name = "proxmox_node_address"
    _type_name = "node_address"
    _hook = "node_address"
    _label = "node address"
    # After the corosync links (-10) and before Terraform (0).
    _priority = -5
