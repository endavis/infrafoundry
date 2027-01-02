"""A failed or unparsable plan is a failed drift check in every runner (#2011)."""

from typing import Any

import pytest

from infrafoundry.core.result_types import drift_check_failed
from infrafoundry.core.runners import (
    AiqumRestRunner,
    OntapRestRunner,
    OpenWrtAnsibleRunner,
    ProxmoxCorosyncRunner,
    ProxmoxNodeAddressRunner,
    ProxmoxNodeNetworkRunner,
)
from infrafoundry.core.runners.mikrotik_rest_runner import MikroTikRestRunner
from infrafoundry.core.runners.omv_rpc_runner import OmvRpcRunner
from infrafoundry.core.runners.pulumi_runner import PulumiRunner
from infrafoundry.core.runners.qnap_rest_runner import QnapRestRunner
from infrafoundry.core.runners.terraform_runner import SKIPPED_PLAN_SUMMARY, TerraformRunner

JSON_RUNNERS = [
    QnapRestRunner,
    OntapRestRunner,
    MikroTikRestRunner,
    ProxmoxCorosyncRunner,
    AiqumRestRunner,
    OpenWrtAnsibleRunner,
    OmvRpcRunner,
    ProxmoxNodeNetworkRunner,
    ProxmoxNodeAddressRunner,
]


@pytest.mark.unit
@pytest.mark.parametrize("runner_cls", [*JSON_RUNNERS, TerraformRunner, PulumiRunner])
def test_failed_plan_is_a_failed_check(runner_cls: Any) -> None:
    info = runner_cls().parse_plan_for_drift({"success": False, "error": "boom"})

    assert drift_check_failed(info)
    assert "boom" in info["summary"]


@pytest.mark.unit
@pytest.mark.parametrize("runner_cls", [*JSON_RUNNERS, TerraformRunner])
@pytest.mark.parametrize("output", ["not json at all", "[1, 2]", "garbage", "nothing recognisable"])
def test_unparsable_output_is_a_failed_check(runner_cls: Any, output: str) -> None:
    if runner_cls is TerraformRunner and output == "[1, 2]":
        output = "unrecognised"
    info = runner_cls().parse_plan_for_drift({"success": True, "output": output})

    assert drift_check_failed(info)


@pytest.mark.unit
@pytest.mark.parametrize("runner_cls", JSON_RUNNERS)
def test_counts_still_parse(runner_cls: Any) -> None:
    info = runner_cls().parse_plan_for_drift(
        {"success": True, "output": '{"create": 1, "update": 0, "delete": 2}'}
    )

    assert not drift_check_failed(info)
    assert info["has_changes"] is True
    assert (info["to_add"], info["to_destroy"]) == (1, 2)


@pytest.mark.unit
def test_terraform_failed_plan_saying_no_changes_is_still_failed() -> None:
    info = TerraformRunner().parse_plan_for_drift(
        {"success": False, "error": "exit 1", "output": "No changes. Infrastructure is up-to-date."}
    )

    assert drift_check_failed(info)
    assert info["summary"] == "exit 1"
    assert "No changes" in info["raw_output"]


@pytest.mark.unit
def test_terraform_skipped_plan_is_a_success() -> None:
    info = TerraformRunner().parse_plan_for_drift({"success": True, "skipped": True})

    assert not drift_check_failed(info)
    assert info["summary"] == SKIPPED_PLAN_SUMMARY
