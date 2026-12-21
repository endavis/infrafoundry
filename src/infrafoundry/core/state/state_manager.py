"""Refactored state manager - thin coordinator delegating to repositories."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from infrafoundry.core.base_manager import BaseManager
from infrafoundry.core.state.deployment_repository import DeploymentRepository
from infrafoundry.core.state.history_prune import DEFAULT_KEEP_ROLLBACK_POINTS
from infrafoundry.core.state.history_prune import prune_history as _prune_history
from infrafoundry.core.state.indexes import ensure_indexes as _ensure_indexes
from infrafoundry.core.state.lock_repository import LockRepository
from infrafoundry.core.state.models import (
    Base,
    Deployment,
    DeploymentLock,
    DeploymentStatus,
    Resource,
    ResourceState,
)
from infrafoundry.core.state.password_secret import resolve_state_url
from infrafoundry.core.state.pending_on_create import PendingKind, PendingOnCreate
from infrafoundry.core.state.pending_on_create import get_pending as _get_pending
from infrafoundry.core.state.pending_on_create import record_done as _record_done
from infrafoundry.core.state.pending_on_create import record_pending as _record_pending
from infrafoundry.core.state.pending_reloads import get_pending_reloads as _get_pending_reloads
from infrafoundry.core.state.pending_reloads import record_reload_done as _record_reload_done
from infrafoundry.core.state.pending_reloads import (
    record_reload_pending as _record_reload_pending,
)
from infrafoundry.core.state.pool_config import build_engine_kwargs
from infrafoundry.core.state.prune import list_provider_resources as _list_provider_resources
from infrafoundry.core.state.prune import prune_environment as _prune_environment
from infrafoundry.core.state.prune import prune_providers as _prune_providers
from infrafoundry.core.state.reconcile import ReconcileCandidate
from infrafoundry.core.state.reconcile import reconcile_planned as _reconcile_planned
from infrafoundry.core.state.rename import count_environment_rows as _count_environment_rows
from infrafoundry.core.state.rename import rename_environment as _rename_environment
from infrafoundry.core.state.resource_repository import ResourceRepository
from infrafoundry.core.state.singleton_names import (
    rename_legacy_singleton_rows as _rename_legacy_singleton_rows,
)
from infrafoundry.core.state.urls import display_url
from infrafoundry.core.types import DeploymentMetadata, ResourceTrackingMetadata, RollbackData


class StateManager(BaseManager):
    """Manages infrastructure state and deployment history.

    Coordinates between DeploymentRepository and ResourceRepository.
    Thin wrapper that delegates most operations to specialized repositories.
    """

    def __init__(self, connection_string: str | None = None) -> None:
        """Initialize state manager.

        Args:
            connection_string: Database connection string. If None, uses the
                ``INFRAFOUNDRY_STATE_CONNECTION`` environment variable when set, otherwise
                SQLite in the default location.
        """
        # Initialize base manager with logging
        super().__init__()

        if connection_string is None:
            connection_string = os.environ.get("INFRAFOUNDRY_STATE_CONNECTION") or None

        if connection_string is None:
            state_dir = self._determine_state_dir()
            connection_string = f"sqlite:///{state_dir / 'state.db'}"

        self._log_debug(
            f"Initializing StateManager with connection: {display_url(connection_string)}"
        )
        target = resolve_state_url(connection_string)
        self.engine = create_engine(target, **build_engine_kwargs(target))
        self.SessionLocal = sessionmaker(bind=self.engine)

        # Initialize repositories
        self.deployments = DeploymentRepository(self.SessionLocal)
        self.resources = ResourceRepository(self.SessionLocal)
        self.locks = LockRepository(self.SessionLocal)
        self._log_debug("StateManager initialized successfully")

    def initialize(self) -> None:
        """Initialize database schema."""
        self._log_debug("Initializing database schema")
        Base.metadata.create_all(self.engine)
        created = _ensure_indexes(self.engine)
        if created:
            self._log_info(f"Created missing state indexes: {', '.join(created)}")
        renamed = _rename_legacy_singleton_rows(self.SessionLocal)
        if renamed:
            self._log_info(f"Renamed {renamed} legacy OPNsense singleton rows (#1237)")
        self._log_info("Database schema initialized")

    # Deployment operations - delegate to DeploymentRepository
    def create_deployment(
        self,
        environment: str,
        command: str,
        user: str | None = None,
        commit_sha: str | None = None,
        dry_run: bool = False,
        metadata: DeploymentMetadata | None = None,
    ) -> int:
        """Create a new deployment record.

        Args:
            environment: Environment name
            command: Command being executed (plan, apply, destroy)
            user: User executing the deployment
            commit_sha: Git commit SHA
            dry_run: Whether this is a dry run
            metadata: Additional metadata

        Returns:
            ID of created deployment
        """
        return self.deployments.create(
            environment=environment,
            command=command,
            user=user,
            commit_sha=commit_sha,
            dry_run=dry_run,
            metadata=metadata,
        )

    def update_deployment_status(
        self, deployment_id: int, status: DeploymentStatus, error_message: str | None = None
    ) -> None:
        """Update deployment status.

        Args:
            deployment_id: ID of deployment to update
            status: New status
            error_message: Error message if failed
        """
        self.deployments.update_status(deployment_id, status, error_message)

    def update_deployment_rollback_data(
        self, deployment_id: int, rollback_data: RollbackData
    ) -> None:
        """Update deployment with rollback data.

        Args:
            deployment_id: Deployment ID
            rollback_data: Configuration snapshot for rollback
        """
        self.deployments.update_rollback_data(deployment_id, rollback_data)

    def get_deployment_history(
        self,
        environment: str | None = None,
        command: str | None = None,
        status: DeploymentStatus | None = None,
        limit: int = 50,
        exclude_dry_run: bool = False,
    ) -> list[Deployment]:
        """Get deployment history.

        Args:
            environment: Filter by environment (None for all)
            command: Filter by command type (plan, apply, destroy)
            status: Filter by deployment status
            limit: Maximum number of records
            exclude_dry_run: If True, exclude dry-run deployments

        Returns:
            List of Deployment objects
        """
        return self.deployments.get_history(
            environment=environment,
            command=command,
            status=status,
            limit=limit,
            exclude_dry_run=exclude_dry_run,
        )

    def get_rollback_points(self, environment: str, limit: int = 10) -> list[Deployment]:
        """Get available rollback points for an environment.

        Args:
            environment: Environment name
            limit: Maximum number of rollback points

        Returns:
            List of successful apply deployments with rollback data
        """
        return self.deployments.get_rollback_points(environment, limit)

    def get_deployment_by_id(self, deployment_id: int) -> Deployment | None:
        """Get deployment by ID.

        Args:
            deployment_id: Deployment ID

        Returns:
            Deployment object or None
        """
        return self.deployments.get_by_id(deployment_id)

    def log_event(
        self,
        deployment_id: int,
        event_type: str,
        message: str,
        resource_name: str | None = None,
        metadata: ResourceTrackingMetadata | None = None,
    ) -> None:
        """Log a deployment event.

        Args:
            deployment_id: Associated deployment ID
            event_type: Type of event
            message: Event message
            resource_name: Related resource name
            metadata: Additional metadata
        """
        self.deployments.log_event(deployment_id, event_type, message, resource_name, metadata)

    # Environment listing - unions both repositories
    def list_environments(self) -> list[str]:
        """List all distinct environment names from both deployments and resources.

        Returns a sorted union of environments found in the deployment history
        and resource tracking tables.

        Returns:
            Sorted list of unique environment names
        """
        deployment_envs = set(self.deployments.list_environments())
        resource_envs = set(self.resources.list_environments())
        return sorted(deployment_envs | resource_envs)

    def prune_environment(self, environment: str, dry_run: bool = False) -> dict[str, int]:
        """Delete every state row of an environment in one transaction.

        The audit trail (``audit_entries``) is kept.

        Args:
            environment: Environment name
            dry_run: Count the rows without deleting

        Returns:
            Row count per table

        Raises:
            StateError: If another environment's resources reference its deployments
        """
        return _prune_environment(self.SessionLocal, environment, dry_run=dry_run)

    def prune_providers(
        self, environment: str, providers: Sequence[str], dry_run: bool = False
    ) -> dict[str, int]:
        """Delete the rows of some providers in one environment, in one transaction.

        Removes their resources, the dependencies touching them and the deployment
        events stamped with them, plus their health check results. Everything else,
        including the audit trail, stays.

        Args:
            environment: Environment name
            providers: Provider ids, matched exactly (``opnsense@fw-b`` is one instance)
            dry_run: Count the rows without deleting

        Returns:
            Row count per table
        """
        return _prune_providers(self.SessionLocal, environment, providers, dry_run=dry_run)

    def prune_history(
        self,
        cutoff: datetime,
        environment: str | None = None,
        *,
        keep_rollback_points: int = DEFAULT_KEEP_ROLLBACK_POINTS,
        include_audit: bool = False,
        dry_run: bool = False,
    ) -> dict[str, int]:
        """Delete history older than ``cutoff`` that nothing reads, in one transaction.

        See :mod:`infrafoundry.core.state.history_prune` for what always stays.

        Args:
            cutoff: Naive-UTC instant; only older rows can be deleted
            environment: Limit to one environment; ``None`` covers all
            keep_rollback_points: Newest rollback points of each environment that stay
            include_audit: Also delete audit entries older than the cutoff
            dry_run: Count the rows without deleting

        Returns:
            Row count per table
        """
        return _prune_history(
            self.SessionLocal,
            cutoff,
            environment,
            keep_rollback_points=keep_rollback_points,
            include_audit=include_audit,
            dry_run=dry_run,
        )

    def vacuum(self) -> None:
        """Run ``VACUUM`` on a SQLite state database to give freed pages back to the disk."""
        with self.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.exec_driver_sql("VACUUM")

    def list_provider_resources(
        self, environment: str, providers: Sequence[str]
    ) -> list[tuple[str, str, str]]:
        """Return ``(provider, resource_type, name)`` of the rows a provider prune removes."""
        return _list_provider_resources(self.SessionLocal, environment, providers)

    def record_pending_on_create(
        self,
        deployment_id: int,
        provider: str,
        name: str,
        kind: PendingKind,
        address: str = "",
    ) -> None:
        """Record that a resource's ``on_create`` handlers still have to run (#1524).

        Args:
            deployment_id: Deployment the ledger row belongs to
            provider: Provider name
            name: Resource name
            kind: ``resource`` or ``package``
            address: Terraform address of the create outcome
        """
        _record_pending(self.SessionLocal, deployment_id, provider, name, kind, address)

    def record_on_create_done(
        self,
        deployment_id: int,
        provider: str,
        name: str,
        kind: PendingKind,
        address: str = "",
    ) -> None:
        """Record that a resource's ``on_create`` handlers completed.

        Args:
            deployment_id: Deployment the ledger row belongs to
            provider: Provider name
            name: Resource name
            kind: ``resource`` or ``package``
            address: Terraform address of the create outcome
        """
        _record_done(self.SessionLocal, deployment_id, provider, name, kind, address)

    def get_pending_on_create(
        self,
        environment: str,
        kind: PendingKind | None = None,
        provider: str | None = None,
    ) -> list[PendingOnCreate]:
        """Get ``on_create`` obligations that have not completed.

        Args:
            environment: Environment name
            kind: Restrict to one kind
            provider: Restrict to one provider

        Returns:
            Pending obligations, oldest first
        """
        return _get_pending(self.SessionLocal, environment, kind=kind, provider=provider)

    def record_reload_pending(self, deployment_id: int, provider: str, key: str) -> None:
        """Record that a service reload still has to run (#2033).

        Args:
            deployment_id: Deployment the ledger row belongs to
            provider: Provider instance name
            key: Reload key
        """
        _record_reload_pending(self.SessionLocal, deployment_id, provider, key)

    def record_reload_done(self, deployment_id: int, provider: str, key: str) -> None:
        """Record that an owed service reload ran (#2033).

        Args:
            deployment_id: Deployment the ledger row belongs to
            provider: Provider instance name
            key: Reload key
        """
        _record_reload_done(self.SessionLocal, deployment_id, provider, key)

    def get_pending_reloads(self, environment: str, provider: str) -> list[str]:
        """Get the reload keys a failed apply left owed (#2033).

        Args:
            environment: Environment name
            provider: Provider instance name

        Returns:
            Owed reload keys, sorted
        """
        return _get_pending_reloads(self.SessionLocal, environment, provider)

    def reconcile_planned(
        self, environment: str, *, user: str | None = None, dry_run: bool = False
    ) -> tuple[list[ReconcileCandidate], int | None]:
        """Append ``ACTIVE`` rows over stale ``PLANNED`` rows of deployed resources.

        Args:
            environment: Environment name
            user: User recorded on the ``reconcile`` deployment
            dry_run: Report the candidates without writing

        Returns:
            The candidates and the ``reconcile`` deployment id (``None`` if nothing was written)
        """
        return _reconcile_planned(self.SessionLocal, environment, user=user, dry_run=dry_run)

    def count_environment_rows(self, environment: str) -> dict[str, int]:
        """Count the rows a rename of an environment would touch.

        Args:
            environment: Environment name

        Returns:
            Row count per renamed table, plus ``rollback_data`` snapshots
        """
        return _count_environment_rows(self.SessionLocal, environment)

    def rename_environment(
        self, old: str, new: str, dry_run: bool = False, include_locks: bool = True
    ) -> dict[str, int]:
        """Rename every state row of an environment in one transaction.

        The audit trail (``audit_entries``) is kept.

        Args:
            old: Current environment name
            new: New environment name
            dry_run: Count the rows without changing them
            include_locks: Also rename the lock rows; ``False`` when the caller holds
                the lock of ``old``

        Returns:
            Row count per renamed table, plus ``rollback_data`` snapshots

        Raises:
            StateError: If the names are equal, ``old`` has no rows or ``new`` has rows
        """
        return _rename_environment(
            self.SessionLocal, old, new, dry_run=dry_run, include_locks=include_locks
        )

    def count_resources(self, environment: str) -> int:
        """Count tracked resources for an environment.

        Args:
            environment: Environment name

        Returns:
            Number of resources tracked in the database
        """
        return self.resources.count_by_environment(environment)

    # Resource operations - delegate to ResourceRepository
    def track_resource(
        self,
        deployment_id: int,
        environment: str,
        provider: str,
        resource_type: str,
        name: str,
        state: ResourceState,
        config: dict[str, Any] | None = None,
        terraform_id: str | None = None,
        metadata: ResourceTrackingMetadata | None = None,
    ) -> Resource:
        """Track a resource.

        Args:
            deployment_id: Associated deployment ID
            environment: Environment name
            provider: Provider name
            resource_type: Type of resource
            name: Resource name
            state: Current state
            config: Resource configuration
            terraform_id: Terraform resource identifier
            metadata: Additional metadata

        Returns:
            Created Resource object
        """
        return self.resources.track(
            deployment_id=deployment_id,
            environment=environment,
            provider=provider,
            resource_type=resource_type,
            name=name,
            state=state,
            config=config,
            terraform_id=terraform_id,
            metadata=metadata,
        )

    def update_resource_state(
        self, resource_id: int, state: ResourceState, terraform_id: str | None = None
    ) -> None:
        """Update resource state.

        Args:
            resource_id: Resource ID to update
            state: New state
            terraform_id: Updated Terraform ID
        """
        self.resources.update_state(resource_id, state, terraform_id)

    def update_resource(self, resource_id: int, terraform_id: str) -> None:
        """Update resource with Terraform ID.

        Args:
            resource_id: Resource ID to update
            terraform_id: Terraform resource address
        """
        self.resources.update(resource_id, terraform_id)

    def add_resource_dependency(
        self, resource_id: int, depends_on_id: int, dependency_type: str = "explicit"
    ) -> None:
        """Add a dependency between resources.

        Args:
            resource_id: Resource that depends on another
            depends_on_id: Resource that is depended upon
            dependency_type: Type of dependency
        """
        self.resources.add_dependency(resource_id, depends_on_id, dependency_type)

    def get_resources(
        self,
        environment: str | None = None,
        provider: str | None = None,
        resource_type: str | None = None,
        state: ResourceState | None = None,
    ) -> list[Resource]:
        """Query resources with filters.

        Args:
            environment: Filter by environment
            provider: Filter by provider
            resource_type: Filter by resource type
            state: Filter by state

        Returns:
            List of Resource objects
        """
        return self.resources.get_all(environment, provider, resource_type, state)

    def get_managed_resources(self, environment: str, provider: str) -> list[Resource]:
        """Return the rows InfraFoundry currently manages for a provider.

        Args:
            environment: Environment name
            provider: Provider name

        Returns:
            The newest ``ACTIVE`` row of each managed ``(resource_type, name)``
        """
        return self.resources.get_managed(environment, provider)

    def get_resource_by_name(self, environment: str, provider: str, name: str) -> Resource | None:
        """Get a resource by its unique identifiers.

        Args:
            environment: Environment name
            provider: Provider name
            name: Resource name

        Returns:
            Resource object or None
        """
        return self.resources.get_by_name(environment, provider, name)

    # Lock operations - delegate to LockRepository
    def acquire_lock(
        self,
        environment: str,
        ttl_seconds: int,
        locked_by: str,
        deployment_id: int | None = None,
    ) -> DeploymentLock:
        """Acquire an exclusive deployment lock for ``environment``.

        Args:
            environment: Environment name.
            ttl_seconds: Lock TTL in seconds.
            locked_by: Lock holder identifier (e.g. ``user@host:pid``).
            deployment_id: Optional deployment ID to associate with the lock.

        Returns:
            The acquired :class:`DeploymentLock`.
        """
        return self.locks.acquire(environment, ttl_seconds, locked_by, deployment_id)

    def release_lock(
        self,
        environment: str,
        locked_by: str | None = None,
        force: bool = False,
        acquired_at: datetime | None = None,
    ) -> bool:
        """Release the deployment lock on ``environment``.

        Args:
            environment: Environment name.
            locked_by: Optional owner identifier used to guard release.
            force: If True, release regardless of owner.
            acquired_at: ``acquired_at`` of the acquisition being released; the
                row is only deleted while it is still that acquisition.

        Returns:
            True if a lock row was removed, False otherwise.
        """
        return self.locks.release(
            environment, locked_by=locked_by, force=force, acquired_at=acquired_at
        )

    def extend_lock(
        self,
        environment: str,
        locked_by: str,
        new_expires_at: datetime,
        acquired_at: datetime | None = None,
    ) -> bool:
        """Extend the expiration of an owned deployment lock.

        Args:
            environment: Environment name.
            locked_by: Owner identifier; extension only succeeds when it
                matches the current holder.
            new_expires_at: New absolute expiration timestamp.
            acquired_at: ``acquired_at`` of the caller's acquisition, if known.

        Returns:
            True if the row was updated, False when missing or owned by
            another holder.
        """
        return self.locks.extend(environment, locked_by, new_expires_at, acquired_at=acquired_at)

    def get_lock(self, environment: str) -> DeploymentLock | None:
        """Return the current lock row for ``environment`` if any."""
        return self.locks.get(environment)

    def list_locks(self) -> list[DeploymentLock]:
        """Return all deployment lock rows."""
        return self.locks.list_all()

    def cleanup_stale_locks(self) -> int:
        """Remove all expired locks; return count removed."""
        return self.locks.cleanup_stale()

    def cleanup(self) -> None:
        """Cleanup database resources (required by BaseManager).

        Closes database engine and releases connections.
        """
        if hasattr(self, "engine"):
            self._log_debug("Disposing database engine")
            self.engine.dispose()
            self._log_debug("StateManager cleanup complete")

    def _determine_state_dir(self) -> Path:
        """Determine a writable directory for SQLite state when no DSN provided."""
        env_override = os.getenv("INFRAFOUNDRY_STATE_HOME")
        candidates: list[Path] = []
        if env_override:
            candidates.append(Path(env_override))
        candidates.append(Path.home() / ".infrafoundry")
        candidates.append(Path.cwd() / ".infrafoundry")
        candidates.append(Path(tempfile.gettempdir()) / "infrafoundry")

        for candidate in candidates:
            try:
                candidate.mkdir(parents=True, exist_ok=True)
                probe = candidate / ".write_test"
                with probe.open("w", encoding="utf-8"):
                    pass
                probe.unlink(missing_ok=True)
                if env_override and candidate != Path(env_override):
                    self._log_warning(
                        "Falling back to writable state directory %s despite "
                        "INFRAFOUNDRY_STATE_HOME setting",
                        chosen=str(candidate),
                    )
                return candidate
            except OSError as exc:
                self._log_warning(f"Unable to use state directory {candidate}: {exc}")

        raise RuntimeError("Unable to locate writable directory for InfraFoundry state database.")
