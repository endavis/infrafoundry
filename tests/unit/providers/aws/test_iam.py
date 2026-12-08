"""Tests for the AWS ``iam_user``, ``iam_policy`` and ``iam_access_key`` resources."""

import json
import re
from typing import Any

import pytest

from infrafoundry.core.exceptions import ConfigurationError, SchemaValidationError
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.aws import AWSProvider
from infrafoundry.providers.aws.validators import IamValidator
from infrafoundry.providers.aws.validators.context import AWSConfigContext

from .conftest import iam_key, iam_policy, iam_user, res


def _report(*resources: Any, reference: list[Any] | None = None) -> ValidationReport:
    report = ValidationReport()
    IamValidator(report).validate(AWSConfigContext.from_resources(list(resources), reference))
    return report


def _failed(report: ValidationReport, level: ValidationLevel = ValidationLevel.ERROR) -> set[str]:
    return {r.check_name for r in report.results if not r.passed and r.level == level}


def _tf(provider: AWSProvider, *resources: Any) -> dict[str, str]:
    provider.generate_terraform(list(resources))
    return {p.name: p.read_text() for p in provider.terraform_dir.glob("*") if p.is_file()}


def _policy_json(iam_tf: str) -> dict[str, Any]:
    match = re.search(r"policy = jsonencode\((.*)\)\n", iam_tf)
    assert match
    return json.loads(match.group(1))  # type: ignore[no-any-return]


class TestValidator:
    def test_valid_example(self) -> None:
        report = _report(iam_user(), iam_policy(), iam_key())
        assert not _failed(report)
        assert not _failed(report, ValidationLevel.WARNING)

    def test_unknown_user(self) -> None:
        failed = _failed(_report(iam_policy(), iam_key()))
        assert {"aws_iam_policy_backup-access_user", "aws_iam_access_key_backup_user"} <= failed

    def test_missing_user(self) -> None:
        assert "aws_iam_access_key_k_user" in _failed(_report(res("k", "iam_access_key")))

    def test_reference_scope_users_resolve(self) -> None:
        key = iam_key()
        assert not _failed(_report(key, reference=[iam_user(), key]))

    @pytest.mark.parametrize("name", ["1abc", "has.dot", "a b", "x" * 65, "_lead"])
    def test_bad_user_names(self, name: str) -> None:
        assert f"aws_iam_user_{name}_name" in _failed(_report(iam_user(name)))

    def test_policy_name_limit(self) -> None:
        name = "p" * 129
        failed = _failed(_report(iam_user(), iam_policy(name)))
        assert f"aws_iam_policy_{name}_name" in failed

    def test_description_comma_rejected(self) -> None:
        report = _report(iam_user(description="Read-only access, for backups"))
        failed = _failed(report)
        assert "aws_iam_user_svc-backup_description_chars" in failed
        msg = " ".join(r.message for r in report.results if not r.passed)
        assert "svc-backup" in msg
        assert "letters, numbers, spaces" in msg

    @pytest.mark.parametrize(
        "description", ["Backup user: state/bucket_1 = a+b-c@x.y", "Café 数据"]
    )
    def test_description_plain_accepted(self, description: str) -> None:
        assert not _failed(_report(iam_user(description=description)))

    def test_tag_key_and_value_chars(self) -> None:
        failed = _failed(_report(iam_user(tags={"bad,key": "ok", "good": "bad;value"})))
        assert "aws_iam_user_svc-backup_tag_bad,key_key_chars" in failed
        assert "aws_iam_user_svc-backup_tag_good_value_chars" in failed

    def test_tag_lengths(self) -> None:
        assert not _failed(_report(iam_user(tags={"k" * 128: "v" * 256})))
        failed = _failed(_report(iam_user(description="d" * 257, tags={"k" * 129: "v" * 257})))
        assert "aws_iam_user_svc-backup_description_length" in failed
        assert f"aws_iam_user_svc-backup_tag_{'k' * 129}_key_length" in failed
        assert f"aws_iam_user_svc-backup_tag_{'k' * 129}_value_length" in failed

    def test_description_and_tags(self) -> None:
        failed = _failed(_report(iam_user(description=3, tags={"a": 1})))
        assert {"aws_iam_user_svc-backup_description", "aws_iam_user_svc-backup_tags"} <= failed

    @pytest.mark.parametrize(
        ("statements", "check"),
        [
            (None, "statements"),
            ([], "statements"),
            (["x"], "statements_0"),
            ([{"actions": ["a"], "resources": ["*"], "bogus": 1}], "statements_0_keys"),
            ([{"actions": ["a"], "resources": ["*"], "effect": "Maybe"}], "statements_0_effect"),
            ([{"actions": ["a"], "resources": ["*"], "sid": ""}], "statements_0_sid"),
            ([{"resources": ["*"]}], "statements_0_actions"),
            ([{"actions": [], "resources": ["*"]}], "statements_0_actions"),
            ([{"actions": ["a"], "resources": "*"}], "statements_0_resources"),
            ([{"actions": ["a"], "resources": [""]}], "statements_0_resources"),
        ],
    )
    def test_statement_errors(self, statements: Any, check: str) -> None:
        policy = iam_policy(statements=statements)
        assert f"aws_iam_policy_backup-access_{check}" in _failed(_report(iam_user(), policy))

    def test_key_output_name_warning(self) -> None:
        report = _report(iam_user(), iam_key("Bad.Name"))
        assert "aws_iam_access_key_Bad.Name_output_name" in _failed(report, ValidationLevel.WARNING)
        assert not _failed(_report(iam_user(), iam_key("my-key")), ValidationLevel.WARNING)


class TestGeneration:
    def test_users_policy_and_keys(self, provider: AWSProvider) -> None:
        files = _tf(provider, iam_user(description="Backup"), iam_policy(), iam_key())
        tf = files["iam.tf"]
        assert 'resource "aws_iam_user" "svc_backup"' in tf
        assert 'name = "svc-backup"' in tf
        assert 'Description = "Backup"' in tf
        assert 'resource "aws_iam_user_policy" "backup_access"' in tf
        assert "user   = aws_iam_user.svc_backup.name" in tf
        assert 'resource "aws_iam_access_key" "backup"' in tf
        assert _policy_json(tf) == {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Sid": "ListBucket",
                    "Effect": "Allow",
                    "Action": ["s3:ListBucket"],
                    "Resource": ["arn:aws:s3:::example-tfstate-bucket"],
                }
            ],
        }

    def test_interpolation_escaped(self, provider: AWSProvider) -> None:
        statements = [{"actions": ["s3:*"], "resources": ["arn:aws:s3:::b/${aws:username}/*"]}]
        tf = _tf(provider, iam_user(), iam_policy(statements=statements))["iam.tf"]
        assert "$${aws:username}" in tf
        assert "${aws:username}" not in tf.replace("$${", "")

    def test_sensitive_outputs(self, provider: AWSProvider) -> None:
        out = _tf(provider, iam_user(), iam_key("my-key"))["outputs.tf"]
        for suffix, attr in (("id", "id"), ("secret", "secret")):
            block = re.search(
                rf'output "iam_access_key_my_key_{suffix}" \{{(.*?)\n\}}', out, re.DOTALL
            )
            assert block
            assert f"aws_iam_access_key.my_key.{attr}" in block.group(1)
            assert "sensitive   = true" in block.group(1)

    def test_no_iam_file_without_iam_resources(self, provider: AWSProvider) -> None:
        files = _tf(provider, res("web", "security_group", vpc_id="vpc-0123456789abcdef0"))
        assert "iam.tf" not in files
        assert "iam_access_key" not in files["outputs.tf"]

    def test_deterministic(self, provider: AWSProvider) -> None:
        resources = [iam_user(), iam_policy(), iam_key()]
        first = _tf(provider, *resources)["iam.tf"]
        assert _tf(provider, *resources)["iam.tf"] == first

    def test_inputs_not_mutated(self, provider: AWSProvider) -> None:
        policy = iam_policy()
        _tf(provider, iam_user(), policy)
        assert "user_tf" not in policy.config
        assert "policy_document" not in policy.config

    def test_invalid_config_raises(self, provider: AWSProvider) -> None:
        with pytest.raises(SchemaValidationError, match="statements"):
            provider.generate_terraform([iam_user(), iam_policy(statements=[])])

    def test_unknown_user_raises(self) -> None:
        with pytest.raises(ConfigurationError, match="undefined iam_user"):
            AWSProvider._resolve_iam_refs({"iam_access_key": [iam_key()]})
