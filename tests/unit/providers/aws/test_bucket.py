"""Tests for the AWS ``bucket`` resource: validation and Terraform generation."""

import re
from typing import Any

import pytest

from infrafoundry.core.exceptions import SchemaValidationError
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.aws import AWSProvider
from infrafoundry.providers.aws.validators import BucketValidator
from infrafoundry.providers.aws.validators.context import AWSConfigContext

from .conftest import bucket

NAME = "example-tfstate-bucket"


def _report(*resources: Any) -> ValidationReport:
    report = ValidationReport()
    BucketValidator(report).validate(AWSConfigContext.from_resources(list(resources)))
    return report


def _failed(report: ValidationReport, level: ValidationLevel = ValidationLevel.ERROR) -> set[str]:
    return {r.check_name for r in report.results if not r.passed and r.level == level}


def _tf(provider: AWSProvider, *resources: Any) -> dict[str, str]:
    provider.generate_terraform(list(resources))
    return {p.name: p.read_text() for p in provider.terraform_dir.glob("*") if p.is_file()}


class TestValidator:
    def test_valid_defaults(self) -> None:
        assert not _failed(_report(bucket()))

    @pytest.mark.parametrize(
        "name",
        [
            "ab",
            "a" * 64,
            "Upper-case",
            "has.dot-name",
            "1starts-digit",
            "ends-with-dash-",
            "xn--bucket",
            "sthree-bucket",
            "amzn-s3-demo-bucket",
            "bucket-s3alias",
            "bucket--ol-s3",
            "bucket--x-s3",
            "bucket--table-s3",
            "under_score",
        ],
    )
    def test_bad_names(self, name: str) -> None:
        assert f"aws_bucket_{name}_name" in _failed(_report(bucket(name)))

    @pytest.mark.parametrize("key", ["versioning", "force_destroy", "prevent_destroy"])
    def test_bool_fields(self, key: str) -> None:
        assert f"aws_bucket_{NAME}_{key}" in _failed(_report(bucket(**{key: "yes"})))

    @pytest.mark.parametrize("key", ["kms_key_id", "region"])
    @pytest.mark.parametrize("value", ["", 5])
    def test_nonempty_string_fields(self, key: str, value: Any) -> None:
        assert f"aws_bucket_{NAME}_{key}" in _failed(_report(bucket(**{key: value})))

    def test_tags_must_be_mapping(self) -> None:
        assert f"aws_bucket_{NAME}_tags" in _failed(_report(bucket(tags=["a"])))

    def test_public_access_block_forms(self) -> None:
        ok = _report(bucket(public_access_block={"block_public_acls": False}))
        assert not _failed(ok)
        assert f"aws_bucket_{NAME}_public_access_block" in _failed(
            _report(bucket(public_access_block="no"))
        )
        assert f"aws_bucket_{NAME}_public_access_block" in _failed(
            _report(bucket(public_access_block={"nope": True}))
        )
        assert f"aws_bucket_{NAME}_public_access_block" in _failed(
            _report(bucket(public_access_block={"block_public_acls": "x"}))
        )

    def test_all_flags_off_warns(self) -> None:
        for value in (
            False,
            dict.fromkeys(
                (
                    "block_public_acls",
                    "block_public_policy",
                    "ignore_public_acls",
                    "restrict_public_buckets",
                ),
                False,
            ),
        ):
            report = _report(bucket(public_access_block=value))
            assert not _failed(report)
            assert f"aws_bucket_{NAME}_public_access_block" in _failed(
                report, ValidationLevel.WARNING
            )

    def test_lifecycle_not_a_list(self) -> None:
        assert f"aws_bucket_{NAME}_lifecycle" in _failed(_report(bucket(lifecycle={})))

    def test_lifecycle_rule_not_a_mapping(self) -> None:
        assert f"aws_bucket_{NAME}_lifecycle_0" in _failed(_report(bucket(lifecycle=["x"])))

    def test_lifecycle_rule_errors(self) -> None:
        rules = [
            {"time_amount": 0, "time_unit": "HOURS", "prefix": 3, "enabled": "x"},
            {"name": "a", "time_amount": True},
            {"name": "a", "time_amount": 1},
            {"name": "n" * 256, "time_amount": 1},
            {"name": "t", "action": "ABORT", "target": "objects", "time_amount": 1},
            {"name": "z", "action": "WRONG", "time_amount": 1},
            {"name": "y", "action": "ARCHIVE", "time_amount": 1},
        ]
        failed = _failed(_report(bucket(lifecycle=rules)))
        p = f"aws_bucket_{NAME}_lifecycle_"
        for suffix in (
            "0_name",
            "0_time_amount",
            "0_time_unit",
            "0_prefix",
            "0_enabled",
            "1_time_amount",
            "2_name",
            "3_name",
            "4_target",
            "5_action",
            "6_action",
        ):
            assert p + suffix in failed

    def test_transition_message_says_unsupported(self) -> None:
        report = _report(bucket(lifecycle=[{"name": "y", "action": "ARCHIVE", "time_amount": 1}]))
        assert any("transitions are not supported" in r.message for r in report.results)

    def test_previous_versions_without_versioning_warns(self) -> None:
        rule = {"name": "old", "target": "previous-object-versions", "time_amount": 30}
        report = _report(bucket(versioning=False, lifecycle=[rule]))
        assert not _failed(report)
        assert f"aws_bucket_{NAME}_lifecycle_0_target" in _failed(report, ValidationLevel.WARNING)

    def test_ignores_other_types(self) -> None:
        from .conftest import volume

        assert not _report(volume()).results


class TestGeneration:
    def test_defaults(self, provider: AWSProvider) -> None:
        tf = _tf(provider, bucket("state-store"))["s3_buckets.tf"]
        assert 'resource "aws_s3_bucket" "state_store"' in tf
        assert 'bucket        = "state-store"' in tf
        assert "force_destroy = false" in tf
        assert "prevent_destroy = true" in tf
        assert 'resource "aws_s3_bucket_versioning" "state_store_versioning"' in tf
        assert 'status = "Enabled"' in tf
        assert 'sse_algorithm = "AES256"' in tf
        assert "bucket_key_enabled" not in tf
        for flag in (
            "block_public_acls",
            "block_public_policy",
            "ignore_public_acls",
            "restrict_public_buckets",
        ):
            assert f"{flag} " in tf
        assert tf.count("= true\n") >= 4
        assert "aws_s3_bucket_lifecycle_configuration" not in tf
        assert "region" not in tf

    def test_options(self, provider: AWSProvider) -> None:
        tf = _tf(
            provider,
            bucket(
                NAME,
                versioning=False,
                force_destroy=True,
                prevent_destroy=False,
                kms_key_id="alias/example",
                region="eu-west-1",
                tags={"Env": "test"},
                public_access_block={"block_public_acls": False},
            ),
        )["s3_buckets.tf"]
        assert 'status = "Suspended"' in tf
        assert "Disabled" not in tf
        assert "force_destroy = true" in tf
        assert "prevent_destroy" not in tf
        assert 'sse_algorithm     = "aws:kms"' in tf
        assert 'kms_master_key_id = "alias/example"' in tf
        assert "bucket_key_enabled = true" in tf
        assert len(re.findall(r'region\s+= "eu-west-1"', tf)) == 4
        assert '"Env" = "test"' in tf
        assert "block_public_acls       = false" in tf
        assert "block_public_policy     = true" in tf

    def test_lifecycle_rules(self, provider: AWSProvider) -> None:
        rules = [
            {"name": "expire-logs", "prefix": "logs/", "time_amount": 30},
            {
                "name": "old-versions",
                "target": "previous-object-versions",
                "time_amount": 7,
                "enabled": False,
            },
            {"name": "abort-mpu", "action": "ABORT", "time_amount": 2},
        ]
        tf = _tf(provider, bucket(NAME, lifecycle=rules))["s3_buckets.tf"]
        assert 'resource "aws_s3_bucket_lifecycle_configuration"' in tf
        assert 'id     = "expire-logs"' in tf
        assert 'prefix = "logs/"' in tf
        assert "days = 30" in tf
        assert "noncurrent_days = 7" in tf
        assert 'status = "Disabled"' in tf
        assert "days_after_initiation = 2" in tf
        assert "filter {}" in tf
        assert "depends_on = [aws_s3_bucket_versioning.example_tfstate_bucket_versioning]" in tf

    def test_regeneration_is_byte_identical(self, provider: AWSProvider) -> None:
        res = bucket(NAME, lifecycle=[{"name": "a", "time_amount": 1}], kms_key_id="k")
        first = _tf(provider, res)["s3_buckets.tf"]
        assert _tf(provider, res)["s3_buckets.tf"] == first

    def test_import_only_primary(self, provider: AWSProvider) -> None:
        tf = _tf(provider, bucket(NAME, import_id=NAME))["s3_buckets.tf"]
        assert tf.count("import {") == 1
        assert f'to = aws_s3_bucket.example_tfstate_bucket\n  id = "{NAME}"' in tf

    def test_outputs(self, provider: AWSProvider) -> None:
        tf = _tf(provider, bucket())["outputs.tf"]
        assert 'output "bucket_names"' in tf
        assert 'output "bucket_arns"' in tf
        assert "aws_s3_bucket.example_tfstate_bucket.arn" in tf

    def test_invalid_raises(self, provider: AWSProvider) -> None:
        with pytest.raises(SchemaValidationError, match="aws_bucket_Bad_name"):
            provider.generate_terraform([bucket("Bad")])
