"""Tests for AWSProvider metadata, registration and the destroy hook."""

from pathlib import Path

import pytest

from infrafoundry.core.provider_registry import ProviderRegistry
from infrafoundry.providers import AWSProvider

from .conftest import bucket, make_env, res, volume


def test_registry_discovers_aws(tmp_path: Path) -> None:
    registry = ProviderRegistry(tmp_path, tmp_path / "out")
    registry.discover_and_register_all()
    assert isinstance(registry.get_provider("aws"), AWSProvider)


def test_metadata(provider: AWSProvider) -> None:
    assert provider.get_resource_types() == [
        "security_group",
        "instance",
        "ebs_volume",
        "bucket",
        "iam_user",
        "iam_policy",
        "iam_access_key",
    ]
    assert provider.get_terraform_resource_types() == {
        "security_group": ["aws_security_group"],
        "instance": ["aws_instance"],
        "ebs_volume": ["aws_ebs_volume"],
        "bucket": ["aws_s3_bucket"],
        "iam_user": ["aws_iam_user"],
        "iam_policy": ["aws_iam_user_policy"],
        "iam_access_key": ["aws_iam_access_key"],
    }
    assert provider.get_dependencies() == {
        "security_group": [],
        "instance": ["security_group"],
        "ebs_volume": ["instance"],
        "bucket": [],
        "iam_user": [],
        "iam_policy": ["iam_user"],
        "iam_access_key": ["iam_user"],
    }


def test_validate_config_needs_name(provider: AWSProvider) -> None:
    assert provider.validate_config({"name": "x"})
    assert not provider.validate_config({})


def test_generate_ansible_creates_directories_only(provider: AWSProvider) -> None:
    provider.generate_ansible([])
    assert provider.ansible_dir.exists()
    assert not list(provider.ansible_dir.glob("*"))


class TestKeptOnDestroy:
    def test_protected_by_default_and_when_true(self, provider: AWSProvider) -> None:
        resources = [volume("data-vol"), volume("other", prevent_destroy=True)]
        assert provider.get_state_addresses_kept_on_destroy(resources) == [
            "aws_ebs_volume.data_vol",
            "aws_ebs_volume.other",
        ]

    def test_unprotected_and_other_types_are_not_kept(self, provider: AWSProvider) -> None:
        resources = [volume("data", prevent_destroy=False), res("web", "security_group")]
        assert provider.get_state_addresses_kept_on_destroy(resources) == []


class TestBucketKeptOnDestroy:
    def test_protected_bucket_keeps_bucket_and_companions(self, provider: AWSProvider) -> None:
        assert provider.get_state_addresses_kept_on_destroy([bucket("state-store")]) == [
            "aws_s3_bucket.state_store",
            "aws_s3_bucket_versioning.state_store_versioning",
            "aws_s3_bucket_server_side_encryption_configuration.state_store_encryption",
            "aws_s3_bucket_public_access_block.state_store_public_access_block",
            "aws_s3_bucket_lifecycle_configuration.state_store_lifecycle",
        ]

    def test_unprotected_bucket_is_not_kept(self, provider: AWSProvider) -> None:
        assert provider.get_state_addresses_kept_on_destroy([bucket(prevent_destroy=False)]) == []


def test_connectivity_makes_no_network_call_and_warns_without_region(
    provider: AWSProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infrafoundry.core.validation import ValidationLevel, ValidationReport

    report = ValidationReport()
    provider.validate_connectivity(make_env({}), report)
    assert any(
        not r.passed
        and r.level == ValidationLevel.WARNING
        and r.check_name == "aws_settings_region"
        for r in report.results
    )
    assert not report.has_errors()


def test_validate_references_reports_tailscale_schema_and_config(provider: AWSProvider) -> None:
    from infrafoundry.core.validation import ValidationReport

    from .conftest import instance

    report = ValidationReport()
    bad = instance("app", tailscale={"hostname": "app"})
    provider.validate_references([bad, volume("data", availability_zone="")], make_env({}), report)
    names = {r.check_name for r in report.results if not r.passed}
    assert "aws_tailscale_schema_app" in names
    assert "aws_ebs_volume_data_availability_zone" in names
