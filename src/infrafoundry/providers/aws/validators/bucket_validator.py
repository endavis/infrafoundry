"""S3 bucket validation for the AWS provider."""

from __future__ import annotations

import re
from typing import Any, override

from infrafoundry.core.protocols import SpecializedValidator
from infrafoundry.core.validation import ValidationLevel, ValidationReport

from ._common import fail
from .context import AWSConfigContext

BUCKET_NAME_RE = re.compile(r"^[a-z][a-z0-9-]*[a-z0-9]$")
RESERVED_PREFIXES = ("xn--", "sthree-", "amzn-s3-demo-")
RESERVED_SUFFIXES = ("-s3alias", "--ol-s3", "--x-s3", "--table-s3")
PUBLIC_ACCESS_KEYS = (
    "block_public_acls",
    "block_public_policy",
    "ignore_public_acls",
    "restrict_public_buckets",
)
# (action, target) pairs a lifecycle rule can express; the first target of an action is its default.
LIFECYCLE_TARGETS: dict[str, tuple[str, ...]] = {
    "DELETE": ("objects", "previous-object-versions"),
    "ABORT": ("multipart-uploads",),
}
LIFECYCLE_UNITS = ("DAYS",)
RULE_ID_MAX = 255


class BucketValidator(SpecializedValidator[AWSConfigContext]):
    """Checks ``bucket`` resources."""

    def __init__(self, report: ValidationReport) -> None:
        """Initialize the validator.

        Args:
            report: ValidationReport to add results to
        """
        self.report = report

    @override
    def validate(self, context: AWSConfigContext) -> None:
        """Check every ``bucket`` resource.

        Args:
            context: Resources being validated.
        """
        for resource in context.resources:
            if resource.type != "bucket":
                continue
            self._bucket(resource.name, resource.config)

    def _fail(self, name: str, suffix: str, message: str) -> None:
        fail(self.report, f"aws_bucket_{name}_{suffix}", f"bucket '{name}': {message}")

    def _warn(self, name: str, suffix: str, message: str) -> None:
        fail(
            self.report,
            f"aws_bucket_{name}_{suffix}",
            f"bucket '{name}': {message}",
            ValidationLevel.WARNING,
        )

    def _bucket(self, name: str, config: dict[str, Any]) -> None:
        self._name(name)
        for key in ("versioning", "force_destroy", "prevent_destroy"):
            if key in config and not isinstance(config[key], bool):
                self._fail(name, key, f"{key} must be true or false, got {config[key]!r}")
        for key in ("kms_key_id", "region"):
            if key in config and (not isinstance(config[key], str) or not config[key].strip()):
                self._fail(name, key, f"{key} must be a non-empty string, got {config[key]!r}")
        if "tags" in config and config["tags"] is not None and not isinstance(config["tags"], dict):
            self._fail(name, "tags", "tags must be a mapping")
        self._public_access_block(name, config.get("public_access_block", True))
        self._lifecycle(name, config)

    def _name(self, name: str) -> None:
        if not 3 <= len(name) <= 63:
            self._fail(name, "name", f"name must be 3 to 63 characters, got {len(name)}")
        if not BUCKET_NAME_RE.match(name):
            self._fail(
                name,
                "name",
                "name may only hold lowercase letters, digits and '-' (no dots: the Terraform "
                "label only maps '-' to '_'), must start with a lowercase letter (an HCL "
                "label cannot start with a digit) and end with a letter or digit",
            )
        if name.startswith(RESERVED_PREFIXES):
            self._fail(name, "name", f"name must not start with {', '.join(RESERVED_PREFIXES)}")
        if name.endswith(RESERVED_SUFFIXES):
            self._fail(name, "name", f"name must not end with {', '.join(RESERVED_SUFFIXES)}")

    def _public_access_block(self, name: str, value: Any) -> None:
        if isinstance(value, bool):
            if not value:
                self._warn(name, "public_access_block", "public access block is fully disabled")
            return
        if not isinstance(value, dict):
            self._fail(
                name,
                "public_access_block",
                "public_access_block must be true, false or a mapping of "
                f"{', '.join(PUBLIC_ACCESS_KEYS)}",
            )
            return
        unknown = sorted(set(value) - set(PUBLIC_ACCESS_KEYS))
        if unknown:
            self._fail(
                name,
                "public_access_block",
                f"public_access_block has unknown keys {unknown}; allowed: "
                f"{', '.join(PUBLIC_ACCESS_KEYS)}",
            )
        flags = [value.get(key, True) for key in PUBLIC_ACCESS_KEYS]
        if any(not isinstance(flag, bool) for flag in flags):
            self._fail(name, "public_access_block", "public_access_block flags must be booleans")
        elif not any(flags):
            self._warn(name, "public_access_block", "public access block is fully disabled")

    def _lifecycle(self, name: str, config: dict[str, Any]) -> None:
        rules = config.get("lifecycle")
        if rules is None:
            return
        if not isinstance(rules, list):
            self._fail(name, "lifecycle", "lifecycle must be a list of rules")
            return
        seen: set[str] = set()
        for index, rule in enumerate(rules):
            check = f"lifecycle_{index}"
            if not isinstance(rule, dict):
                self._fail(name, check, f"lifecycle rule {index} must be a mapping")
                continue
            self._rule(name, check, rule, seen, config.get("versioning", True))

    def _rule(
        self, name: str, check: str, rule: dict[str, Any], seen: set[str], versioning: Any
    ) -> None:
        rule_name = rule.get("name")
        if not isinstance(rule_name, str) or not rule_name:
            self._fail(name, f"{check}_name", "a lifecycle rule requires a name")
        elif len(rule_name) > RULE_ID_MAX:
            self._fail(name, f"{check}_name", f"lifecycle rule name exceeds {RULE_ID_MAX} chars")
        elif rule_name in seen:
            self._fail(name, f"{check}_name", f"duplicate lifecycle rule '{rule_name}'")
        else:
            seen.add(rule_name)
        action = rule.get("action", "DELETE")
        if action in ("ARCHIVE", "INFREQUENT_ACCESS"):
            self._fail(
                name,
                f"{check}_action",
                f"lifecycle action '{action}': storage-class transitions are not supported",
            )
            return
        if action not in LIFECYCLE_TARGETS:
            self._fail(
                name,
                f"{check}_action",
                f"lifecycle action {action!r}; allowed: {', '.join(LIFECYCLE_TARGETS)}",
            )
            return
        targets = LIFECYCLE_TARGETS[action]
        target = rule.get("target", targets[0])
        if target not in targets:
            self._fail(
                name,
                f"{check}_target",
                f"lifecycle action {action} supports target {', '.join(targets)}; got {target!r}",
            )
        elif target == "previous-object-versions" and versioning is False:
            self._warn(
                name,
                f"{check}_target",
                "rule on previous-object-versions has no effect while versioning is false",
            )
        amount = rule.get("time_amount")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            self._fail(
                name, f"{check}_time_amount", "lifecycle time_amount must be a positive integer"
            )
        unit = rule.get("time_unit", "DAYS")
        if unit not in LIFECYCLE_UNITS:
            self._fail(
                name,
                f"{check}_time_unit",
                f"lifecycle time_unit {unit!r}; allowed: {', '.join(LIFECYCLE_UNITS)}",
            )
        if "prefix" in rule and not isinstance(rule["prefix"], str):
            self._fail(name, f"{check}_prefix", "lifecycle prefix must be a string")
        if "enabled" in rule and not isinstance(rule["enabled"], bool):
            self._fail(name, f"{check}_enabled", "lifecycle enabled must be true or false")
