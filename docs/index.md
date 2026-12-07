---
title: "InfraFoundry Documentation"
description: "Structured overview of the InfraFoundry documentation"
audience:
  - users
  - contributors
---

# InfraFoundry Documentation

This index provides a structured overview of the available documentation.

## Getting Started
- **[Setup Guide](getting-started/setup-guide.md)**: Step-by-step instructions for installing and setting up InfraFoundry.
- **[Direnv Integration](getting-started/direnv.md)**: How to configure and use `direnv` for automatic environment variable management.

## Usage
- **[CLI Reference](usage/cli-reference.md)**: Comprehensive reference for the `infra` command-line interface.
- **[Validation](usage/validation.md)**: Guide to running pre-flight checks and validating configurations.
- **[Error Reference](reference/errors.md)**: The `IF-` error codes and how to resolve them.
- **[Troubleshooting](guides/troubleshooting.md)**: Common errors by symptom, with fixes.

## Configuration
- **[Overview](configuration/overview.md)**: High-level introduction to configuring InfraFoundry.
- **[Settings File Structure](configuration/settings-file-structure.md)**: Detailed specification of the settings file layout.
- **[YAML Only Config](configuration/yaml-only-config.md)**: Guide to using the pure YAML configuration approach.
- **[Per-Environment Credentials](configuration/per-environment-credentials.md)**: Managing credentials specific to different environments.
- **[Secret Backend: Bitwarden / Vaultwarden](configuration/secrets-vaultwarden.md)**: Resolve `secret://bitwarden/...` values from a Bitwarden or Vaultwarden vault.
- **[Secret Provider: AWS](configuration/secrets-aws.md)**: Using AWS Secrets Manager for secrets.
- **[Secret Provider: Azure](configuration/secrets-azure.md)**: Using Azure Key Vault for secrets.
- **[Policy Configuration](configuration/policy-configuration.md)**: Defining and enforcing infrastructure policies.
- **[Separate Config Repo](configuration/separate-config-repo.md)**: Best practices for maintaining configurations in a separate repository.
- **[Notifications](configuration/notifications.md)**: Setting up and customizing system notifications.
- **[Blueprints](configuration/blueprints.md)**: Using blueprints for reusable infrastructure patterns.
- **[Dependency Ordering](configuration/dependency-ordering.md)**: How providers and resources are ordered, and what you control.

## Providers
- **[AIQUM](providers/aiqum.md)**: NetApp Active IQ Unified Manager cluster data sources over the REST API through pynetappfoundry (plan, apply, destroy and drift).
- **[AWS](providers/aws.md)**: EC2 instances, security groups, EBS volumes and S3 buckets.
- **[ESXi](providers/esxi.md)**: VMware ESXi hosts and virtual machines.
- **[Host](providers/host.md)**: Existing machines that no provider creates, configured with Ansible.
- **[Kubernetes](providers/kubernetes.md)**: Namespaces, workloads, RBAC, Helm releases and manifests.
- **[MikroTik](providers/mikrotik.md)**: RouterOS 7 switches and routers over the REST API (plan, apply, destroy and drift).
- **[OCI](providers/oci.md)**: Oracle Cloud Infrastructure.
- **[ONTAP](providers/ontap.md)**: NetApp ONTAP data LIFs over the REST API through pynetappfoundry (plan, apply, destroy and drift).
- **[OpenMediaVault](providers/omv.md)**: Let's Encrypt certificates on an OpenMediaVault NAS over its JSON-RPC API (certificate install only).
- **[OpenWrt](providers/openwrt.md)**: One OpenWrt device over SSH, with a check-mode plan and rollback-protected apply.
- **[OPNsense](providers/opnsense.md)**: Firewall configuration through the direct API.
- **[Proxmox](providers/proxmox.md)**: Proxmox VE virtual machines, containers and SDN.
- **[QNAP](providers/qnap.md)**: QNAP QSW-M series switches over the web JSON API (firmware tracking).
- **[Tailscale](providers/tailscale.md)**: Tailnet ACL, keys, routes and DNS.

## Architecture
- **[Overview](architecture/overview.md)**: Conceptual overview of the system architecture.
- **[Detailed Architecture](architecture/ARCHITECTURE.md)**: Deep dive into the architectural components and their interactions.
- **[State Management](architecture/state-management.md)**: Explanation of how InfraFoundry manages and tracks state.
- **[Secrets Architecture](architecture/secrets-architecture.md)**: Design and implementation of the secure secrets management system.
- **[Orchestrator](architecture/orchestrator-architecture.md)**: Architecture of the orchestration engine.
- **[Pluggable Runners](architecture/pluggable-runners.md)**: How the runner system supports multiple backends (Terraform, Ansible, etc.).
- **[Graphing](architecture/graphing.md)**: Details on dependency graphing and visualization capabilities.
- **[Design Principles](architecture/principles.md)**: Core principles guiding the design of InfraFoundry.
- **[Design Principles Assessment](architecture/design-principles-assessment.md)**: Evaluation of the architecture against the design principles.
- **[Architectural Patterns](architecture/architectural-patterns.md)**: Common software patterns employed in the codebase.
- **[Architecture Decision Records](decisions/README.md)**: Historical record of key architectural decisions.
  - [ADR-0007: Repository Pattern for State](decisions/0007-repository-pattern-for-state.md)
  - [ADR-0008: Mixin Pattern for Providers](decisions/0008-mixin-pattern-for-providers.md)
  - [ADR-0009: Granular Event Types](decisions/0009-granular-event-types.md)
  - [ADR-0010: Protocol-Based Runner Interfaces](decisions/0010-protocol-based-runner-interfaces.md)
  - [ADR-0011: Environment Lifecycle Hooks](decisions/0011-environment-lifecycle-hooks.md)
  - [ADR-0012: Packages as Primary Resource Model](decisions/0012-packages-as-primary-resource-model.md)

## Guides
- **[ISC to Kea Migration](guides/isc-to-kea-migration.md)**: Walkthrough for migrating DHCP services from ISC to Kea.
- **[DHCP VM Integration](guides/dhcp-vm-integration.md)**: Integrating DHCP services with Virtual Machines.
- **[Age Key Management](guides/age-key-management.md)**: Managing Age encryption keys for secrets.
- **[SSH Authentication](guides/ssh-authentication.md)**: Setting up and managing SSH authentication.
- **[Multiple Controllers](guides/multiple-controllers.md)**: Sharing state and locks between more than one controller.
- **[Troubleshooting](guides/troubleshooting.md)**: Common errors by symptom, with fixes.

## Development
- **[Implementing Providers](development/implementing-providers.md)**: Guide for creating new providers for InfraFoundry.
- **[Implementing Runners](development/implementing-runners.md)**: Comprehensive guide for creating custom infrastructure tool runners.
- **[Runner Protocol Quick Reference](development/runner-protocol-quick-reference.md)**: Quick reference for protocol-based runner system.
- **[Manager Patterns](development/manager-patterns.md)**: implementation patterns for Manager classes.
- **[Event System](development/event-system.md)**: Documentation of the internal event system.
- **[Credential Loader](development/credential-loader-system.md)**: How the credential loading system works.
- **[Contributor Setup](development/contributor-setup.md)**: Prerequisites, direnv and the environment for working on InfraFoundry itself.
- **[Coding Standards](development/coding-standards.md)**: Style guides and standards for contributing code.
- **[CI/CD Testing](development/ci-cd-testing.md)**: Strategies and setups for CI/CD pipelines.
- **[Release Automation & Security](development/release-and-automation.md)**: Automated versioning, release management, governance validation, and security tooling.
- **[Implementing Secret Providers](development/implementing-secret-providers.md)**: Guide to adding new secret storage providers.

## Runners
- **[Overview](runners/overview.md)**: Introduction to the runner subsystem.
- **[Ansible](runners/ansible.md)**: Specifics of the Ansible runner implementation.
- **[Terraform](runners/terraform.md)**: Specifics of the Terraform runner implementation.
- **[PyInfra](runners/pyinfra.md)**: Specifics of the PyInfra runner implementation.
- **[Pulumi](runners/pulumi.md)**: Specifics of the Pulumi runner implementation (experimental).

## Examples
- **[Env Example](examples/ENV_EXAMPLE.md)**: Annotated example of environment configuration.
- **[Envrc Local](examples/ENVRC_LOCAL.md)**: Example usage of local environment variables.
- **[Gitlab CI](examples/GITLAB_CI_EXAMPLE.md)**: Example GitLab CI workflow configuration.
- **[Custom Runner Example](examples/custom-runner-example.md)**: Complete example of implementing a CloudFormation runner.

## Tools
- **[OpnSense Parser](tools/opnsense-parser.md)**: Documentation for the OpnSense configuration parser.

## Testing
- **[Maintenance Report](testing/TESTING_MAINTENANCE_REPORT.md)**: Status and maintenance notes for the test suite.

## Meta
- **[Project To-Do & Roadmap](TODO.md)**: Planned features and enhancements.
- **[Documentation Template](meta/documentation-template.md)**: Standard template for new documentation files.
- **[Code Quality Analysis](meta/code-quality-analysis.md)**: Reports and metrics on code quality.
