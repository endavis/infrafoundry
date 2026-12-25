"""Backup jobs of Proxmox guests, managed through the cluster backup API (#2103).

``BackupManager`` reads the cluster's backup jobs, compares them with the ``backup`` key of the
``vm`` and ``container`` resources and writes the difference: one job per guest that declares a
schedule, and an exclusion in hand-made "all guests" jobs for a guest that declares
``backup: false``. It never lists or deletes backup volumes.
"""

from infrafoundry.providers.proxmox.backup.manager import BackupApplyResult, BackupManager
from infrafoundry.providers.proxmox.backup.plan import BackupPlan

__all__ = ["BackupApplyResult", "BackupManager", "BackupPlan"]
