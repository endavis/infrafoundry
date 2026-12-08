"""Offline checks for ``secret://`` URIs used as package variables (#1852).

A package variable that is a whole ``secret://<backend>/<key>`` URI resolves when a script
handler runs. Resource templates render it unchanged, so a URI embedded in a larger string of a
resource config cannot work. :func:`report_package_variable_secret_problems` checks the shape and
the configured backend (never contacting a vault) and warns about the embedded case. Messages
carry the package, variable and URI, never a value.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrafoundry.core.validation import ValidationLevel
from infrafoundry.secrets.resolver import is_secret_uri

if TYPE_CHECKING:
    from infrafoundry.core.config.models import EnvironmentConfig
    from infrafoundry.core.provider import ResourceConfig
    from infrafoundry.core.validation import ValidationReport


def _embeds(value: Any, uri: str) -> bool:
    """Whether a config value holds ``uri`` inside a string that is not wholly the URI."""
    if isinstance(value, str):
        return uri in value and value.strip() != uri
    if isinstance(value, dict):
        return any(_embeds(v, uri) for v in value.values())
    if isinstance(value, list | tuple):
        return any(_embeds(v, uri) for v in value)
    return False


def report_package_variable_secret_problems(
    env_config: EnvironmentConfig,
    resources: list[ResourceConfig],
    report: ValidationReport,
) -> None:
    """Check the whole-URI package variables of ``resources`` without contacting a vault.

    Each ``(package, variable)`` pair is reported once. An unusable URI is an ERROR; a URI
    embedded in a resource config string of that package is a WARNING.

    Args:
        env_config: The environment under validation.
        resources: Resources whose ``package_variables`` are checked.
        report: Report that receives the findings.
    """
    from infrafoundry.secrets.environment import SecretRefLookup

    seen: set[tuple[str, str]] = set()
    lookup = SecretRefLookup(env_config)
    for resource in resources:
        package = resource.package_name or resource.package_path or "(unnamed package)"
        for name, value in (resource.package_variables or {}).items():
            if not isinstance(value, str) or not is_secret_uri(value):
                continue
            key = (package, name)
            if key in seen:
                continue
            seen.add(key)
            check = f"package_{package}_variable_{name}"
            problem = lookup.problem(value)
            if problem is not None:
                report.add_check(
                    check_name=check,
                    passed=False,
                    message=f"Package '{package}' variable '{name}': '{value}': {problem}",
                    level=ValidationLevel.ERROR,
                )
            siblings = [
                r
                for r in resources
                if (r.package_name or r.package_path or "(unnamed package)") == package
            ]
            if any(_embeds(r.config, value) for r in siblings):
                report.add_check(
                    check_name=f"{check}_embedded",
                    passed=False,
                    message=(
                        f"Package '{package}' variable '{name}' ('{value}') is used inside a "
                        "larger string of a resource config; templates render the URI "
                        "unchanged, so use it only as a whole value"
                    ),
                    level=ValidationLevel.WARNING,
                )
