"""Policy engine for evaluating policies against resources."""

import traceback
from pathlib import Path
from typing import Any, override

import yaml

from infrafoundry.core.base_manager import BaseManager
from infrafoundry.core.exceptions import PolicyError

from .evaluators import (
    AllowedProvidersEvaluator,
    NamingConventionEvaluator,
    PolicyEvaluator,
    RequiredTagsEvaluator,
    ResourceLimitEvaluator,
)
from .models import Policy, PolicyLevel, PolicyType, PolicyViolation


class PolicyEngine(BaseManager):
    """Evaluates policies against infrastructure configurations.

    This engine loads policies from YAML files and evaluates resources
    using pluggable evaluators for each policy type.
    """

    def __init__(self, policy_dir: Path | None = None) -> None:
        """Initialize policy engine.

        Args:
            policy_dir: Directory containing policy files (defaults to ./policies)
        """
        super().__init__()
        self.policy_dir = policy_dir or Path("policies")
        self.policies: list[Policy] = []
        #: Policy files that could not be loaded, as ``(file name, reason)`` (#2041).
        self.load_errors: list[tuple[str, str]] = []

        # Initialize evaluator registry
        self._evaluators: dict[PolicyType, PolicyEvaluator] = {
            PolicyType.RESOURCE_LIMIT: ResourceLimitEvaluator(),
            PolicyType.NAMING_CONVENTION: NamingConventionEvaluator(),
            PolicyType.REQUIRED_TAGS: RequiredTagsEvaluator(),
            PolicyType.ALLOWED_PROVIDERS: AllowedProvidersEvaluator(),
        }

        if self.policy_dir.exists():
            self._load_policies()

    def _load_policies(self) -> None:
        """Load policies from YAML files in policy directory."""
        for policy_file in self.policy_dir.glob("*.yaml"):
            try:
                with open(policy_file, encoding="utf-8") as f:
                    data = yaml.safe_load(f)
                    if data is None:
                        # Empty, or every line commented out: nothing to load.
                        self._log_warning(f"Policy file {policy_file} is empty")
                        continue
                    if not isinstance(data, dict) or not isinstance(data.get("policies"), list):
                        raise ValueError("the file has no 'policies' list")

                    for policy_data in data["policies"]:
                        environments = policy_data.get("environments")
                        if isinstance(environments, str):
                            environments = [environments]
                        policy = Policy(
                            name=policy_data["name"],
                            description=policy_data.get("description", ""),
                            type=PolicyType(policy_data["type"]),
                            level=PolicyLevel(policy_data.get("level", "error")),
                            enabled=policy_data.get("enabled", True),
                            rules=policy_data.get("rules", {}),
                            environments=environments,
                        )
                        self.policies.append(policy)
            except yaml.YAMLError as e:
                self.load_errors.append((policy_file.name, f"invalid YAML: {e}"))
                self._log_warning(f"Invalid YAML in policy file {policy_file}: {e}")
            except (KeyError, ValueError) as e:
                self.load_errors.append((policy_file.name, f"invalid policy structure: {e!r}"))
                self._log_warning(f"Invalid policy structure in {policy_file}: {e}")
            except PolicyError as e:
                self.load_errors.append((policy_file.name, f"policy error: {e}"))
                self._log_warning(f"Policy error in {policy_file}: {e}")
            except Exception as e:
                self.load_errors.append((policy_file.name, f"unexpected error: {e}"))
                self._log_warning(f"Unexpected error loading policy file {policy_file}: {e}")
                self._log_debug(traceback.format_exc())

        for policy_file in self.policy_dir.glob("*.yml"):
            self.load_errors.append((policy_file.name, "only *.yaml files are loaded; rename it"))
            self._log_warning(f"Policy file {policy_file} is not loaded: rename it to *.yaml")

    def register_evaluator(self, policy_type: PolicyType, evaluator: PolicyEvaluator) -> None:
        """Register a custom evaluator for a policy type.

        Args:
            policy_type: Type of policy this evaluator handles
            evaluator: Evaluator instance
        """
        self._evaluators[policy_type] = evaluator

    def evaluate_resources(self, resources: list[Any], environment: str) -> list[PolicyViolation]:
        """Evaluate resources against all applicable policies.

        Args:
            resources: List of resources to evaluate
            environment: Environment name

        Returns:
            List of policy violations
        """
        violations = []

        for policy in self.get_policies_for_environment(environment):
            # Get evaluator for this policy type
            evaluator = self._evaluators.get(policy.type)
            if evaluator:
                violations.extend(evaluator.evaluate(policy, resources))
            else:
                self._log_warning(f"No evaluator registered for policy type {policy.type}")

        return violations

    def unevaluable_policies(self, environment: str) -> list[Policy]:
        """Return the enabled policies of an environment that have no evaluator.

        :meth:`evaluate_resources` only logs a warning for these, so they never report a
        violation (#2041).

        Args:
            environment: Environment name

        Returns:
            Applicable policies whose type has no registered evaluator
        """
        return [
            p
            for p in self.get_policies_for_environment(environment)
            if p.type not in self._evaluators
        ]

    def get_policy(self, name: str) -> Policy | None:
        """Get a specific policy by name.

        Args:
            name: Policy name

        Returns:
            Policy if found, None otherwise
        """
        for policy in self.policies:
            if policy.name == name:
                return policy
        return None

    def get_policies_for_environment(self, environment: str) -> list[Policy]:
        """Get all policies that apply to an environment.

        A policy without ``environments``, or with an empty list, applies to all of them.

        Args:
            environment: Environment name

        Returns:
            List of applicable policies
        """
        return [
            p
            for p in self.policies
            if p.enabled and (not p.environments or environment in p.environments)
        ]

    @override
    def cleanup(self) -> None:
        """Clean up resources (required by BaseManager).

        PolicyEngine has no persistent resources to clean up.
        """
        self._log_debug("PolicyEngine cleanup complete")
