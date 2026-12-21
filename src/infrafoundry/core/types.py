"""Shared typing utilities for InfraFoundry."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, NotRequired, TypedDict


class ProxmoxProviderSettings(TypedDict, total=False):
    """Provider settings expected by the Proxmox validator."""

    api_url: str
    api_token: str
    api_token_id: str
    api_token_secret: str
    node: str


class ProxmoxEnvironmentConfig(TypedDict, total=False):
    """Subset of the environment configuration consumed by Proxmox."""

    provider_settings: dict[str, ProxmoxProviderSettings | dict[str, Any]]


class OCIProviderSettings(TypedDict, total=False):
    """Provider settings expected by the OCI provider."""

    tenancy_ocid: str
    user_ocid: str
    fingerprint: str
    private_key_path: str
    pass_phrase: str
    region: str
    compartment_ocid: str


class AWSProviderSettings(TypedDict, total=False):
    """Provider settings expected by the AWS provider.

    Credentials are deliberately absent: the AWS provider resolves them itself.
    """

    region: str
    profile: str


class OPNsenseProviderSettings(TypedDict, total=False):
    """Provider settings expected by the OPNsense provider."""

    api_url: str
    api_key: str
    api_secret: str
    ssh_host: str
    ssh_user: str
    ssh_port: int
    ssh_key: str
    ha_sync_after_apply: bool | str
    ha_sync_timeout: int
    verify_ssl: bool
    proxy: str
    # Several firewalls per environment (#1450): name -> per-firewall settings, and the
    # name of the primary one (kept under the plain ``opnsense`` provider id).
    firewalls: dict[str, dict[str, Any]]
    primary: str


class TailscaleProviderSettings(TypedDict, total=False):
    """Provider settings expected by the Tailscale provider."""

    api_key: str
    oauth_client_id: str
    oauth_client_secret: str
    scopes: list[str]
    tailnet: str
    base_url: str


class EsxiHostSettings(TypedDict, total=False):
    """Settings for a single ESXi host."""

    hostname: str
    username: str
    password: str


class EsxiProviderSettings(TypedDict, total=False):
    """Provider settings expected by the ESXi provider."""

    hosts: dict[str, EsxiHostSettings]
    timeout: int


class KubernetesProviderSettings(TypedDict, total=False):
    """Provider settings expected by the Kubernetes provider."""

    kubeconfig_path: str
    context: str
    clusters: dict[str, Any]
    primary: str


class OPNsenseEnvironmentConfig(TypedDict, total=False):
    """Subset of the environment configuration consumed by OPNsense."""

    provider_settings: dict[str, OPNsenseProviderSettings | dict[str, Any]]


class SSHConfigData(TypedDict, total=False):
    """Raw SSH config data stored in environment configs."""

    user: str
    key_path: str
    port: int


class EnvironmentData(TypedDict, total=False):
    """Structured representation of EnvironmentConfig.model_dump()."""

    name: str
    description: str | None
    providers: list[str]
    variables: dict[str, Any]
    ssh: SSHConfigData | None
    provider_ssh: dict[str, SSHConfigData]
    provider_settings: dict[str, dict[str, Any]]


class PlanDeploymentMetadata(TypedDict, total=False):
    """Metadata recorded for plan deployments."""

    resource_filter: list[str] | None
    provider_filter: list[str] | None


class ApplyDeploymentMetadata(PlanDeploymentMetadata, total=False):
    """Metadata recorded for apply deployments."""

    auto_approve: bool


class DestroyDeploymentMetadata(PlanDeploymentMetadata, total=False):
    """Metadata recorded for destroy deployments."""

    auto_approve: bool


class RollbackDeploymentMetadata(ApplyDeploymentMetadata, total=False):
    """Metadata recorded on the apply row of a rollback."""

    rollback_from: int
    rollback: bool


DeploymentMetadata = (
    PlanDeploymentMetadata
    | ApplyDeploymentMetadata
    | DestroyDeploymentMetadata
    | RollbackDeploymentMetadata
)


class ResourceTrackingMetadata(TypedDict, total=False):
    """Metadata stored with tracked resources."""

    depends_on: list[str]
    custom_tags: dict[str, str]
    # Blueprint address inputs set only at first boot, as configured when the VM was created
    # (input name -> value, "" for none); see core/guest_address_inputs.py (#1928).
    guest_addresses: dict[str, str]
    # Blueprint inputs marked ``recorded: true`` as configured when the VM was created; handed to
    # destroy-time handlers as ``deployed_inputs`` (#1954).
    recorded_inputs: dict[str, str]


class ResourceEventData(TypedDict, total=False):
    """Event payload for resource lifecycle events."""

    resource_id: int | None
    provider: str
    name: str
    terraform_id: str | None


class DeploymentEventData(TypedDict, total=False):
    """Event payload for deployment-level events."""

    deployment_id: int
    results: dict[str, Any] | None
    error: str | None


class RunnerEventData(TypedDict, total=False):
    """Event payload for runner lifecycle events."""

    provider: str
    runner: str
    phase: str
    success: bool
    error: str | None


@dataclass(slots=True)
class ResourceOutcome:
    """Outcome of a terraform apply/destroy action on a single resource.

    Parsed from terraform's ``-json`` output to determine what action
    was taken on each resource (create, update, delete, or no-op).
    """

    address: str
    """Terraform resource address (e.g., 'proxmox_virtual_environment_vm.demo_web')."""

    action: str
    """Action performed: 'create', 'update', 'delete', or 'noop'."""

    resource_name: str
    """Original resource name mapped back from the terraform address."""

    def to_dict(self) -> dict[str, str]:
        """Convert to JSON-serializable dict."""
        return {"address": self.address, "action": self.action, "resource_name": self.resource_name}


class RollbackResourceSnapshot(TypedDict):
    """A resource the deployment declared, by provider, type and name.

    The configuration is not part of the snapshot: ``infra rollback to`` applies the
    checked-out configuration. Snapshots written by earlier versions also hold ``config``.
    """

    provider: str
    type: str
    name: str
    config: NotRequired[dict[str, Any]]  # only in snapshots of earlier versions


class RollbackData(TypedDict):
    """Snapshot data stored for deployment rollback: the resources a deployment declared."""

    environment: str
    timestamp: str  # ISO format datetime string
    resources: list[RollbackResourceSnapshot]


__all__ = [
    "AWSProviderSettings",
    "ApplyDeploymentMetadata",
    "DeploymentEventData",
    "DeploymentMetadata",
    "DestroyDeploymentMetadata",
    "EnvironmentData",
    "EsxiHostSettings",
    "EsxiProviderSettings",
    "KubernetesProviderSettings",
    "OCIProviderSettings",
    "OPNsenseEnvironmentConfig",
    "OPNsenseProviderSettings",
    "PlanDeploymentMetadata",
    "ProxmoxEnvironmentConfig",
    "ProxmoxProviderSettings",
    "ResourceEventData",
    "ResourceOutcome",
    "ResourceTrackingMetadata",
    "RollbackData",
    "RollbackDeploymentMetadata",
    "RollbackResourceSnapshot",
    "RunnerEventData",
    "SSHConfigData",
    "TailscaleProviderSettings",
]
