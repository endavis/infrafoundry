"""Additive management of Proxmox corosync links (#1830).

``CorosyncManager`` plans against the Proxmox API and applies by editing
``/etc/pve/corosync.conf`` on one node over SSH. Links and node addresses are only ever added.
"""

from infrafoundry.providers.proxmox.corosync.manager import CorosyncApplyResult, CorosyncManager
from infrafoundry.providers.proxmox.corosync.plan import CorosyncPlan

__all__ = ["CorosyncApplyResult", "CorosyncManager", "CorosyncPlan"]
