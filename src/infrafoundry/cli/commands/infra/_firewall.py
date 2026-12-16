"""Instance selection for ``infra plan|apply|destroy|doctor`` (#1450, #1539, #1754, ADR-0024).

Each instance of an instance-capable provider (see
:data:`infrafoundry.core.provider_instances.INSTANCE_SPECS`) is a provider instance:
the plain id (``opnsense``) for the primary, ``<base>@<name>`` for the others. The core
``provider_filter`` matches provider ids exactly, so this helper turns the CLI's ``-P``
and instance options (``--firewall``, ``--cluster``, ``--device``) into exact ids before they
reach the orchestrator.
"""

from __future__ import annotations

import click

from infrafoundry.core.config.host_key_scope import HostKeyScope
from infrafoundry.core.connect_address import parse_connect_addresses
from infrafoundry.core.orchestrator import Orchestrator
from infrafoundry.core.provider_instances import (
    INSTANCE_SPECS,
    declared_instances,
    instance_provider_id,
    qualified_provider_id,
    split_provider_id,
)

BASE = "opnsense"
CLUSTER_BASE = "kubernetes"
OPENWRT_BASE = "openwrt"

FIREWALL_HELP = (
    "Limit operation to the named firewall(s) of provider opnsense (can be used multiple "
    "times). Combines with --provider opnsense; mutually exclusive with --package and "
    "--resource."
)

CLUSTER_HELP = (
    "Limit operation to the named cluster(s) of provider kubernetes (can be used multiple "
    "times). Combines with --provider kubernetes; mutually exclusive with --package and "
    "--resource."
)

DEVICE_HELP = (
    "Limit operation to the named device(s) of provider openwrt (can be used multiple "
    "times). Combines with --provider openwrt; mutually exclusive with --package and "
    "--resource."
)

DRIFT_DEVICE_HELP = (
    "Limit drift detection to the named device(s) of provider openwrt (can be used "
    "multiple times). Combines with --provider openwrt."
)

CONNECT_ADDRESS_HELP = (
    "Connect to a device being renumbered at its current address: <provider-id>=<ip>, for "
    "example opnsense@fw-b=192.0.2.1 (can be used multiple times). The configuration holds "
    "the new address; this option overrides only where the connection goes, for this run. "
    "See docs/guides/renumbering.md."
)


def host_key_scope_for(
    providers: tuple[str, ...],
    firewalls: tuple[str, ...],
    clusters: tuple[str, ...] = (),
    devices: tuple[str, ...] = (),
    package: str | None = None,
    resources: tuple[str, ...] = (),
) -> HostKeyScope | None:
    """Build the host-key scope for a command's filters (#1984).

    Built from the raw CLI values, before :func:`expand_provider_filter`, which itself loads
    resources.

    Args:
        providers: ``--provider`` values.
        firewalls: ``--firewall`` values; select ``opnsense``.
        clusters: ``--cluster`` values; select ``kubernetes``.
        devices: ``--device`` values; select ``openwrt``.
        package: ``--package`` value.
        resources: ``--resource`` values.

    Returns:
        The scope, or ``None`` when no filter is set (every package is in scope).
    """
    selected = set(providers)
    if firewalls:
        selected.add(BASE)
    if clusters:
        selected.add(CLUSTER_BASE)
    if devices:
        selected.add(OPENWRT_BASE)
    if not (selected or package or resources):
        return None
    return HostKeyScope(
        providers=frozenset(selected),
        packages=frozenset({package} if package else ()),
        resources=frozenset(resources),
    )


def resolve_connect_addresses(
    orchestrator: Orchestrator, env: str, values: tuple[str, ...]
) -> dict[str, str]:
    """Parse ``--connect-address`` values and check each provider id is declared.

    Args:
        orchestrator: Orchestrator whose config manager reads the environment.
        env: Environment name.
        values: Raw ``<provider-id>=<ip>`` values.

    Returns:
        Provider id to normalised IP literal; empty when no value is given.

    Raises:
        click.UsageError: On a malformed value or an undeclared instance.
    """
    if not values:
        return {}
    try:
        mapping = parse_connect_addresses(values)
    except ValueError as exc:
        raise click.UsageError(f"--connect-address: {exc}") from exc
    try:
        settings = orchestrator.config_manager.load_environment(env).provider_settings
    except (AttributeError, FileNotFoundError):
        settings = {}
    for provider_id in mapping:
        base, instance = split_provider_id(provider_id)
        if instance is not None and instance not in declared_instances(base, settings):
            raise click.UsageError(
                f"--connect-address: '{provider_id}' is not declared in environment '{env}'"
            )
    return mapping


def expand_provider_filter(
    orchestrator: Orchestrator,
    env: str,
    providers: tuple[str, ...],
    firewalls: tuple[str, ...],
    clusters: tuple[str, ...] = (),
    devices: tuple[str, ...] = (),
) -> list[str] | None:
    """Turn ``-P``, ``--firewall``, ``--cluster`` and ``--device`` values into exact provider ids.

    - ``-P opnsense`` selects every firewall of the environment that has resources:
      ``opnsense`` plus each declared ``opnsense@<name>``.
    - ``--firewall <name>`` selects one firewall: ``opnsense`` for the primary,
      ``opnsense@<name>`` for the others.
    - ``-P kubernetes`` and ``--cluster <name>`` work the same way for ``kubernetes`` and
      ``kubernetes@<name>``.
    - ``-P openwrt`` expands to ``openwrt`` plus each declared ``openwrt@<name>`` that has
      resources; ``--device <name>`` selects one device: ``openwrt`` for the primary,
      ``openwrt@<name>`` for the others.
    - An environment without the instance map keeps the legacy behaviour.

    Args:
        orchestrator: Orchestrator whose config manager reads the environment.
        env: Environment name.
        providers: ``--provider`` values.
        firewalls: ``--firewall`` values.
        clusters: ``--cluster`` values.
        devices: ``--device`` values.

    Returns:
        The provider ids for ``provider_filter``, or ``None`` when no option is set.

    Raises:
        click.UsageError: If an instance option names an undeclared instance, the
            environment declares no instance map, or ``--provider`` excludes the family.
    """
    if not providers and not firewalls and not clusters and not devices:
        return None
    current = list(providers)
    for base, option, names in (
        (BASE, "--firewall", firewalls),
        (CLUSTER_BASE, "--cluster", clusters),
        (OPENWRT_BASE, "--device", devices),
    ):
        if names or base in providers:
            current = _expand(
                base, option, names, current, orchestrator, env, scope=list(providers)
            )
    return current


def _expand(
    base: str,
    option: str,
    names: tuple[str, ...],
    provider_list: list[str],
    orchestrator: Orchestrator,
    env: str,
    *,
    scope: list[str] | None = None,
) -> list[str]:
    """Expand one provider family's ``-P`` and instance-option values into exact ids.

    Args:
        base: Base provider id with an ``InstanceSpec``.
        option: The instance option's flag, for messages (``--firewall``).
        names: The instance names given with that option.
        provider_list: ``--provider`` values.
        orchestrator: Orchestrator whose config manager reads the environment.
        env: Environment name.
        scope: The user's original ``--provider`` values, when ``provider_list`` already
            carries other families' expansion; defaults to ``provider_list``.

    Raises:
        click.UsageError: On an undeclared instance, a missing instance map, or a
            ``--provider`` list that excludes ``base``.
    """
    spec = INSTANCE_SPECS[base]
    try:
        settings = orchestrator.config_manager.load_environment(env).provider_settings
    except (AttributeError, FileNotFoundError):
        # Settings unreadable here: treat the environment as having no instance map and
        # let the orchestrator report a missing environment itself.
        settings = {}
    declared = declared_instances(base, settings)

    if not names:
        return _expand_family(base, orchestrator, env, provider_list, declared)

    if not declared:
        raise click.UsageError(
            f"{option} needs provider_settings.{base}.{spec.map_key} in environment '{env}'"
        )
    unknown = [name for name in names if name not in declared]
    if unknown:
        raise click.UsageError(
            f"Unknown {spec.noun}(s) {', '.join(unknown)}; declared: {', '.join(declared)}"
        )
    requested = provider_list if scope is None else scope
    if requested and base not in requested:
        raise click.UsageError(f"{option} selects {base} {spec.noun}s; add '-P {base}' or drop -P")
    ids = [instance_provider_id(base, name, settings) for name in dict.fromkeys(names)]
    return [p for p in provider_list if p != base] + ids


def _expand_family(
    base: str,
    orchestrator: Orchestrator,
    env: str,
    provider_list: list[str],
    declared: list[str],
) -> list[str]:
    """Replace ``base`` in ``provider_list`` with every instance that has resources."""
    if not declared:
        return provider_list
    present = {r.provider for r in orchestrator.config_manager.get_all_resources_all_providers(env)}
    family = [base] + [
        qualified_provider_id(base, name)
        for name in declared
        if qualified_provider_id(base, name) in present
    ]
    expanded: list[str] = []
    for provider in provider_list:
        expanded.extend(family if provider == base else [provider])
    return list(dict.fromkeys(expanded))
