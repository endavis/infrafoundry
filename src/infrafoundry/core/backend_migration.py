"""Move local Terraform state into the environment's remote backend (#1794).

``foundry state backend migrate`` renders each provider's ``backend.tf`` and runs
``terraform init -migrate-state -force-copy`` in its directory. Every provider is
backed up first and verified afterwards: the addresses ``terraform state list`` reports
from the remote must equal those the local state held. The run stops at the first
failure and leaves the remaining providers untouched.
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol, cast

from rich.console import Console

from infrafoundry.core.backend_keys import resolve_backend_location
from infrafoundry.core.config.backend_config import BackendConfig
from infrafoundry.core.exceptions import TerraformError
from infrafoundry.core.provider import ProviderBase
from infrafoundry.core.runners.terraform_runner import TerraformRunner

logger = logging.getLogger(__name__)

MigrationStatus = Literal["migrated", "would_migrate", "skipped", "failed"]

_SAMPLE = 5


class _BackendRenderer(Protocol):
    """The part of a Terraform provider the migrator uses beyond ``ProviderBase``."""

    backend_peer_ids: frozenset[str]

    def render_backend(self) -> bool:
        """Render backend.tf; False when nothing was rendered."""
        ...


@dataclass(frozen=True)
class ProviderMigration:
    """The outcome of migrating one provider's state.

    Attributes:
        provider_id: Provider id.
        status: ``migrated``, ``would_migrate`` (dry run), ``skipped`` or ``failed``.
        resources: Number of resources the local state held.
        location: Remote location the state goes to, when known.
        backup: Path of the local state backup, when one was made.
        detail: Reason for a skip or failure, empty otherwise.
    """

    provider_id: str
    status: MigrationStatus
    resources: int = 0
    location: str | None = None
    backup: Path | None = None
    detail: str = ""


def _location_label(backend: BackendConfig, provider_id: str, provider: ProviderBase) -> str:
    peers = cast(_BackendRenderer, provider).backend_peer_ids
    location = resolve_backend_location(backend, provider_id, peers)
    if location.new is not None:
        return location.new
    if location.field is not None:
        value = location.config.get(location.field)
        if value is not None:
            return str(value)
    return backend.type.value


def _init_failure(init: Mapping[str, Any]) -> str:
    error = init.get("error", "terraform init failed")
    return f"{error}\n{init.get('output', '')}".strip()


def _sample(items: set[str]) -> str:
    shown = sorted(items)[:_SAMPLE]
    more = len(items) - len(shown)
    return ", ".join(shown) + (f" (+{more} more)" if more > 0 else "")


class BackendMigrator:
    """Migrate providers' local Terraform state to the configured remote backend."""

    def __init__(self, runner: TerraformRunner, console: Console) -> None:
        """Create a migrator.

        Args:
            runner: Terraform or OpenTofu runner.
            console: Console for progress output.
        """
        self.runner = runner
        self.console = console

    def run(
        self,
        providers: Mapping[str, ProviderBase],
        backend: BackendConfig,
        *,
        dry_run: bool,
    ) -> list[ProviderMigration]:
        """Migrate each provider in order, stopping at the first failure.

        Args:
            providers: Backend-rendering providers by id, environment already set.
            backend: The environment's remote backend configuration.
            dry_run: Report what would move without touching anything.

        Returns:
            One result per provider processed; providers after a failure are absent.
        """
        results: list[ProviderMigration] = []
        for provider_id, provider in providers.items():
            result = self._migrate_one(provider_id, provider, backend, dry_run=dry_run)
            results.append(result)
            if result.status == "failed":
                break
        return results

    def _migrate_one(
        self,
        provider_id: str,
        provider: ProviderBase,
        backend: BackendConfig,
        *,
        dry_run: bool,
    ) -> ProviderMigration:
        tf_dir = provider.terraform_dir
        recorded = self.runner.recorded_backend_type(tf_dir)
        if recorded is not None and recorded != "local":
            return ProviderMigration(
                provider_id, "skipped", detail=f"already on {recorded} backend"
            )
        try:
            before = self.runner.local_state_addresses(tf_dir)
        except TerraformError as e:
            return ProviderMigration(provider_id, "failed", detail=str(e))
        # A state file holding only outputs has no resources but terraform init still
        # demands its migration, so the skip hinges on the file, not on the address list.
        state_file = tf_dir / "terraform.tfstate"
        if not state_file.is_file() or state_file.stat().st_size == 0:
            return ProviderMigration(provider_id, "skipped", detail="no local state")

        location = _location_label(backend, provider_id, provider)
        if dry_run:
            return ProviderMigration(
                provider_id, "would_migrate", resources=len(before), location=location
            )

        provider.ensure_directories()
        if not cast(_BackendRenderer, provider).render_backend():
            return ProviderMigration(
                provider_id,
                "failed",
                resources=len(before),
                location=location,
                detail="could not render backend.tf from the environment's backend settings",
            )

        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        backup = tf_dir / f"terraform.tfstate.pre-migrate-{stamp}.backup"
        shutil.copy2(state_file, backup)
        self.console.print(f"[dim]Backed up {state_file} to {backup}[/dim]")

        init = self.runner.initialize(tf_dir, migrate_state=True, force_copy=True)
        if not init.get("success"):
            return ProviderMigration(
                provider_id,
                "failed",
                resources=len(before),
                location=location,
                backup=backup,
                detail=_init_failure(init),
            )

        expected = set(before)
        after = set(self.runner.state_list(tf_dir))
        if after != expected:
            parts = []
            if expected - after:
                parts.append(f"missing from the remote: {_sample(expected - after)}")
            if after - expected:
                parts.append(f"unexpected in the remote: {_sample(after - expected)}")
            return ProviderMigration(
                provider_id,
                "failed",
                resources=len(before),
                location=location,
                backup=backup,
                detail="verification failed, "
                + "; ".join(parts)
                + f". The local state is kept; backup at {backup}.",
            )

        # The backup keeps the content; a stale local file would trip the guard.
        state_file.unlink(missing_ok=True)
        logger.info("Migrated %d resources of %s to %s", len(before), provider_id, location)
        return ProviderMigration(
            provider_id, "migrated", resources=len(before), location=location, backup=backup
        )
