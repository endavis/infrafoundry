"""Restoring restic backups of Kubernetes workloads (#1749, ADR-0045).

``foundry provider kubernetes restore`` reads a ``restore:`` block from a backup
``cronjobs`` resource and restores a restic snapshot into the workload's volume with
short-lived in-cluster Jobs.
"""
