"""Bind whole-value ``secret://`` URIs in a VM's ``cloud_init_extra`` to Terraform variables.

A string value in ``cloud_init_extra`` that is wholly a ``secret://<backend>/<key>`` URI,
optionally followed by whitespace (such as a newline), is resolved at apply time through the
``terraform_secrets`` bridge, never at generation (ADR-0034, ADR-0032). The URI is swapped for a
placeholder before the cloud-config is merged and dumped, and the placeholder is then swapped for
a Terraform expression, so generated files hold only the expression.

Only whole values match, so a URI inside other text is never rewritten. Dict keys are never
rewritten.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from infrafoundry.core.exceptions import SchemaValidationError
from infrafoundry.core.provider import ResourceConfig

# Item names may contain spaces (``secret://bitwarden/Automation Key/public_key``), so the URI
# runs to the last non-space character of a single line; only trailing whitespace is the suffix.
_WHOLE_URI_RE = re.compile(r"(secret://[^\n]*?[^\s])(\s*)")
_PLACEHOLDER = "__infrafoundry_secret_ref_{n}__"


def _expression(var: str, suffix: str) -> str:
    """Return the HCL expression for a variable, with an optional literal suffix."""
    if not suffix:
        return f"jsonencode(var.{var})"
    return f'jsonencode(join("", [var.{var}, {json.dumps(suffix)}]))'


def bind_extra_secret_uris(
    resource: ResourceConfig,
) -> tuple[dict[str, Any] | None, dict[str, str]]:
    """Replace whole-value ``secret://`` URIs in ``cloud_init_extra`` with placeholders.

    The referenced URIs are appended to ``resource.config["terraform_secrets"]`` (idempotent), so
    this changes the resource in place; pass a copy. ``cloud_init_extra`` itself is not changed.

    Args:
        resource: A VM resource.

    Returns:
        ``(substituted extra, {placeholder: HCL expression})``. The extra is None when the
        resource has no ``cloud_init_extra`` mapping.

    Raises:
        SchemaValidationError: A URI cannot be turned into a Terraform variable name.
    """
    # Imported here: provider_mixins imports the config package (see ``apply_host_key``).
    from infrafoundry.core.provider_mixins import secret_uri_tf_var

    extra = (resource.config or {}).get("cloud_init_extra")
    if not isinstance(extra, dict):
        return None, {}
    substituted: dict[str, Any] = copy.deepcopy(extra)
    exprs: dict[str, str] = {}
    refs: list[str] = []
    existing = resource.config.get("terraform_secrets")
    if isinstance(existing, list):
        refs = list(existing)

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            return {key: walk(value) for key, value in node.items()}
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, str):
            return node
        match = _WHOLE_URI_RE.fullmatch(node)
        if match is None:
            return node
        uri, suffix = match.group(1), match.group(2)
        try:
            var = secret_uri_tf_var(uri)
        except ValueError as exc:
            raise SchemaValidationError(f"VM '{resource.name}' cloud_init_extra: {exc}") from None
        placeholder = _PLACEHOLDER.format(n=len(exprs))
        exprs[placeholder] = _expression(var, suffix)
        if uri not in refs:
            refs.append(uri)
        return placeholder

    substituted = walk(substituted)
    if exprs:
        resource.config["terraform_secrets"] = refs
    return substituted, exprs


def restore_secret_exprs(user_data: str, exprs: dict[str, str]) -> str:
    """Swap each placeholder in dumped cloud-config for its Terraform interpolation.

    Args:
        user_data: The YAML text, with literal ``${`` already escaped.
        exprs: The placeholder to expression map from ``bind_extra_secret_uris``.

    Returns:
        The text with each placeholder (also when YAML quoted it) replaced by ``${<expr>}``.

    Raises:
        ValueError: A placeholder does not occur exactly once.
    """
    for placeholder, expr in exprs.items():
        count = user_data.count(placeholder)
        if count != 1:
            raise ValueError(f"cloud-init secret placeholder occurs {count} times, expected 1")
        for quoted in (f"'{placeholder}'", f'"{placeholder}"'):
            user_data = user_data.replace(quoted, placeholder)
        user_data = user_data.replace(placeholder, f"${{{expr}}}")
    return user_data
