"""Compartment validation for OCI provider."""

from __future__ import annotations

from typing import override

from infrafoundry.core.protocols import SpecializedValidator
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.oci.validators.context import OCIApiContext


class CompartmentValidator(SpecializedValidator[OCIApiContext]):
    """Validates that the configured compartment OCID exists in OCI.

    This is a report-only validator that works with pre-fetched compartment
    data. The main OCI validator handles API authentication and data fetching.
    """

    def __init__(self, report: ValidationReport) -> None:
        """Initialize compartment validator.

        Args:
            report: ValidationReport to add results to
        """
        self.report = report

    @override
    def validate(self, context: OCIApiContext) -> None:
        """Validate that compartment_ocid exists, when one is set.

        Args:
            context: The compartment OCID and the pre-fetched compartments
                (None if the API call failed).
        """
        self._check_compartment_exists(context)

    def check_home_region(self, context: OCIApiContext) -> None:
        """Require the configured region to be the home region when compartments are managed.

        OCI creates compartments only in the tenancy's home region.

        Args:
            context: The region, its subscriptions and the resources in scope.
        """
        if not any(r.type == "compartment" for r in context.resources):
            return
        subscriptions = context.region_subscriptions
        if not subscriptions:
            return
        home = next((s for s in subscriptions if s.get("isHomeRegion")), None)
        if home is None:
            return
        home_name = str(home.get("regionName", ""))
        if context.region == home_name:
            self.report.add_check(
                check_name="oci_compartment_home_region",
                passed=True,
                message=f"Region '{context.region}' is the tenancy home region",
            )
            return
        self.report.add_check(
            check_name="oci_compartment_home_region",
            passed=False,
            message=(
                f"Compartments can only be created in the tenancy home region "
                f"'{home_name}', but region is '{context.region}'"
            ),
            level=ValidationLevel.ERROR,
        )

    def _check_compartment_exists(self, context: OCIApiContext) -> None:
        """Check that the configured fallback compartment exists, when one is set."""
        compartment_ocid = context.compartment_ocid
        compartments = context.compartments
        if not compartment_ocid or compartments is None:
            return

        if context.tenancy_ocid and compartment_ocid == context.tenancy_ocid:
            # The compartment list holds only child compartments, never the root.
            self.report.add_check(
                check_name="oci_compartment_exists",
                passed=True,
                message=f"Compartment '{compartment_ocid}' is the root compartment (tenancy)",
            )
            return

        compartment_map = {c.get("id", ""): c.get("name", "") for c in compartments}

        if compartment_ocid in compartment_map:
            name = compartment_map[compartment_ocid]
            self.report.add_check(
                check_name="oci_compartment_exists",
                passed=True,
                message=f"Compartment '{name}' ({compartment_ocid}) exists",
            )
        else:
            available = sorted(
                f"  {c.get('name', 'unnamed')} ({c.get('id', '')})" for c in compartments
            )
            available_str = "\n".join(available) if available else "  (none)"
            self.report.add_check(
                check_name="oci_compartment_exists",
                passed=False,
                message=(
                    f"Compartment '{compartment_ocid}' not found. "
                    f"Available compartments:\n{available_str}"
                ),
                level=ValidationLevel.ERROR,
            )
