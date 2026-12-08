"""IAM user, inline policy and access key validation for the AWS provider."""

from __future__ import annotations

import re
import unicodedata
from typing import Any, override

from infrafoundry.core.protocols import SpecializedValidator
from infrafoundry.core.validation import ValidationLevel, ValidationReport

from ._common import fail
from .context import AWSConfigContext

IAM_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
OUTPUT_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
USER_NAME_MAX = 64
POLICY_NAME_MAX = 128
STATEMENT_KEYS = frozenset({"sid", "effect", "actions", "resources"})
EFFECTS = ("Allow", "Deny")
TAG_KEY_MAX = 128
TAG_VALUE_MAX = 256
TAG_EXTRA_CHARS = frozenset("_.:/=+-@")
TAG_ALLOWED = "letters, numbers, spaces and _ . : / = + - @"


def _tag_text_ok(text: str) -> bool:
    """Return True if every character is one IAM tags accept (L*, Z*, N* or _.:/=+-@)."""
    return all(
        ch in TAG_EXTRA_CHARS or unicodedata.category(ch)[0] in ("L", "Z", "N") for ch in text
    )


def _string_list(value: Any) -> bool:
    """Return True for a non-empty list of non-empty strings."""
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(v, str) and v.strip() for v in value)
    )


class IamValidator(SpecializedValidator[AWSConfigContext]):
    """Checks ``iam_user``, ``iam_policy`` and ``iam_access_key`` resources."""

    def __init__(self, report: ValidationReport) -> None:
        """Initialize the validator.

        Args:
            report: ValidationReport to add results to
        """
        self.report = report

    @override
    def validate(self, context: AWSConfigContext) -> None:
        """Check every IAM resource.

        Args:
            context: Resources and the declared IAM users.
        """
        for resource in context.resources:
            if resource.type == "iam_user":
                self._check_user(resource.name, resource.config)
            elif resource.type == "iam_policy":
                self._check_policy(resource.name, resource.config, context)
            elif resource.type == "iam_access_key":
                self._check_key(resource.name, resource.config, context)

    def _check_name(self, rtype: str, name: str, limit: int) -> None:
        """Check an IAM name's characters and length."""
        if not IAM_NAME_RE.match(name) or len(name) > limit:
            fail(
                self.report,
                f"aws_{rtype}_{name}_name",
                f"{rtype} '{name}': name must match {IAM_NAME_RE.pattern} "
                f"and be at most {limit} characters",
            )

    def _check_user(self, name: str, config: dict[str, Any]) -> None:
        self._check_name("iam_user", name, USER_NAME_MAX)
        prefix = f"aws_iam_user_{name}"
        description = config.get("description")
        if description is not None and not isinstance(description, str):
            fail(
                self.report, f"{prefix}_description", f"iam_user '{name}': description must be text"
            )
        elif isinstance(description, str):
            self._check_tag_text(name, f"{prefix}_description", "description", description, "value")
        tags = config.get("tags")
        if tags is not None and (
            not isinstance(tags, dict)
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in tags.items())
        ):
            fail(
                self.report,
                f"{prefix}_tags",
                f"iam_user '{name}': tags must be a mapping of text to text",
            )
        elif isinstance(tags, dict):
            for key, value in tags.items():
                self._check_tag_text(
                    name, f"{prefix}_tag_{key}_key", f"tag key {key!r}", key, "key"
                )
                self._check_tag_text(
                    name, f"{prefix}_tag_{key}_value", f"tag {key!r} value", value, "value"
                )

    def _check_tag_text(self, name: str, check: str, label: str, text: str, kind: str) -> None:
        """Check one IAM tag key or value against IAM's characters and length."""
        limit = TAG_KEY_MAX if kind == "key" else TAG_VALUE_MAX
        if not _tag_text_ok(text):
            fail(
                self.report,
                f"{check}_chars",
                f"iam_user '{name}': {label} has characters IAM tags refuse; "
                f"allowed: {TAG_ALLOWED}",
            )
        if len(text) > limit:
            fail(
                self.report,
                f"{check}_length",
                f"iam_user '{name}': {label} is {len(text)} characters; "
                f"IAM tag {kind}s allow at most {limit}",
            )

    def _check_user_ref(self, rtype: str, name: str, config: dict[str, Any], users: Any) -> None:
        user = config.get("user")
        if not isinstance(user, str) or not user:
            fail(
                self.report,
                f"aws_{rtype}_{name}_user",
                f"{rtype} '{name}': user is required and must name an iam_user",
            )
        elif user not in users:
            fail(
                self.report,
                f"aws_{rtype}_{name}_user",
                f"{rtype} '{name}': user '{user}' is not a declared iam_user",
            )

    def _check_policy(self, name: str, config: dict[str, Any], context: AWSConfigContext) -> None:
        self._check_name("iam_policy", name, POLICY_NAME_MAX)
        self._check_user_ref("iam_policy", name, config, context.iam_user_names)
        statements = config.get("statements")
        prefix = f"aws_iam_policy_{name}_statements"
        if not isinstance(statements, list) or not statements:
            fail(
                self.report,
                prefix,
                f"iam_policy '{name}': statements is required and must be a non-empty list",
            )
            return
        for i, statement in enumerate(statements):
            check = f"{prefix}_{i}"
            if not isinstance(statement, dict):
                fail(self.report, check, f"iam_policy '{name}': statement {i} must be a mapping")
                continue
            unknown = sorted(set(statement) - STATEMENT_KEYS)
            if unknown:
                fail(
                    self.report,
                    f"{check}_keys",
                    f"iam_policy '{name}': statement {i} has unknown keys {unknown}",
                )
            sid = statement.get("sid")
            if sid is not None and (not isinstance(sid, str) or not sid):
                fail(
                    self.report,
                    f"{check}_sid",
                    f"iam_policy '{name}': statement {i} sid must be non-empty text",
                )
            effect = statement.get("effect", "Allow")
            if effect not in EFFECTS:
                fail(
                    self.report,
                    f"{check}_effect",
                    f"iam_policy '{name}': statement {i} effect must be one of "
                    f"{list(EFFECTS)}, got {effect!r}",
                )
            for field in ("actions", "resources"):
                if not _string_list(statement.get(field)):
                    fail(
                        self.report,
                        f"{check}_{field}",
                        f"iam_policy '{name}': statement {i} {field} is required and must "
                        "be a non-empty list of non-empty strings",
                    )

    def _check_key(self, name: str, config: dict[str, Any], context: AWSConfigContext) -> None:
        self._check_user_ref("iam_access_key", name, config, context.iam_user_names)
        if not OUTPUT_NAME_RE.match(name.replace("-", "_")):
            fail(
                self.report,
                f"aws_iam_access_key_{name}_output_name",
                f"iam_access_key '{name}': outputs iam_access_key_{name.replace('-', '_')}_id "
                "and _secret are not referenceable as outputs.aws.* "
                f"(use lowercase letters, digits and underscores, starting with a letter)",
                level=ValidationLevel.WARNING,
            )
