"""Runner for OpenWrt devices through generated ``community.openwrt`` playbooks (ADR-0028).

``OpenWrtAnsibleRunner`` acts only for the ``openwrt`` provider and its
``openwrt@<device>`` instances (ADR-0035). It is separate
from the generic ``AnsibleRunner`` on purpose: that runner is not an IaC runner, runs
one ``playbook.yml`` per provider without ``--diff`` and returns no per-resource
outcomes. This runner shells out to the same ``ansible-playbook`` and the same
collection, runs ``openwrt.yml`` only, and reports outcomes the executor can record.

``plan`` runs ``--check --diff`` with the JSON stdout callback. ``apply`` runs that
check pass first and refuses a plan that could cut the management connection, then runs
the playbook for real; the playbook commits with ``ubus`` rollback and confirms after
reconnecting. Core never imports the provider package: the runner talks to it through
the structural ``_OpenWrtProvider`` protocol.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess  # nosec B404  # required for running ansible-playbook
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol, cast, override

from rich.console import Console
from rich.markup import escape

from infrafoundry.core.approved_plan import sorted_material, with_fingerprint
from infrafoundry.core.managed_set import ManagedResources, ReleasedResource
from infrafoundry.core.provider import ProviderBase, ResourceConfig
from infrafoundry.core.provider_instances import split_provider_id
from infrafoundry.core.result_types import (
    ApplyResult,
    DestroyResult,
    DriftInfo,
    PlanResult,
    drift_info_from_counts_plan,
)
from infrafoundry.core.runners.base_runner import BaseRunner
from infrafoundry.core.types import ResourceOutcome

logger = logging.getLogger(__name__)

FIRMWARE_TYPE = "glinet.firmware"
"""Resource type the plan reports on (the provider package owns the definition, ADR-0036)."""

TAILSCALE_TYPE = "glinet.tailscale"
"""Resource type the runner hands to the provider's Tailscale hooks (ADR-0044)."""

TAILSCALE_ADDRESS_PREFIX = "openwrt_glinet_tailscale"
"""Pseudo address prefix of its outcomes (the provider package owns the definition)."""

ANSIBLE_BINARY = "ansible-playbook"
"""The executable the runner resolves and runs (``tool_name`` is only the registry key)."""

JSON_CALLBACK = "ansible.posix.json"
"""Stdout callback that prints one JSON document with every task's result."""

STDERR_TAIL = 400
"""Characters of stderr kept in an error message."""


class _Rendered(Protocol):
    """What the runner reads from a rendered run."""

    ansible_dir: Path
    tags: list[str]

    @property
    def playbook(self) -> str:
        """The playbook file name."""
        ...


class _RunResult(Protocol):
    """What the runner reads from an interpreted run."""

    success: bool
    error: str | None
    rollback_pending: bool
    refusals: list[str]
    reconnect_host: str | None
    outcomes: list[ResourceOutcome]
    released: list[ReleasedResource]
    counts: dict[str, int]
    pending_packages: list[str]

    @property
    def has_changes(self) -> bool:
        """True when any object changes."""
        ...

    def summary_lines(self) -> list[str]:
        """Human-readable summary lines."""
        ...


class _OpenWrtProvider(Protocol):
    """What the runner needs from the OpenWrt provider."""

    def render_run(
        self,
        env_name: str,
        resources: list[ResourceConfig],
        *,
        mode: str = "apply",
        add_only: bool = False,
        managed_resources: Mapping[str, list[ResourceConfig]] | None = None,
        target_resources: list[str] | None = None,
    ) -> _Rendered:
        """Write the run's files."""
        ...

    def parse_run(self, raw: str, run: _Rendered, *, check: bool) -> _RunResult:
        """Interpret the run's JSON output."""
        ...

    def deletable_types(self) -> set[str]:
        """Resource types the provider can delete."""
        ...


def _run(argv: list[str], cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run ``ansible-playbook`` with captured output (patched in tests)."""
    return subprocess.run(  # list argv, no shell (B603 is skipped project-wide)
        argv, cwd=cwd, env=env, capture_output=True, text=True, check=False
    )


class OpenWrtAnsibleRunner(BaseRunner):
    """Plans and applies changes to an OpenWrt device with ``ansible-playbook``."""

    _tool_name = "openwrt_ansible"
    """Registry key (the registry would otherwise derive ``openwrtansible``)."""

    def __init__(self, console: Console | None = None) -> None:
        """Initialize the runner.

        Args:
            console: Rich console for output (creates default if None)
        """
        super().__init__(console)

    @property
    @override
    def tool_name(self) -> str:
        """Return the registry key; ``generate_openwrt_ansible`` is the dispatch hook."""
        return "openwrt_ansible"

    @property
    @override
    def is_iac_runner(self) -> bool:
        """The runner provisions the device, so it auto-runs on plan/apply."""
        return True

    @property
    @override
    def priority(self) -> int:
        """Run before Terraform, like the other direct runners."""
        return -10

    @property
    @override
    def tool_path(self) -> str:
        """Return the path of ``ansible-playbook``.

        Raises:
            FileNotFoundError: If ``ansible-playbook`` is not on PATH.
        """
        path = shutil.which(ANSIBLE_BINARY)
        if path is None:
            raise FileNotFoundError(
                f"{ANSIBLE_BINARY} not found on PATH. Please install {ANSIBLE_BINARY}."
            )
        return path

    @override
    def is_available(self) -> bool:
        """Return True if ``ansible-playbook`` is on PATH."""
        try:
            self.tool_path  # noqa: B018  # the lookup is the check
        except FileNotFoundError:
            return False
        return True

    @override
    def initialize(self, working_dir: Path, **kwargs: Any) -> dict[str, Any]:
        """No-op initialization."""
        return {"success": True, "output": "no init required"}

    @staticmethod
    def _supports(provider: ProviderBase) -> bool:
        """Return True for the openwrt provider and its device instances only."""
        name = getattr(provider, "name", None)
        return (
            isinstance(name, str)
            and split_provider_id(name)[0] == "openwrt"
            and callable(getattr(provider, "generate_openwrt_ansible", None))
        )

    @staticmethod
    def _label(provider: ProviderBase) -> str:
        """Return the output label: ``openwrt_ansible`` or ``openwrt_ansible[<device>]``.

        The bracket appears only when the provider reports a device label (``devices:``
        declared); anything else, including a mock, gets the plain label.
        """
        getter = getattr(provider, "device_label", None)
        env_name = getattr(provider, "_current_environment", None)
        if callable(getter) and isinstance(env_name, str) and env_name:
            device = getter(env_name)
            if isinstance(device, str) and device:
                # Escaped: Rich would read ``[office]`` as a style tag and drop it.
                return escape(f"openwrt_ansible[{device}]")
        return "openwrt_ansible"

    @staticmethod
    def _env_name(provider: ProviderBase, kwargs: dict[str, Any]) -> str:
        """Return the active environment name.

        Raises:
            RuntimeError: If neither the run nor the provider names an environment.
        """
        env_name = kwargs.get("env_name") or getattr(provider, "_current_environment", None)
        if not env_name:
            raise RuntimeError(
                "OpenWrtAnsibleRunner requires provider.set_environment(env_name) "
                "to be called before plan."
            )
        return str(env_name)

    @staticmethod
    def _load_resources(provider: ProviderBase, env_name: str) -> list[ResourceConfig]:
        """Read this provider's resources for the environment."""
        from infrafoundry.core.config import ConfigManager

        config_dir = getattr(provider, "config_dir", None)
        if not isinstance(config_dir, Path):
            return []
        manager = ConfigManager(config_dir)
        if not manager.load_environment(env_name):
            return []
        return [
            r
            for r in manager.get_all_resources_all_providers(env_name)
            if r.provider == provider.name
        ]

    def _playbook(
        self,
        run: _Rendered,
        *,
        check: bool,
        reconnect_host: str | None = None,
        label: str = "openwrt_ansible",
    ) -> tuple[str, str | None]:
        """Run the playbook once; return ``(stdout, error)``.

        The error is set when ``ansible-playbook`` cannot run or printed no output.
        """
        try:
            argv = [self.tool_path, "-i", "inventory.yml", run.playbook]
        except FileNotFoundError:
            return "", f"{ANSIBLE_BINARY} not found on PATH"
        if check:
            argv += ["--check", "--diff"]
        if run.tags:
            argv += ["--tags", ",".join(run.tags)]
        if reconnect_host:
            argv += ["-e", f"infrafoundry_reconnect_host={reconnect_host}"]
        # Host-key checking is forced on: an ANSIBLE_HOST_KEY_CHECKING=False in the
        # caller's environment would otherwise override the generated ansible.cfg.
        env = {
            **os.environ,
            "ANSIBLE_STDOUT_CALLBACK": JSON_CALLBACK,
            "ANSIBLE_HOST_KEY_CHECKING": "True",
        }
        self.console.print(f"  [dim]{label}: {'check' if check else 'run'} {run.playbook}[/dim]")
        try:
            result = _run(argv, run.ansible_dir, env)
        except OSError as exc:
            return "", f"{ANSIBLE_BINARY} could not run: {exc}"
        if not result.stdout.strip():
            tail = (result.stderr or "").strip()[-STDERR_TAIL:]
            return "", f"{ANSIBLE_BINARY} exited {result.returncode} with no output: {tail}"
        return result.stdout, None

    def _pass(
        self,
        provider: ProviderBase,
        run: _Rendered,
        *,
        check: bool,
        reconnect_host: str | None = None,
    ) -> tuple[_RunResult | None, str | None]:
        """Run and interpret one pass; return ``(result, error)``.

        A provider that reports an ``empty_result`` for the run (a device whose only
        resource is ``glinet.firmware``) is not sent a playbook.
        """
        empty = getattr(provider, "empty_result", None)
        if callable(empty):
            skipped = empty(run)
            if skipped is not None:
                return cast(_RunResult, skipped), None
        stdout, error = self._playbook(
            run, check=check, reconnect_host=reconnect_host, label=self._label(provider)
        )
        if error is not None:
            return None, error
        try:
            return cast(_OpenWrtProvider, provider).parse_run(stdout, run, check=check), None
        except ValueError as exc:
            return None, str(exc)

    def _ucode_packages(
        self,
        provider: ProviderBase,
        run: _Rendered,
        kwargs: dict[str, Any],
        purpose: str,
    ) -> list[str]:
        """Ask the provider which ucode module packages the run lacks (#2143, ADR-0062).

        A provider without the hook, or a hook that reports nothing, means the run goes on as
        before.

        Raises:
            Exception: Whatever the hook raises (the modules are missing and may not be
                installed); the caller fails the run with it.
        """
        hook = getattr(provider, "missing_ucode_packages", None)
        if not callable(hook):
            return []
        if purpose == "plan" and kwargs.get("read_only"):
            purpose = "drift"
        found = hook(run, purpose=purpose)
        if not isinstance(found, list) or not all(isinstance(p, str) for p in found):
            return []
        return list(found)

    def install_prerequisites(
        self, provider: ProviderBase, packages: list[str], **kwargs: Any
    ) -> dict[str, Any]:
        """Install the packages a plan listed as ``prerequisites`` (#2143).

        Args:
            provider: The OpenWrt provider.
            packages: The packages the approved plan named.
            **kwargs: ``env_name`` overrides the provider's current environment.

        Returns:
            ``{"success": bool, "error": str | None}``.
        """
        hook = getattr(provider, "install_ucode_packages", None)
        if not self._supports(provider) or not callable(hook):
            return {"success": False, "error": "this provider cannot install packages"}
        try:
            env_name = self._env_name(provider, kwargs)
            self.console.print(
                f"  [dim]{self._label(provider)}: installing {escape(' '.join(packages))}[/dim]"
            )
            hook(env_name, list(packages))
        except Exception as exc:
            logger.warning("openwrt_ansible package install failed: %s", type(exc).__name__)
            return {"success": False, "error": str(exc)}
        return {"success": True, "error": None}

    def _check_pass(
        self, provider: ProviderBase, kwargs: dict[str, Any], verb: str = "plan"
    ) -> tuple[_Rendered | None, _RunResult | None, str | None, list[ResourceConfig]]:
        """Render and run the check pass shared by ``plan`` and ``apply``.

        Returns:
            ``(run, result, error, resources)``; ``resources`` are the provider's loaded
            resources, so the caller does not load them twice. A Tailscale refusal (#1746)
            comes back as ``error`` before anything runs.
        """
        env_name = self._env_name(provider, kwargs)
        resources = self._load_resources(provider, env_name)
        refusals = self._tailscale_refusals(provider, kwargs, resources)
        if refusals:
            return None, None, self._refusal_lines(verb, refusals), resources
        target_resources = kwargs.get("target_resources")
        run = cast(_OpenWrtProvider, provider).render_run(
            env_name,
            resources,
            mode="apply",
            add_only=bool(kwargs.get("add_only", False)) or bool(target_resources),
            managed_resources=kwargs.get("managed_resources"),
            target_resources=target_resources,
        )
        packages = self._ucode_packages(provider, run, kwargs, verb)
        if packages and verb == "plan":
            pending = getattr(provider, "pending_packages_result", None)
            if callable(pending):
                return run, cast(_RunResult, pending(packages)), None, resources
        elif packages:
            outcome = self.install_prerequisites(provider, packages, env_name=env_name)
            if not outcome["success"]:
                return run, None, outcome["error"], resources
        result, error = self._pass(provider, run, check=True)
        return run, result, error, resources

    @staticmethod
    def _refusal_lines(verb: str, refusals: list[str]) -> str:
        return f"openwrt {verb} refused, it could cut the management connection:\n" + "\n".join(
            f"- {r}" for r in refusals
        )

    @classmethod
    def _refusal_text(cls, verb: str, result: _RunResult) -> str:
        return cls._refusal_lines(verb, result.refusals)

    def _tailscale_refusals(
        self,
        provider: ProviderBase,
        kwargs: dict[str, Any],
        resources: list[ResourceConfig],
    ) -> list[str]:
        """Ask the provider whether a ``glinet.tailscale`` resource could cut management."""
        hook = getattr(provider, "tailscale_refusals", None)
        mine = self._tailscale_resources(resources, kwargs)
        if not callable(hook) or not mine:
            return []
        return list(hook(self._env_name(provider, kwargs), mine))

    def _print_firmware(
        self, provider: ProviderBase, kwargs: dict[str, Any], resources: list[ResourceConfig]
    ) -> None:
        """Print the firmware offer lines (ADR-0036); never changes the plan's outcome.

        Skipped for add-only (drift) runs and when ``target_resources`` excludes every
        ``glinet.firmware`` resource, so scheduled drift runs never log in to the router.
        """
        hook = getattr(provider, "firmware_plan_lines", None)
        if not callable(hook) or kwargs.get("add_only"):
            return
        targets = kwargs.get("target_resources")
        firmware = [r for r in resources if r.type == FIRMWARE_TYPE]
        if targets:
            firmware = [r for r in firmware if r.name in targets]
        if not firmware:
            return
        try:
            lines = hook(self._env_name(provider, kwargs), firmware)
        except Exception as exc:  # a firmware check must never fail the plan
            logger.warning("openwrt_ansible firmware check failed: %s", type(exc).__name__)
            return
        label = self._label(provider)
        for line, warning in lines:
            style = "yellow" if warning else "dim"
            self.console.print(f"  [{style}]{label}: {escape(line)}[/{style}]")

    def _print_certificates(self, provider: ProviderBase, kwargs: dict[str, Any]) -> None:
        """Print a warning per installed certificate the router no longer serves (#1687).

        Skipped for add-only (drift) runs and targeted runs, so scheduled drift runs never
        contact the router's web port. A failing check never fails the plan.
        """
        hook = getattr(provider, "certificate_plan_lines", None)
        if not callable(hook) or kwargs.get("add_only") or kwargs.get("target_resources"):
            return
        try:
            lines = hook(self._env_name(provider, kwargs))
        except Exception as exc:  # a certificate check must never fail the plan
            logger.warning("openwrt_ansible certificate check failed: %s", type(exc).__name__)
            return
        label = self._label(provider)
        for line, warning in lines:
            style = "yellow" if warning else "dim"
            self.console.print(f"  [{style}]{label}: {escape(line)}[/{style}]")

    @staticmethod
    def _tailscale_resources(
        resources: list[ResourceConfig], kwargs: dict[str, Any]
    ) -> list[ResourceConfig]:
        """Return the ``glinet.tailscale`` resources the run covers (``target_resources``)."""
        found = [r for r in resources if r.type == TAILSCALE_TYPE]
        targets = kwargs.get("target_resources")
        if targets:
            found = [r for r in found if r.name in targets]
        return found

    def _tailscale_plan(
        self,
        provider: ProviderBase,
        kwargs: dict[str, Any],
        resources: list[ResourceConfig],
    ) -> tuple[list[str], int]:
        """Ask the provider for the Tailscale version change; ``(lines, changes)``.

        Raises:
            Exception: Whatever the hook raises; the caller fails the plan with it.
        """
        hook = getattr(provider, "tailscale_plan", None)
        mine = self._tailscale_resources(resources, kwargs)
        if not callable(hook) or not mine:
            return [], 0
        lines, changes = hook(self._env_name(provider, kwargs), mine)
        return list(lines), int(changes)

    def plan(self, provider: ProviderBase, **kwargs: Any) -> PlanResult:
        """Diff the YAML against the device with a check-mode run; writes nothing.

        Args:
            provider: The OpenWrt provider.
            **kwargs: ``add_only`` suppresses deletes (drift runs); ``target_resources``
                restricts the run and implies add-only; ``managed_resources`` holds the
                managed rows by type (ADR-0018); ``env_name`` overrides the provider's
                current environment.
        """
        if not self._supports(provider):
            return PlanResult(success=True, has_changes=False, changes_summary="No changes")
        try:
            run, result, error, resources = self._check_pass(provider, kwargs, "plan")
        except Exception as exc:
            logger.exception("openwrt_ansible plan failed")
            return PlanResult(success=False, error=str(exc))
        if error is not None or result is None:
            return PlanResult(success=False, error=error or "openwrt plan failed")
        if not result.success:
            return PlanResult(success=False, error=result.error or "openwrt plan failed")
        if result.refusals:
            return PlanResult(success=False, error=self._refusal_text("plan", result))
        try:
            tailscale_lines, tailscale_changes = self._tailscale_plan(provider, kwargs, resources)
        except Exception as exc:  # a version that cannot be planned fails the plan (ADR-0044)
            logger.warning("openwrt_ansible tailscale plan failed: %s", type(exc).__name__)
            return PlanResult(success=False, error=str(exc))
        lines = result.summary_lines()
        for line in lines:
            self.console.print(f"  [dim]{self._label(provider)}: {escape(line)}[/dim]")
        for line in tailscale_lines:
            self.console.print(f"  [dim]{self._label(provider)}: {escape(line)}[/dim]")
        self._print_firmware(provider, kwargs, resources)
        self._print_certificates(provider, kwargs)
        counts = dict(result.counts)
        if tailscale_changes:
            counts["update"] = counts.get("update", 0) + tailscale_changes
            lines = [*lines, *(ln for ln in tailscale_lines if "up to date" not in ln)]
        has_changes = result.has_changes or tailscale_changes > 0
        pending = getattr(result, "pending_packages", None)
        packages = list(pending) if isinstance(pending, list) else []
        planned = PlanResult(
            success=True,
            has_changes=has_changes,
            changes_summary=" | ".join(lines) if has_changes else "No changes",
            output=json.dumps(counts),
        )
        if packages:
            planned["prerequisites"] = packages
        return with_fingerprint(
            planned,
            kwargs.get("plan_key"),
            lambda: self._plan_material(run, result, tailscale_lines, tailscale_changes, packages),
        )

    @staticmethod
    def _plan_material(
        run: Any,
        result: Any,
        tailscale_lines: list[str],
        tailscale_changes: int,
        packages: list[str] | None = None,
    ) -> dict[str, Any]:
        """Return what the apply would write: the rendered playbook and the check pass (#2083).

        Raises:
            OSError: If the rendered playbook cannot be read.
        """
        playbook = (run.ansible_dir / run.playbook).read_text(encoding="utf-8")
        material: dict[str, Any] = {
            "playbook": playbook,
            "counts": dict(result.counts),
            "changed": sorted(getattr(result, "changed", [])),
            "details": sorted(getattr(result, "details", [])),
            "diffs": getattr(result, "diffs", {}),
            "released": sorted_material(result.released),
            "tailscale": {"lines": sorted(tailscale_lines), "changes": tailscale_changes},
        }
        if packages:
            material["packages"] = sorted(packages)
        return material

    def parse_plan_for_drift(self, plan_result: PlanResult) -> DriftInfo:
        """Count the changes of a plan run add-only, from its structured output.

        Args:
            plan_result: Result of :meth:`plan`.
        """
        return drift_info_from_counts_plan(plan_result)

    def apply(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> ApplyResult:
        """Check the plan, then run the playbook for real.

        A plan that could cut the management connection is refused before any write.
        If the device does not confirm the commit it reverts by itself, and the result
        says so.

        Args:
            provider: The OpenWrt provider.
            auto_approve: Ignored; the run is always approved.
            **kwargs: ``add_only`` suppresses deletes; ``target_resources`` restricts the
                run and implies add-only; ``managed_resources`` holds the managed rows by
                type (ADR-0018); ``env_name`` overrides the provider's current environment.
        """
        if not self._supports(provider):
            return ApplyResult(success=True, resources_created=0, resources_updated=0)
        try:
            run, checked, error, resources = self._check_pass(provider, kwargs, "apply")
            if error is not None or checked is None or run is None:
                return ApplyResult(success=False, error=error or "openwrt check failed")
            if not checked.success:
                return ApplyResult(success=False, error=checked.error or "openwrt check failed")
            if checked.refusals:
                return ApplyResult(success=False, error=self._refusal_text("apply", checked))
            result, error = self._pass(
                provider, run, check=False, reconnect_host=checked.reconnect_host
            )
        except Exception as exc:
            logger.exception("openwrt_ansible apply failed")
            return ApplyResult(success=False, error=str(exc))
        if error is not None or result is None:
            return ApplyResult(success=False, error=error or "openwrt apply failed")
        applied = ApplyResult(
            success=result.success,
            resources_created=result.counts.get("create", 0),
            resources_updated=result.counts.get("update", 0),
            resources_deleted=result.counts.get("delete", 0),
        )
        applied["resource_outcomes"] = result.outcomes
        applied["resource_outcomes_summary"] = [o.to_dict() for o in result.outcomes]
        if not result.success:
            applied["error"] = result.error or "openwrt apply failed"
            return applied
        released = list(result.released)
        outcomes = list(result.outcomes)
        tailscale_error = self._apply_tailscale(provider, kwargs, resources, outcomes, released)
        applied["resource_outcomes"] = outcomes
        applied["resource_outcomes_summary"] = [o.to_dict() for o in outcomes]
        for outcome in outcomes[len(result.outcomes) :]:
            if outcome.action == "create":
                applied["resources_created"] = applied.get("resources_created", 0) + 1
            elif outcome.action == "update":
                applied["resources_updated"] = applied.get("resources_updated", 0) + 1
        if released:
            applied["released_resources"] = released
        if tailscale_error is not None:
            applied["success"] = False
            applied["error"] = tailscale_error
        return applied

    def _apply_tailscale(
        self,
        provider: ProviderBase,
        kwargs: dict[str, Any],
        resources: list[ResourceConfig],
        outcomes: list[ResourceOutcome],
        released: list[ReleasedResource],
    ) -> str | None:
        """Install the declared Tailscale version after a good ansible pass (ADR-0044).

        Appends the hook's outcomes to ``outcomes`` and the rows of removed resources to
        ``released`` (a full apply only; the device is not touched for a removal).

        Returns:
            An error message, or ``None``.
        """
        managed = kwargs.get("managed_resources") or {}
        rows = {r.name for r in managed.get(TAILSCALE_TYPE, [])}
        mine = self._tailscale_resources(resources, kwargs)
        if not kwargs.get("add_only") and not kwargs.get("target_resources"):
            declared = {r.name for r in resources if r.type == TAILSCALE_TYPE}
            released.extend(
                ReleasedResource(resource_type=TAILSCALE_TYPE, name=name)
                for name in sorted(rows - declared)
            )
        hook = getattr(provider, "tailscale_apply", None)
        if not callable(hook) or not mine:
            return None
        try:
            outcomes.extend(hook(self._env_name(provider, kwargs), mine, rows))
        except Exception as exc:  # the message names what was kept or restored
            logger.warning("openwrt_ansible tailscale apply failed: %s", type(exc).__name__)
            return str(exc)
        return None

    def destroy(
        self, provider: ProviderBase, auto_approve: bool = True, **kwargs: Any
    ) -> DestroyResult:
        """Delete the declared objects that can be deleted; forget the others.

        Args:
            provider: The OpenWrt provider.
            auto_approve: Ignored; the run is always approved.
            **kwargs: ``target_resources`` restricts the run; ``env_name`` overrides the
                provider's current environment.
        """
        if not self._supports(provider):
            return DestroyResult(success=True, resources_destroyed=0)
        try:
            env_name = self._env_name(provider, kwargs)
            resources = self._load_resources(provider, env_name)
            run = cast(_OpenWrtProvider, provider).render_run(
                env_name,
                resources,
                mode="destroy",
                target_resources=kwargs.get("target_resources"),
            )
            self._ucode_packages(provider, run, kwargs, "destroy")
            result, error = self._pass(provider, run, check=False)
        except Exception as exc:
            logger.exception("openwrt_ansible destroy failed")
            return DestroyResult(success=False, error=str(exc))
        if error is not None or result is None:
            return DestroyResult(success=False, error=error or "openwrt destroy failed")
        outcomes = list(result.outcomes)
        tailscale_hook = getattr(provider, "tailscale_destroy_outcomes", None)
        if callable(tailscale_hook) and result.success:
            outcomes.extend(tailscale_hook(self._tailscale_resources(resources, kwargs)))
        destroyed = DestroyResult(success=result.success, resources_destroyed=len(outcomes))
        destroyed["resource_outcomes"] = outcomes
        destroyed["resource_outcomes_summary"] = [o.to_dict() for o in outcomes]
        if not result.success:
            destroyed["error"] = result.error or "openwrt destroy failed"
        return destroyed

    def needs_managed_dispatch(
        self, provider: ProviderBase, managed_resources: ManagedResources
    ) -> bool:
        """Return True if managed objects need deleting though no YAML remains (#1260).

        Args:
            provider: Provider with no resources in the environment's YAML.
            managed_resources: Managed resources by type.

        Returns:
            True for the openwrt provider when a deletable type has managed rows.
        """
        if not self._supports(provider):
            return False
        deletable = cast(_OpenWrtProvider, provider).deletable_types()
        return any(rows for type_name, rows in managed_resources.items() if type_name in deletable)

    def get_resource_ids(self, provider: ProviderBase) -> dict[str, str]:
        """Return no ids: anonymous UCI sections have no stable identifier."""
        return {}
