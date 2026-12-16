"""Which packages a command reads secret-backend SSH host keys for (#1984, ADR-0051).

The host-key overlay reads the vault while a package loads, because the values feed derived
package variables and event ``env:`` blocks. A command scoped to one provider, package or
resource must not need the vault for packages it never touches, so the CLI sets a scope
around its work and the package loader skips the overlay for packages outside it.

The scope is process-level state guarded by a lock rather than a ``ConfigManager`` attribute:
provider modules build their own managers, and the orchestrator's manager exists before the
command knows its scope. ``None`` (the default) means every package, as before.

The certificate overlay of ``secret_store`` (ADR-0051) is gated by the same scope, so a
scoped command reads the vault's certificate entries only for the certificates it touches.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from infrafoundry.core.provider_instances import split_provider_id

if TYPE_CHECKING:
    from infrafoundry.core.provider import ResourceConfig


@dataclass(frozen=True)
class HostKeyScope:
    """The packages a command may read host keys for.

    A package is covered when any non-empty dimension matches it.

    Attributes:
        providers: Provider ids; ``kubernetes@cluster1`` is normalised to its base id.
        packages: Package names.
        resources: Resource names.
    """

    providers: frozenset[str] = field(default_factory=frozenset)
    packages: frozenset[str] = field(default_factory=frozenset)
    resources: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        """Normalise provider ids to their base id."""
        bases = frozenset(split_provider_id(p)[0] for p in self.providers)
        object.__setattr__(self, "providers", bases)

    def covers(
        self, package_name: str, providers: Iterable[str], resource_names: Iterable[str]
    ) -> bool:
        """Return whether a package falls inside this scope.

        Args:
            package_name: The package's name.
            providers: Provider ids of the package and its resources.
            resource_names: Names of the package's resources.

        Returns:
            True when a provider base, the package name or a resource name matches.
        """
        if package_name in self.packages:
            return True
        if self.providers and any(split_provider_id(p)[0] in self.providers for p in providers):
            return True
        return bool(self.resources and any(n in self.resources for n in resource_names))

    def covers_certificate(self, resource: ResourceConfig) -> bool:
        """Return whether an ``acme`` certificate resource falls inside this scope.

        The target provider counts because target providers read the installed entry to pick
        their connect name, so ``-P mikrotik`` must see a certificate installed on mikrotik.

        Args:
            resource: The certificate resource.

        Returns:
            True when its package, name, provider (``acme``) or target provider matches.
        """
        target = resource.config.get("target")
        target_provider = target.get("provider") if isinstance(target, dict) else None
        providers = [resource.provider]
        if isinstance(target_provider, str):
            providers.append(target_provider)
        return self.covers(resource.package_name or "", providers, [resource.name])


_lock = threading.Lock()
_scope: HostKeyScope | None = None


@contextmanager
def host_key_scope(scope: HostKeyScope | None) -> Iterator[None]:
    """Activate ``scope`` for the length of the ``with`` block, then restore.

    Args:
        scope: The scope, or ``None`` for every package.
    """
    global _scope
    with _lock:
        previous = _scope
        _scope = scope
    try:
        yield
    finally:
        with _lock:
            _scope = previous


def active_host_key_scope() -> HostKeyScope | None:
    """Return the active scope, or ``None`` when every package is in scope."""
    with _lock:
        return _scope


def reset_for_tests() -> None:
    """Clear the scope. For tests only."""
    global _scope
    with _lock:
        _scope = None
