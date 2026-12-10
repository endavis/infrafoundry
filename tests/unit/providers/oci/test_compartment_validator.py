"""Unit tests for OCI compartment validator."""

from __future__ import annotations

import pytest

from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.oci.validators.compartment_validator import CompartmentValidator
from infrafoundry.providers.oci.validators.context import OCIApiContext


@pytest.fixture
def report() -> ValidationReport:
    """Create a validation report."""
    return ValidationReport()


@pytest.fixture
def validator(report: ValidationReport) -> CompartmentValidator:
    """Create a CompartmentValidator instance."""
    return CompartmentValidator(report)


class TestCompartmentValidator:
    """Tests for CompartmentValidator.validate method."""

    def test_compartment_found(
        self, validator: CompartmentValidator, report: ValidationReport
    ) -> None:
        """Compartment found in list produces SUCCESS with name."""
        compartments = [
            {"id": "ocid1.compartment.oc1..aaa", "name": "my-compartment"},
            {"id": "ocid1.compartment.oc1..bbb", "name": "other-compartment"},
        ]

        validator.validate(
            OCIApiContext(compartment_ocid="ocid1.compartment.oc1..aaa", compartments=compartments)
        )

        assert len(report.results) == 1
        result = report.results[0]
        assert result.passed is True
        assert "my-compartment" in result.message
        assert "ocid1.compartment.oc1..aaa" in result.message

    def test_root_compartment_passes(
        self, validator: CompartmentValidator, report: ValidationReport
    ) -> None:
        """The tenancy OCID is the root compartment and passes though never listed."""
        tenancy = "ocid1.tenancy.oc1..example"
        compartments = [{"id": "ocid1.compartment.oc1..aaa", "name": "child"}]

        validator.validate(
            OCIApiContext(compartment_ocid=tenancy, tenancy_ocid=tenancy, compartments=compartments)
        )

        assert len(report.results) == 1
        assert report.results[0].passed is True
        assert "root compartment" in report.results[0].message

    def test_child_compartment_passes_with_tenancy_set(
        self, validator: CompartmentValidator, report: ValidationReport
    ) -> None:
        """A child compartment still passes when the tenancy OCID is set."""
        compartments = [{"id": "ocid1.compartment.oc1..aaa", "name": "child"}]

        validator.validate(
            OCIApiContext(
                compartment_ocid="ocid1.compartment.oc1..aaa",
                tenancy_ocid="ocid1.tenancy.oc1..example",
                compartments=compartments,
            )
        )

        assert report.results[0].passed is True
        assert "child" in report.results[0].message

    def test_unknown_compartment_fails_with_tenancy_set(
        self, validator: CompartmentValidator, report: ValidationReport
    ) -> None:
        """An unknown OCID that is not the tenancy still fails."""
        validator.validate(
            OCIApiContext(
                compartment_ocid="ocid1.compartment.oc1..missing",
                tenancy_ocid="ocid1.tenancy.oc1..example",
                compartments=[{"id": "ocid1.compartment.oc1..aaa", "name": "child"}],
            )
        )

        assert report.results[0].passed is False
        assert report.results[0].level == ValidationLevel.ERROR

    def test_compartment_not_found(
        self, validator: CompartmentValidator, report: ValidationReport
    ) -> None:
        """Compartment not found produces ERROR with available names."""
        compartments = [
            {"id": "ocid1.compartment.oc1..aaa", "name": "my-compartment"},
            {"id": "ocid1.compartment.oc1..bbb", "name": "other-compartment"},
        ]

        validator.validate(
            OCIApiContext(
                compartment_ocid="ocid1.compartment.oc1..missing", compartments=compartments
            )
        )

        assert len(report.results) == 1
        result = report.results[0]
        assert result.passed is False
        assert result.level == ValidationLevel.ERROR
        assert "not found" in result.message
        assert "my-compartment" in result.message
        assert "other-compartment" in result.message

    def test_none_compartments_skips(
        self, validator: CompartmentValidator, report: ValidationReport
    ) -> None:
        """None compartments (API failure) produces no checks."""
        validator.validate(
            OCIApiContext(compartment_ocid="ocid1.compartment.oc1..aaa", compartments=None)
        )

        assert len(report.results) == 0

    def test_empty_compartment_list(
        self, validator: CompartmentValidator, report: ValidationReport
    ) -> None:
        """Empty compartment list produces ERROR."""
        validator.validate(
            OCIApiContext(compartment_ocid="ocid1.compartment.oc1..aaa", compartments=[])
        )

        assert len(report.results) == 1
        result = report.results[0]
        assert result.passed is False
        assert result.level == ValidationLevel.ERROR
        assert "(none)" in result.message
