"""Offline check for short package secret values used in plain fields (#2090).

Since #2088 a state database row holds a marker in place of a value from a package's
``secrets.yaml``. A value shorter than ``MIN_VALUE_LENGTH`` is matched only in a secret-named
field, so a plain field that holds one is stored as it is. :func:`report_short_package_secret_uses`
warns about that. It uses :func:`infrafoundry.core.stored_config.short_value_uses`, so the check
and the stored row follow the same rule. Messages carry the package, variable, resource and
field, never the value or its length.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from infrafoundry.core.stored_config import MIN_VALUE_LENGTH, short_value_uses
from infrafoundry.core.validation import ValidationLevel

if TYPE_CHECKING:
    from infrafoundry.core.provider import ResourceConfig
    from infrafoundry.core.validation import ValidationReport


def report_short_package_secret_uses(
    resources: list[ResourceConfig], report: ValidationReport
) -> None:
    """Warn about each short package secret value that a plain field of a resource holds.

    One WARNING per ``(package, variable, resource, field)``. It never blocks a plan or apply.

    Args:
        resources: Resources to check; those without package secrets are skipped.
        report: Report that receives the warnings.
    """
    seen: set[tuple[str, str, str, str]] = set()
    for resource in resources:
        if not resource.package_secrets:
            continue
        package = resource.package_name or resource.package_path or "(unnamed package)"
        for use in short_value_uses(resource):
            key = (package, use.variable, resource.name, use.field)
            if key in seen:
                continue
            seen.add(key)
            report.add_check(
                check_name=(
                    f"package_{package}_short_secret_{use.variable}_{resource.name}_{use.field}"
                ),
                passed=False,
                message=(
                    f"Package '{package}' variable '{use.variable}' is used in field "
                    f"'{use.field}' of resource '{resource.name}'. It is shorter than "
                    f"{MIN_VALUE_LENGTH} characters, so the state database stores it as it is "
                    "there. Use a longer value, or a package.<key> reference where the field "
                    "supports one"
                ),
                level=ValidationLevel.WARNING,
            )
