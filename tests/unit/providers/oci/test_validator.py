"""Unit tests for OCI validator."""

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.exceptions import APIError, ConfigurationError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.oci.validator import OCIValidator
from infrafoundry.providers.oci.validators import (
    CompartmentValidator,
    ImageValidator,
    NetworkValidator,
)
from tests.helpers.env import make_env_config
from tests.helpers.mocks import oci_client_mock


@pytest.fixture
def env_config() -> Any:
    """Create a mock environment config."""
    return make_env_config(
        provider_settings={
            "oci": {
                "tenancy_ocid": "ocid1.tenancy.oc1..example",
                "user_ocid": "ocid1.user.oc1..example",
                "fingerprint": "aa:bb:cc:dd:ee:ff:00:11",
                "private_key_path": "/tmp/test_key.pem",
                "region": "us-phoenix-1",
                "compartment_ocid": "ocid1.compartment.oc1..example",
            }
        },
    )


@pytest.fixture
def report() -> MagicMock:
    """Create a mock validation report."""
    return MagicMock(spec=ValidationReport)


@pytest.fixture
def validator(env_config: Any, report: MagicMock) -> OCIValidator:
    """Create an OCIValidator instance."""
    return OCIValidator(env_config, report)


class TestComposition:
    """Tests for validator composition."""

    def test_specialized_validators_initialized(self, validator: OCIValidator) -> None:
        """Specialized validators are created during init."""
        assert isinstance(validator.compartment_validator, CompartmentValidator)
        assert isinstance(validator.network_validator, NetworkValidator)
        assert isinstance(validator.image_validator, ImageValidator)


class TestValidateReferences:
    """Tests for validate_references method."""

    def test_valid_subnet_vcn_reference(self, validator: OCIValidator, report: MagicMock) -> None:
        """Test valid subnet -> VCN reference."""
        resources = [
            ResourceConfig(
                name="my-vcn",
                type="vcn",
                provider="oci",
                config={"cidr_block": "192.0.2.0/24"},
            ),
            ResourceConfig(
                name="my-subnet",
                type="subnet",
                provider="oci",
                config={"vcn": "my-vcn", "cidr_block": "192.0.2.0/25"},
            ),
        ]

        # Mock _validate_api_references to isolate local checks
        validator._validate_api_references = MagicMock()  # type: ignore[method-assign]
        validator.validate_references(resources)

        # Should have passed checks
        calls = report.add_check.call_args_list
        subnet_check = [c for c in calls if "subnet_my-subnet_vcn" in str(c)]
        assert len(subnet_check) == 1
        assert subnet_check[0][1]["passed"] is True

    def test_invalid_subnet_vcn_reference(self, validator: OCIValidator, report: MagicMock) -> None:
        """Test invalid subnet -> VCN reference."""
        resources = [
            ResourceConfig(
                name="my-subnet",
                type="subnet",
                provider="oci",
                config={"vcn": "nonexistent-vcn", "cidr_block": "192.0.2.0/25"},
            ),
        ]

        validator._validate_api_references = MagicMock()  # type: ignore[method-assign]
        validator.validate_references(resources)

        calls = report.add_check.call_args_list
        subnet_check = [c for c in calls if "subnet_my-subnet_vcn" in str(c)]
        assert len(subnet_check) == 1
        assert subnet_check[0][1]["passed"] is False
        assert "nonexistent-vcn" in subnet_check[0][1]["message"]

    def test_valid_instance_subnet_reference(
        self, validator: OCIValidator, report: MagicMock
    ) -> None:
        """Test valid instance -> subnet reference."""
        resources = [
            ResourceConfig(
                name="my-subnet",
                type="subnet",
                provider="oci",
                config={"vcn": "my-vcn", "cidr_block": "192.0.2.0/25"},
            ),
            ResourceConfig(
                name="my-instance",
                type="instance",
                provider="oci",
                config={"subnet": "my-subnet", "shape": "VM.Standard.A1.Flex", "image": "img1"},
            ),
        ]

        validator._validate_api_references = MagicMock()  # type: ignore[method-assign]
        validator.validate_references(resources)

        calls = report.add_check.call_args_list
        instance_check = [c for c in calls if "instance_my-instance_subnet" in str(c)]
        assert len(instance_check) == 1
        assert instance_check[0][1]["passed"] is True

    def test_invalid_instance_subnet_reference(
        self, validator: OCIValidator, report: MagicMock
    ) -> None:
        """Test invalid instance -> subnet reference."""
        resources = [
            ResourceConfig(
                name="my-instance",
                type="instance",
                provider="oci",
                config={
                    "subnet": "missing-subnet",
                    "shape": "VM.Standard.A1.Flex",
                    "image": "img1",
                },
            ),
        ]

        validator._validate_api_references = MagicMock()  # type: ignore[method-assign]
        validator.validate_references(resources)

        calls = report.add_check.call_args_list
        instance_check = [c for c in calls if "instance_my-instance_subnet" in str(c)]
        assert len(instance_check) == 1
        assert instance_check[0][1]["passed"] is False
        assert "missing-subnet" in instance_check[0][1]["message"]

    def test_no_references_to_validate(self, validator: OCIValidator, report: MagicMock) -> None:
        """Test resources with no cross-references."""
        resources = [
            ResourceConfig(
                name="my-vcn",
                type="vcn",
                provider="oci",
                config={"cidr_block": "192.0.2.0/24"},
            ),
        ]

        validator._validate_api_references = MagicMock()  # type: ignore[method-assign]
        validator.validate_references(resources)

        # No checks for VCN-only resources
        report.add_check.assert_not_called()

    def test_instance_without_subnet_field(
        self, validator: OCIValidator, report: MagicMock
    ) -> None:
        """Test instance without subnet field does not fail."""
        resources = [
            ResourceConfig(
                name="my-instance",
                type="instance",
                provider="oci",
                config={"shape": "VM.Standard.A1.Flex", "image": "img1"},
            ),
        ]

        validator._validate_api_references = MagicMock()  # type: ignore[method-assign]
        validator.validate_references(resources)

        # No subnet reference, should pass silently
        calls = report.add_check.call_args_list
        instance_checks = [c for c in calls if "instance_my-instance_subnet" in str(c)]
        # With no subnet field, the check should still pass (empty subnet_ref is falsy)
        assert len(instance_checks) == 1
        assert instance_checks[0][1]["passed"] is True

    def test_multiple_resources_validation(
        self, validator: OCIValidator, report: MagicMock
    ) -> None:
        """Test validation with multiple resources."""
        resources = [
            ResourceConfig(
                name="vcn-1",
                type="vcn",
                provider="oci",
                config={"cidr_block": "192.0.2.0/24"},
            ),
            ResourceConfig(
                name="subnet-1",
                type="subnet",
                provider="oci",
                config={"vcn": "vcn-1", "cidr_block": "192.0.2.0/25"},
            ),
            ResourceConfig(
                name="subnet-2",
                type="subnet",
                provider="oci",
                config={"vcn": "vcn-1", "cidr_block": "192.0.2.128/25"},
            ),
            ResourceConfig(
                name="instance-1",
                type="instance",
                provider="oci",
                config={"subnet": "subnet-1", "shape": "VM.Standard.A1.Flex", "image": "img1"},
            ),
            ResourceConfig(
                name="instance-2",
                type="instance",
                provider="oci",
                config={"subnet": "subnet-2", "shape": "VM.Standard.A1.Flex", "image": "img1"},
            ),
        ]

        validator._validate_api_references = MagicMock()  # type: ignore[method-assign]
        validator.validate_references(resources)

        calls = report.add_check.call_args_list
        # 2 subnet checks + 2 instance checks = 4
        assert len(calls) == 4
        assert all(c[1]["passed"] is True for c in calls)


class TestValidateAPIReferences:
    """Tests for _validate_api_references method."""

    def test_skipped_when_no_compartment_ocid(self, report: MagicMock) -> None:
        """API validation skipped when compartment_ocid is missing."""
        env_config = make_env_config(
            provider_settings={
                "oci": {
                    "tenancy_ocid": "ocid1.tenancy.oc1..example",
                    "user_ocid": "ocid1.user.oc1..example",
                    "fingerprint": "aa:bb:cc:dd:ee:ff:00:11",
                    "private_key_path": "/tmp/test_key.pem",
                    "region": "us-phoenix-1",
                    # No compartment_ocid
                }
            },
        )
        validator = OCIValidator(env_config, report)

        # Should not attempt to create client
        with patch.object(validator, "_create_client") as mock_create:
            validator._validate_api_references([])
            mock_create.assert_not_called()

    def test_skipped_when_no_region(self, report: MagicMock) -> None:
        """API validation skipped when region is missing."""
        env_config = make_env_config(
            provider_settings={
                "oci": {
                    "tenancy_ocid": "ocid1.tenancy.oc1..example",
                    "user_ocid": "ocid1.user.oc1..example",
                    "fingerprint": "aa:bb:cc:dd:ee:ff:00:11",
                    "private_key_path": "/tmp/test_key.pem",
                    "compartment_ocid": "ocid1.compartment.oc1..example",
                    # No region
                }
            },
        )
        validator = OCIValidator(env_config, report)

        with patch.object(validator, "_create_client") as mock_create:
            validator._validate_api_references([])
            mock_create.assert_not_called()

    def test_skipped_when_client_creation_fails(self, validator: OCIValidator) -> None:
        """API validation skips gracefully when client creation fails."""
        validator._create_client = MagicMock(return_value=None)  # type: ignore[method-assign]

        resources = [
            ResourceConfig(
                name="my-vcn",
                type="vcn",
                provider="oci",
                config={"cidr_block": "192.0.2.0/24"},
            ),
        ]

        # Should not raise
        validator._validate_api_references(resources)

    def test_fetches_and_delegates_to_validators(self, validator: OCIValidator) -> None:
        """API references fetches data and delegates to specialized validators."""
        mock_client = oci_client_mock()
        mock_client.identity_url.return_value = "https://identity.us-phoenix-1.oraclecloud.com"
        mock_client.iaas_url.return_value = "https://iaas.us-phoenix-1.oraclecloud.com"

        compartments = [{"id": "ocid1.compartment.oc1..example", "name": "root"}]
        vcns = [{"displayName": "existing-vcn", "id": "ocid1.vcn.oc1..aaa"}]
        subnets = [{"displayName": "existing-subnet", "id": "ocid1.subnet.oc1..aaa"}]
        images = [{"id": "ocid1.image.oc1..aaa", "displayName": "Oracle-Linux-8"}]

        def mock_list(base_url: Any, path: Any) -> list[Any]:
            if "compartments" in path:
                return compartments
            elif "vcns" in path:
                return vcns
            elif "subnets" in path:
                return subnets
            elif "images" in path:
                return images
            return []

        mock_client.list_resources.side_effect = mock_list
        validator._create_client = MagicMock(return_value=mock_client)  # type: ignore[method-assign]
        validator.compartment_validator.validate = MagicMock()  # type: ignore[method-assign]
        validator.network_validator.validate = MagicMock()  # type: ignore[method-assign]
        validator.image_validator.validate = MagicMock()  # type: ignore[method-assign]

        resources = [
            ResourceConfig(
                name="my-vcn",
                type="vcn",
                provider="oci",
                config={"cidr_block": "192.0.2.0/24"},
            ),
        ]

        validator._validate_api_references(resources)

        # All four list endpoints should be called
        assert mock_client.list_resources.call_count == 4

        # Specialized validators should be called with pre-fetched data
        validator.compartment_validator.validate.assert_called_once()
        compartment_ctx = validator.compartment_validator.validate.call_args.args[0]
        assert compartment_ctx.compartment_ocid == "ocid1.compartment.oc1..example"
        assert compartment_ctx.compartments == compartments
        validator.network_validator.validate.assert_called_once()
        network_ctx = validator.network_validator.validate.call_args.args[0]
        assert network_ctx.resources == resources
        assert network_ctx.existing_vcns == vcns
        assert network_ctx.existing_subnets == subnets
        validator.image_validator.validate.assert_called_once()
        image_ctx = validator.image_validator.validate.call_args.args[0]
        assert image_ctx.resources == resources
        assert image_ctx.existing_images == images

    def test_tenancy_ocid_reaches_compartment_context(self, validator: OCIValidator) -> None:
        """The tenancy OCID is passed to the compartment validator's context."""
        mock_client = oci_client_mock()
        mock_client.list_resources.return_value = []
        validator._create_client = MagicMock(return_value=mock_client)  # type: ignore[method-assign]
        validator.compartment_validator.validate = MagicMock()  # type: ignore[method-assign]
        validator.network_validator.validate = MagicMock()  # type: ignore[method-assign]
        validator.image_validator.validate = MagicMock()  # type: ignore[method-assign]

        validator._validate_api_references([])

        ctx = validator.compartment_validator.validate.call_args.args[0]
        assert ctx.tenancy_ocid == "ocid1.tenancy.oc1..example"


class TestSafeList:
    """Tests for _safe_list helper."""

    def test_returns_list_on_success(self, validator: OCIValidator) -> None:
        """Returns list when client succeeds."""
        mock_client = oci_client_mock()
        mock_client.list_resources.return_value = [{"id": "test"}]

        result = validator._safe_list(mock_client, "https://example.com", "/path")

        assert result == [{"id": "test"}]

    def test_returns_none_on_api_error(self, validator: OCIValidator) -> None:
        """Returns None when client raises APIError."""
        mock_client = oci_client_mock()
        mock_client.list_resources.side_effect = APIError("failed", provider="oci")

        result = validator._safe_list(mock_client, "https://example.com", "/path")

        assert result is None


class TestValidateConnectivity:
    """Tests for validate_connectivity method."""

    def test_missing_credentials(self, report: MagicMock) -> None:
        """Test connectivity validation with missing credentials."""
        env_config = make_env_config(provider_settings={"oci": {}})
        validator = OCIValidator(env_config, report)
        validator._create_client = MagicMock()  # type: ignore[method-assign]

        validator.validate_connectivity()

        # Missing credentials end the check before any client is built.
        validator._create_client.assert_not_called()
        assert report.mock_calls != []

    def test_connectivity_with_valid_credentials(
        self, validator: OCIValidator, report: MagicMock
    ) -> None:
        """Test that connectivity creates a client and calls list_resources."""
        validator.api_validator.get_credentials = MagicMock(  # type: ignore[method-assign]
            return_value={
                "tenancy_ocid": "ocid1.tenancy.oc1..example",
                "user_ocid": "ocid1.user.oc1..example",
                "fingerprint": "aa:bb:cc:dd:ee:ff:00:11",
                "private_key_path": "/tmp/test_key.pem",
                "region": "us-phoenix-1",
            }
        )
        mock_client = oci_client_mock()
        mock_client.identity_url.return_value = "https://identity.us-phoenix-1.oraclecloud.com"
        mock_client.list_resources.return_value = [{"name": "AD-1"}]
        validator._create_client = MagicMock(return_value=mock_client)  # type: ignore[method-assign]
        validator.api_validator.add_success = MagicMock()  # type: ignore[method-assign]

        validator.validate_connectivity()

        mock_client.list_resources.assert_called_once()
        validator.api_validator.add_success.assert_called()

    def test_connectivity_client_creation_fails(
        self, validator: OCIValidator, report: MagicMock
    ) -> None:
        """Test connectivity when client creation fails."""
        validator.api_validator.get_credentials = MagicMock(  # type: ignore[method-assign]
            return_value={
                "tenancy_ocid": "t",
                "user_ocid": "u",
                "fingerprint": "f",
                "private_key_path": "/nonexistent",
                "region": "us-phoenix-1",
            }
        )
        validator._create_client = MagicMock(return_value=None)  # type: ignore[method-assign]

        validator.validate_connectivity()

        # Should not crash


class TestCreateClient:
    """Tests for _create_client helper."""

    def test_returns_none_on_configuration_error(self, validator: OCIValidator) -> None:
        """Returns None and reports warning when client creation fails."""
        validator.api_validator.add_error = MagicMock()  # type: ignore[method-assign]
        with patch(
            "infrafoundry.providers.oci.validator.OCIClient.from_provider_settings",
            side_effect=ConfigurationError("key not found"),
        ):
            result = validator._create_client()

        assert result is None
        validator.api_validator.add_error.assert_called_once()

    def test_returns_client_on_success(self, validator: OCIValidator, tmp_path: Path) -> None:
        """Returns OCIClient when creation succeeds."""
        mock_client = oci_client_mock()
        with patch(
            "infrafoundry.providers.oci.validator.OCIClient.from_provider_settings",
            return_value=mock_client,
        ):
            result = validator._create_client()

        assert result is mock_client


def _vcn_res(name: str, cidr: Any) -> ResourceConfig:
    return ResourceConfig(name=name, type="vcn", provider="oci", config={"cidr_block": cidr})


def _subnet_res(name: str, vcn: str, cidr: Any) -> ResourceConfig:
    return ResourceConfig(
        name=name, type="subnet", provider="oci", config={"vcn": vcn, "cidr_block": cidr}
    )


def _cidr_failures(report: MagicMock) -> list[dict[str, Any]]:
    return [
        c[1]
        for c in report.add_check.call_args_list
        if c[1]["passed"] is False and "_cidr_" in c[1]["check_name"]
    ]


class TestSubnetCidrs:
    """Offline subnet CIDR checks: inside the VCN, no overlap (#1521)."""

    def test_valid_subnets_report_nothing(self, validator: OCIValidator, report: MagicMock) -> None:
        """Subnets inside the VCN and disjoint add no CIDR failure."""
        validator.validate_offline(
            [
                _vcn_res("v", "192.0.2.0/24"),
                _subnet_res("a", "v", "192.0.2.0/25"),
                _subnet_res("b", "v", "192.0.2.128/25"),
            ]
        )
        assert _cidr_failures(report) == []

    def test_subnet_outside_vcn_is_error(self, validator: OCIValidator, report: MagicMock) -> None:
        """A subnet outside its VCN CIDR is an ERROR naming both CIDRs."""
        validator.validate_offline(
            [_vcn_res("v", "10.0.0.0/16"), _subnet_res("w", "v", "198.51.100.0/24")]
        )
        failures = _cidr_failures(report)
        assert len(failures) == 1
        assert failures[0]["check_name"] == "oci_subnet_w_cidr_outside_vcn"
        assert failures[0]["level"] == ValidationLevel.ERROR
        assert "198.51.100.0/24" in failures[0]["message"]
        assert "10.0.0.0/16" in failures[0]["message"]

    def test_overlapping_subnets_are_error(
        self, validator: OCIValidator, report: MagicMock
    ) -> None:
        """Two overlapping subnets of one VCN are an ERROR."""
        validator.validate_offline(
            [
                _vcn_res("v", "192.0.2.0/24"),
                _subnet_res("a", "v", "192.0.2.0/25"),
                _subnet_res("b", "v", "192.0.2.64/26"),
            ]
        )
        failures = _cidr_failures(report)
        assert len(failures) == 1
        assert failures[0]["check_name"] == "oci_subnet_a_b_cidr_overlap"
        assert failures[0]["level"] == ValidationLevel.ERROR

    def test_same_cidr_in_different_vcns_is_not_overlap(
        self, validator: OCIValidator, report: MagicMock
    ) -> None:
        """Overlap is only checked within one VCN."""
        validator.validate_offline(
            [
                _vcn_res("v1", "192.0.2.0/24"),
                _vcn_res("v2", "192.0.2.0/24"),
                _subnet_res("a", "v1", "192.0.2.0/25"),
                _subnet_res("b", "v2", "192.0.2.0/25"),
            ]
        )
        assert _cidr_failures(report) == []

    @pytest.mark.parametrize(
        ("vcn_cidr", "subnet_cidr", "vcn_ref"),
        [
            ("192.0.2.0/24", "not-a-cidr", "v"),
            ("not-a-cidr", "192.0.2.0/25", "v"),
            ("192.0.2.0/24", "192.0.2.0/25", "missing-vcn"),
            ("192.0.2.0/24", None, "v"),
            (None, "192.0.2.0/25", "v"),
        ],
    )
    def test_unresolvable_or_unparsable_is_skipped(
        self,
        validator: OCIValidator,
        report: MagicMock,
        vcn_cidr: Any,
        subnet_cidr: Any,
        vcn_ref: str,
    ) -> None:
        """Missing VCN, missing or unparsable CIDRs add no CIDR failure."""
        validator.validate_offline(
            [_vcn_res("v", vcn_cidr), _subnet_res("s", vcn_ref, subnet_cidr)]
        )
        assert _cidr_failures(report) == []
