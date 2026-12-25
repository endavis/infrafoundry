"""Drift detection for infrastructure resources."""

from typing import Any, cast, override

from infrafoundry.core.base_manager import BaseManager
from infrafoundry.core.config import ConfigManager
from infrafoundry.core.config.models import EnvironmentConfig, IaCTool
from infrafoundry.core.events import EventManager, EventType
from infrafoundry.core.exceptions import (
    ConfigurationError,
    InfraFoundryError,
    ProviderFilterError,
    TerraformError,
)
from infrafoundry.core.managed_set import build_managed_resources
from infrafoundry.core.protocols import DriftDetectable, Plannable
from infrafoundry.core.provider import ProviderBase
from infrafoundry.core.result_types import (
    DriftInfo,
    PlanResult,
    drift_check_failed,
    failed_drift_info,
)
from infrafoundry.core.runners import BaseRunner, RunnerRegistry
from infrafoundry.core.state import StateManager
from infrafoundry.core.transient import provider_offline_reason


def _enforce_plan_success(plan_result: PlanResult, drift_info: DriftInfo) -> DriftInfo:
    """Return a failed check when the plan failed, whatever the runner's parser said.

    A plan skipped on purpose is a success and keeps the parsed result. A runner's
    ``parse_plan_for_drift`` that reports no drift for a failed plan cannot make the
    check look clean (#2011).

    Args:
        plan_result: The runner's plan result.
        drift_info: What the runner's ``parse_plan_for_drift`` returned for it.

    Returns:
        ``drift_info``, or a failed-check result when the plan did not succeed.
    """
    if plan_result.get("success") or plan_result.get("skipped"):
        return drift_info
    summary = plan_result.get("error") or drift_info.get("summary") or "plan failed"
    return failed_drift_info(str(summary), str(plan_result.get("output") or ""))


def _merge_drift(infos: list[DriftInfo]) -> DriftInfo:
    """Combine the drift results of several direct runners of one provider (#2103).

    The counts are added and the summaries of the runners that found changes are joined. When
    a runner's check failed, ``parsed`` is ``False`` and the other runners' changes are kept.

    Args:
        infos: One result per runner; one entry is returned unchanged.

    Returns:
        The combined drift information.
    """
    if len(infos) == 1:
        return infos[0]
    changed = [i for i in infos if i["has_changes"]]
    failed = [i for i in infos if i.get("parsed") is False]
    summaries = [i["summary"] for i in changed]
    if not changed:
        summaries = [i["summary"] for i in (failed or infos[:1])]
    merged = DriftInfo(
        has_changes=bool(changed),
        summary=" | ".join(summaries),
        to_add=sum(i.get("to_add", 0) for i in infos),
        to_change=sum(i.get("to_change", 0) for i in infos),
        to_destroy=sum(i.get("to_destroy", 0) for i in infos),
        raw_output="\n".join(r for i in infos if (r := i.get("raw_output"))),
    )
    if any("to_import" in i for i in infos):
        merged["to_import"] = sum(i.get("to_import", 0) for i in infos)
    if failed:
        merged["parsed"] = False
    return merged


class DriftDetector(BaseManager):
    """Detects infrastructure drift from declared configuration."""

    def __init__(
        self,
        config_manager: ConfigManager,
        runner_registry: RunnerRegistry,
        event_manager: EventManager,
        providers: dict[str, ProviderBase],
        state_manager: StateManager | None = None,
    ) -> None:
        """Initialize drift detector.

        Args:
            config_manager: Configuration manager instance
            runner_registry: Registry for creating tool runners
            event_manager: Event manager for notifications
            providers: Dict of registered provider instances
            state_manager: State manager that supplies the managed rows a direct runner
                needs to tell an adopted resource (``update``) from a new one (``create``),
                as ``infra plan`` does (ADR-0018, #1495). Without it no managed set is passed.
        """
        super().__init__()
        self.config_manager = config_manager
        self.runner_registry = runner_registry
        self.event_manager = event_manager
        self.providers = providers
        self.state_manager = state_manager

    def detect(
        self, env_name: str, *, strict: bool = False, provider_filter: list[str] | None = None
    ) -> dict[str, Any]:
        """Detect infrastructure drift from declared configuration.

        Compares the actual infrastructure state (from Terraform state) with
        the declared configuration to identify resources that have been
        modified, added, or deleted outside of InfraFoundry.

        A provider with a drift-detectable direct runner (not Terraform or OpenTofu,
        for example MikroTik, ADR-0026, or OPNsense, ADR-0014) is planned add-only and
        read-only through that runner instead of Terraform.

        Args:
            env_name: Environment name
            strict: Fail instead of skipping a transient instance that is unreachable.
            provider_filter: Exact provider ids to check (``openwrt@spare``); ``None`` or
                empty checks every provider.

        Raises:
            ProviderFilterError: If ``provider_filter`` names a provider the environment
                has no resources for.

        Returns:
            Dict with drift detection results per provider:
                {
                    "provider_name": {
                        "has_changes": bool,
                        "to_add": int,
                        "to_change": int,
                        "to_destroy": int,
                        "summary": str,
                        "raw_output": str,
                        "parsed": False,  # the check failed or the plan output was unparsable
                        "skipped": True,  # only for an offline transient instance (#1753)
                    }
                }
        """
        # Emit drift check started event
        self.event_manager.emit_event(
            EventType.DRIFT_CHECK_STARTED,
            env_name,
            {"environment": env_name},
        )

        self._log_info(f"Checking for drift in: {env_name}")

        results = {}
        drift_detected = False

        # Resolve IaC tool from environment config
        iac_tool = IaCTool.TERRAFORM
        env_config: EnvironmentConfig | None = None
        try:
            env_config = self.config_manager.load_environment(env_name)
            iac_tool = env_config.iac_tool
        except FileNotFoundError:
            pass  # Use default (terraform) when no env config exists

        # Dynamically create the runner for the configured IaC tool
        terraform_runner = self.runner_registry.create_runner(iac_tool.value)
        if not terraform_runner:
            raise InfraFoundryError(f"Could not create {iac_tool.value} runner")

        try:
            # Get all resources and discover providers dynamically
            all_resources = self.config_manager.get_all_resources_all_providers(env_name)

            # Group resources by provider
            resources_by_provider: dict[str, list[Any]] = {}
            for resource in all_resources:
                if resource.provider not in resources_by_provider:
                    resources_by_provider[resource.provider] = []
                resources_by_provider[resource.provider].append(resource)

            if provider_filter:
                requested = list(dict.fromkeys(provider_filter))
                unknown = [name for name in requested if name not in resources_by_provider]
                if unknown:
                    raise ProviderFilterError(
                        requested=unknown, available=list(resources_by_provider)
                    )
                resources_by_provider = {
                    name: rs for name, rs in resources_by_provider.items() if name in requested
                }

            for provider_name, _resources in resources_by_provider.items():
                if provider_name not in self.providers:
                    self._log_warning(f"{provider_name} is not registered, not checked")
                    results[provider_name] = DriftInfo(
                        has_changes=False,
                        to_add=0,
                        to_change=0,
                        to_destroy=0,
                        summary="provider not registered, not checked",
                        raw_output="",
                        parsed=False,
                    )
                    continue

                provider = self.providers[provider_name]

                offline = provider_offline_reason(
                    provider, provider_name, env_config, env_name, strict=strict
                )
                if offline is not None:
                    self._log_warning(f"{provider_name} is offline, not checked ({offline})")
                    results[provider_name] = DriftInfo(
                        has_changes=False,
                        to_add=0,
                        to_change=0,
                        to_destroy=0,
                        summary=f"offline, not checked ({offline})",
                        raw_output="",
                        parsed=False,
                        skipped=True,
                    )
                    continue

                self._log_info(f"Checking {provider_name}...")

                try:
                    drift_info = self._detect_provider(
                        terraform_runner, provider, provider_name, env_name
                    )
                except Exception as e:  # one provider must not abort the others
                    self._log_warning(f"Could not check drift for {provider_name}: {e}")
                    results[provider_name] = DriftInfo(
                        has_changes=False,
                        to_add=0,
                        to_change=0,
                        to_destroy=0,
                        summary=f"Drift check failed: {e}",
                        raw_output="",
                        parsed=False,
                    )
                    continue
                if drift_info is None:
                    results[provider_name] = DriftInfo(
                        has_changes=False,
                        to_add=0,
                        to_change=0,
                        to_destroy=0,
                        summary="runner cannot detect drift, not checked",
                        raw_output="",
                        parsed=False,
                    )
                    continue

                if drift_info["has_changes"]:
                    drift_detected = True
                    self._log_warning(f"Drift detected: {drift_info['summary']}")
                    self.event_manager.emit_event(
                        EventType.DRIFT_DETECTED,
                        env_name,
                        {"provider": provider_name, "changes": drift_info},
                    )
                elif drift_info.get("parsed") is False:
                    self._log_warning(
                        f"Could not determine drift for {provider_name}: {drift_info['summary']}"
                    )
                else:
                    self._log_info(f"No drift detected for {provider_name}")

                results[provider_name] = drift_info

            # Emit drift check completed event
            self.event_manager.emit_event(
                EventType.DRIFT_CHECK_COMPLETED,
                env_name,
                {
                    "drift_detected": drift_detected,
                    "not_checked": [
                        name for name, info in results.items() if drift_check_failed(info)
                    ],
                    "results": results,
                },
            )

            if not drift_detected:
                self._log_info("All infrastructure matches declared configuration")

        except (ConfigurationError, TerraformError) as e:
            self._log_error(f"Error detecting drift: {e}", e)
            raise
        except InfraFoundryError as e:
            self._log_error(f"InfraFoundry error detecting drift: {e}", e)
            raise
        except Exception as e:
            self._log_error(f"Unexpected error detecting drift: {e}", e)
            raise

        return results

    def _detect_provider(
        self,
        terraform_runner: BaseRunner,
        provider: ProviderBase,
        provider_name: str,
        env_name: str,
    ) -> DriftInfo | None:
        """Detect drift for one provider.

        Returns:
            The drift info, or ``None`` when the runner cannot detect drift.

        Raises:
            Exception: Any failure of the plan or its parsing; ``detect`` records it
                as this provider's result and carries on with the others.
        """
        direct_runners = self._direct_drift_runners(provider)
        if len(direct_runners) == 1:
            return self._detect_direct(direct_runners[0], provider, provider_name, env_name)
        if direct_runners:
            return _merge_drift(
                [
                    self._detect_direct_or_failed(runner, provider, provider_name, env_name)
                    for runner in direct_runners
                ]
            )

        if not isinstance(terraform_runner, Plannable):
            self._log_warning(
                f"Runner {terraform_runner.tool_name} does not support plan operation"
            )
            return None
        if not isinstance(terraform_runner, DriftDetectable):
            self._log_warning(
                f"Runner {terraform_runner.tool_name} does not support drift detection"
            )
            return None

        # Point the provider at the environment's generated directory first, as
        # every other caller does; otherwise terraform_dir is env-less (#1488).
        provider.set_environment(env_name)
        # Compare current state with declared config
        plan_kwargs: dict[str, Any] = {}
        if self.state_manager is not None:
            # An empty Terraform state with recorded resources raises instead of drifting (#2028).
            plan_kwargs["managed_resources"] = build_managed_resources(
                self.state_manager.get_managed_resources(env_name, provider_name), provider_name
            )
            plan_kwargs["env_name"] = env_name
        plan_result = terraform_runner.plan(provider, **plan_kwargs)
        return _enforce_plan_success(
            plan_result, terraform_runner.parse_plan_for_drift(plan_result)
        )

    def _direct_drift_runners(self, provider: ProviderBase) -> list[BaseRunner]:
        """Return every direct-API runner that can detect drift for ``provider``.

        A direct runner is an IaC runner other than Terraform and OpenTofu that is
        ``Plannable`` and ``DriftDetectable`` and whose provider offers a
        ``generate_<tool_name>`` method, for example MikroTik and OPNsense (#2029). A
        provider can have several, such as Proxmox's corosync and backup runners (#2103).
        """
        runners: list[BaseRunner] = []
        for tool_name in self.runner_registry.list_runners():
            if tool_name in ("terraform", "opentofu"):
                continue
            runner = self.runner_registry.create_runner(tool_name)
            if (
                runner is not None
                and runner.is_iac_runner
                and isinstance(runner, Plannable)
                and isinstance(runner, DriftDetectable)
                and callable(getattr(type(provider), f"generate_{runner.tool_name}", None))
            ):
                runners.append(runner)
        return runners

    def _detect_direct_or_failed(
        self, runner: BaseRunner, provider: ProviderBase, provider_name: str, env_name: str
    ) -> DriftInfo:
        """Like :meth:`_detect_direct`, but one runner's failure is that runner's result.

        Used when several runners are merged, so one failure keeps the others' findings.
        """
        try:
            return self._detect_direct(runner, provider, provider_name, env_name)
        except Exception as e:  # one runner must not hide the others' drift
            self._log_warning(f"Could not check drift with {runner.tool_name}: {e}")
            return failed_drift_info(f"Drift check failed ({runner.tool_name}): {e}")

    def _detect_direct(
        self, runner: BaseRunner, provider: ProviderBase, provider_name: str, env_name: str
    ) -> DriftInfo:
        """Plan add-only through a direct runner and parse the result as drift.

        The environment's managed rows go to ``plan`` as ``infra plan`` does, so a
        resource an earlier apply adopted is labelled ``update``, not ``create``.
        """
        provider.set_environment(env_name)
        planner = cast(Plannable, runner)
        kwargs: dict[str, Any] = {}
        if self.state_manager is not None:
            kwargs["managed_resources"] = build_managed_resources(
                self.state_manager.get_managed_resources(env_name, provider_name), provider_name
            )
        plan_result = planner.plan(
            provider, add_only=True, read_only=True, env_name=env_name, **kwargs
        )
        return _enforce_plan_success(
            plan_result, cast(DriftDetectable, runner).parse_plan_for_drift(plan_result)
        )

    @override
    def cleanup(self) -> None:
        """Clean up resources (required by BaseManager).

        DriftDetector has no persistent resources to clean up.
        """
        self._log_debug("DriftDetector cleanup complete")
