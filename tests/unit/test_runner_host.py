"""Tests for HostRunner."""

import json
import logging
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from infrafoundry.core.exceptions import OutputReferenceError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.runners.host_runner import AUTH_ENV_VAR, HostRunner
from infrafoundry.providers.host import HostProvider
from tests.unit.providers.host.conftest import (
    AUTH_REF,
    SECRET_VALUE,
    host,
    local_host,
    make_env,
    tailscale_block,
)

PATCH_RUN = "infrafoundry.core.runners.host_runner.subprocess.run"


@pytest.fixture
def runner() -> HostRunner:
    return HostRunner()


@pytest.fixture
def provider(tmp_path: Path) -> HostProvider:
    (tmp_path / "envs").mkdir()
    (tmp_path / "playbooks").mkdir()
    (tmp_path / "playbooks" / "base.yml").write_text("---\n")
    p = HostProvider(tmp_path / "envs", tmp_path / "output")
    p.set_environment("test")
    return p


def _generate(provider: HostProvider, *resources: ResourceConfig) -> None:
    provider.generate_host(list(resources))


def _ok() -> MagicMock:
    return MagicMock(returncode=0)


@pytest.fixture(autouse=True)
def _ansible_present() -> Any:
    with patch("shutil.which", return_value="/usr/bin/ansible-playbook"):
        yield


def test_runner_identity(runner: HostRunner) -> None:
    assert runner.tool_name == "host_ansible"
    assert runner.is_iac_runner
    assert runner.initialize(Path("."))["success"]


def test_non_host_provider_is_skipped_without_subprocess(runner: HostRunner) -> None:
    other = MagicMock()
    other.name = "aws"
    with patch(PATCH_RUN) as run:
        assert runner.plan(other)["has_changes"] is False
        applied = runner.apply(other)
        assert applied["success"] and applied["resource_outcomes"] == []
        assert runner.destroy(other, resource_names=["x"])["resources_destroyed"] == 0
    run.assert_not_called()


def test_plan_runs_no_subprocess(runner: HostRunner, provider: HostProvider) -> None:
    _generate(provider, host("a"), host("b"))
    with patch(PATCH_RUN) as run:
        result = runner.plan(provider)
    run.assert_not_called()
    assert result["has_changes"] is True
    assert "2 existing host(s)" in result["changes_summary"]


def test_plan_without_hosts(runner: HostRunner, provider: HostProvider) -> None:
    assert runner.plan(provider)["has_changes"] is False


def test_apply_argv_cwd_and_create_outcome(runner: HostRunner, provider: HostProvider) -> None:
    _generate(provider, host("a", ansible={"playbooks": ["playbooks/base.yml"]}))
    with patch(PATCH_RUN, return_value=_ok()) as run:
        result = runner.apply(provider)
    argv = run.call_args.args[0]
    assert argv == [
        "/usr/bin/ansible-playbook",
        "-i",
        "inventory.yml",
        "--limit",
        "a",
        str((provider.repo_root / "playbooks" / "base.yml").resolve()),
    ]
    assert run.call_args.kwargs["cwd"] == provider.ansible_dir
    assert run.call_args.kwargs["env"] is None
    assert result["resources_created"] == 1
    outcome = result["resource_outcomes"][0]
    assert (outcome.address, outcome.action, outcome.resource_name) == ("host.a", "create", "a")


def test_apply_local_host_uses_the_same_argv_shape(
    runner: HostRunner, provider: HostProvider
) -> None:
    route = {"destination": "192.0.2.0/24", "gateway": "198.51.100.1"}
    _generate(provider, local_host(routes=[route]))
    with patch(PATCH_RUN, return_value=_ok()) as run:
        result = runner.apply(provider)
    argv = run.call_args.args[0]
    assert argv[1:5] == ["-i", "inventory.yml", "--limit", "controller1"]
    assert argv[-1].endswith("routes.yml")
    assert result["resource_outcomes"][0].action == "create"
    inventory = (provider.ansible_dir / "inventory.yml").read_text()
    assert "ansible_connection: local" in inventory


def test_apply_reports_update_for_a_managed_host(
    runner: HostRunner, provider: HostProvider
) -> None:
    _generate(provider, host("a"), host("b"))
    managed = {"host": [ResourceConfig(name="a", type="host", provider="host", config={})]}
    result = runner.apply(provider, managed_resources=managed)
    actions = {o.resource_name: o.action for o in result["resource_outcomes"]}
    assert actions == {"a": "update", "b": "create"}
    assert result["resources_updated"] == 1
    assert result["resources_created"] == 1


def test_apply_target_filter(runner: HostRunner, provider: HostProvider) -> None:
    _generate(provider, host("a", ansible={"playbooks": ["playbooks/base.yml"]}), host("b"))
    with patch(PATCH_RUN, return_value=_ok()) as run:
        result = runner.apply(provider, target_resources=["a"], resource_names=["a", "b"])
    assert run.call_count == 1
    assert [o.resource_name for o in result["resource_outcomes"]] == ["a"]


def test_apply_without_playbooks_still_reports_the_host(
    runner: HostRunner, provider: HostProvider
) -> None:
    _generate(provider, host("a"))
    with patch(PATCH_RUN) as run:
        result = runner.apply(provider)
    run.assert_not_called()
    assert result["resource_outcomes"][0].action == "create"


def test_secret_env_var_only_on_the_enrollment_run(
    runner: HostRunner, provider: HostProvider
) -> None:
    _generate(
        provider,
        host("a", tailscale=tailscale_block(), ansible={"playbooks": ["playbooks/base.yml"]}),
    )
    env = make_env({"tailscale": {"oauth_client_secret": SECRET_VALUE}})
    with (
        patch.object(HostProvider, "_load_environment_config", return_value=env),
        patch(PATCH_RUN, return_value=_ok()) as run,
    ):
        runner.apply(provider)
    first, second = run.call_args_list
    assert first.kwargs["env"][AUTH_ENV_VAR] == SECRET_VALUE
    assert first.args[0][-1].endswith("tailscale.yml")
    assert second.kwargs["env"] is None
    assert SECRET_VALUE not in " ".join(first.args[0] + second.args[0])


def test_failure_message_has_no_secret(runner: HostRunner, provider: HostProvider) -> None:
    _generate(provider, host("a", tailscale=tailscale_block()))
    env = make_env({"tailscale": {"oauth_client_secret": SECRET_VALUE}})
    with (
        patch.object(HostProvider, "_load_environment_config", return_value=env),
        patch(PATCH_RUN, return_value=MagicMock(returncode=2)),
    ):
        result = runner.apply(provider)
    assert result["success"] is False
    assert "host 'a'" in result["error"]
    assert "exit 2" in result["error"]
    assert SECRET_VALUE not in result["error"]


def test_unresolvable_secret_fails_without_running(
    runner: HostRunner, provider: HostProvider
) -> None:
    _generate(provider, host("a", tailscale=tailscale_block()))
    env = make_env({})
    with (
        patch.object(HostProvider, "_load_environment_config", return_value=env),
        patch(PATCH_RUN) as run,
    ):
        result = runner.apply(provider)
    run.assert_not_called()
    assert result["success"] is False
    assert AUTH_REF in result["error"]


def test_failure_stops_before_later_hosts(runner: HostRunner, provider: HostProvider) -> None:
    pb = {"playbooks": ["playbooks/base.yml"]}
    _generate(provider, host("a", ansible=pb), host("b", ansible=pb))
    with patch(PATCH_RUN, return_value=MagicMock(returncode=1)) as run:
        result = runner.apply(provider)
    assert run.call_count == 1
    assert result["success"] is False


def test_missing_ansible_playbook(runner: HostRunner, provider: HostProvider) -> None:
    _generate(provider, host("a"))
    with patch("shutil.which", return_value=None):
        result = runner.apply(provider)
    assert result["success"] is False
    assert "not found" in result["error"]


def test_ansible_vanishing_between_check_and_run(
    runner: HostRunner, provider: HostProvider
) -> None:
    _generate(provider, host("a", ansible={"playbooks": ["playbooks/base.yml"]}))
    with patch(PATCH_RUN, side_effect=FileNotFoundError):
        result = runner.apply(provider)
    assert result["success"] is False


def test_destroy_reports_delete_outcomes_and_never_runs_anything(
    runner: HostRunner, provider: HostProvider
) -> None:
    with patch(PATCH_RUN) as run, patch.object(subprocess, "Popen") as popen:
        result = runner.destroy(provider, resource_names=["a", "b"], target_resources=None)
    run.assert_not_called()
    popen.assert_not_called()
    assert result["resources_destroyed"] == 2
    assert [(o.address, o.action) for o in result["resource_outcomes"]] == [
        ("host.a", "delete"),
        ("host.b", "delete"),
    ]


def test_destroy_prefers_targets(runner: HostRunner, provider: HostProvider) -> None:
    result = runner.destroy(provider, resource_names=["a", "b"], target_resources=["b"])
    assert [o.resource_name for o in result["resource_outcomes"]] == ["b"]


def test_apply_fails_when_host_was_never_generated(
    runner: HostRunner, provider: HostProvider
) -> None:
    """A host with no generated run must fail apply, not report success (#1411)."""
    with patch(PATCH_RUN) as run:
        result = runner.apply(provider, resource_names=["vps-01"])
    assert result["success"] is False
    assert "vps-01" in result["error"]
    run.assert_not_called()


OUTPUT_VALUE = "sentinel-output-value-1817"  # pragma: allowlist secret
_OUT_REF = "outputs.storage.db_password"
_PATCH_OUTPUTS = "infrafoundry.providers.host.resolve_output_values"


def _vars_host(**extra: Any) -> ResourceConfig:
    ansible = {"playbooks": ["playbooks/base.yml"], "vars": {"db_password": _OUT_REF, "port": 1}}
    return host("a", ansible=ansible, **extra)


def _vars_patches() -> Any:
    from contextlib import ExitStack

    stack = ExitStack()
    stack.enter_context(patch.object(HostProvider, "_iac_binary", return_value="tf"))
    stack.enter_context(patch(_PATCH_OUTPUTS, return_value={_OUT_REF: OUTPUT_VALUE}))
    return stack


def test_vars_file_is_passed_to_host_playbook_only(
    runner: HostRunner, provider: HostProvider
) -> None:
    _generate(provider, _vars_host(tailscale=tailscale_block()))
    env = make_env({"tailscale": {"oauth_client_secret": SECRET_VALUE}})
    seen: list[dict[str, Any]] = []

    def fake_run(argv: list[str], **kwargs: Any) -> MagicMock:
        if "-e" in argv:
            path = Path(argv[argv.index("-e") + 1].removeprefix("@"))
            seen.append(json.loads(path.read_text(encoding="utf-8")))
            seen.append({"mode": stat.S_IMODE(path.stat().st_mode)})
        return _ok()

    with (
        _vars_patches(),
        patch.object(HostProvider, "_load_environment_config", return_value=env),
        patch(PATCH_RUN, side_effect=fake_run) as run,
    ):
        result = runner.apply(provider)
    assert result["success"]
    enrollment, own = run.call_args_list
    assert "-e" not in enrollment.args[0]
    argv = own.args[0]
    assert argv[-1].endswith("base.yml")
    assert seen[0] == {"db_password": OUTPUT_VALUE, "port": 1}
    assert OUTPUT_VALUE not in " ".join(argv)


def test_vars_file_is_not_passed_to_the_routes_playbook(
    runner: HostRunner, provider: HostProvider
) -> None:
    _generate(
        provider, _vars_host(routes=[{"destination": "192.0.2.0/24", "gateway": "198.51.100.1"}])
    )
    with _vars_patches(), patch(PATCH_RUN, return_value=_ok()) as run:
        result = runner.apply(provider)
    assert result["success"]
    routes, own = run.call_args_list
    assert routes.args[0][-1].endswith("routes.yml")
    assert "-e" not in routes.args[0]
    assert "-e" in own.args[0]
    assert own.args[0][-1].endswith("base.yml")


def test_routes_playbook_runs_first(runner: HostRunner, provider: HostProvider) -> None:
    _generate(
        provider,
        host(
            "a",
            routes=[{"destination": "192.0.2.0/24", "gateway": "198.51.100.1"}],
            tailscale=tailscale_block(),
            ansible={"playbooks": ["playbooks/base.yml"]},
        ),
    )
    env = make_env({"tailscale": {"oauth_client_secret": SECRET_VALUE}})
    with (
        patch.object(HostProvider, "_load_environment_config", return_value=env),
        patch(PATCH_RUN, return_value=_ok()) as run,
    ):
        result = runner.apply(provider)
    assert result["success"]
    names = [Path(c.args[0][-1]).name for c in run.call_args_list]
    assert names == ["routes.yml", "tailscale.yml", "base.yml"]


@pytest.mark.skipif(sys.platform == "win32", reason="file mode bits are POSIX-only")
def test_vars_file_is_mode_0600(runner: HostRunner, provider: HostProvider) -> None:
    _generate(provider, _vars_host())
    modes: list[int] = []

    def fake_run(argv: list[str], **kwargs: Any) -> MagicMock:
        path = Path(argv[argv.index("-e") + 1].removeprefix("@"))
        modes.append(stat.S_IMODE(path.stat().st_mode))
        return _ok()

    with _vars_patches(), patch(PATCH_RUN, side_effect=fake_run):
        runner.apply(provider)
    assert modes == [0o600]


@pytest.mark.parametrize("returncode", [0, 2])
def test_vars_file_is_removed_after_the_runs(
    runner: HostRunner, provider: HostProvider, returncode: int
) -> None:
    _generate(provider, _vars_host())
    paths: list[Path] = []

    def fake_run(argv: list[str], **kwargs: Any) -> MagicMock:
        paths.append(Path(argv[argv.index("-e") + 1].removeprefix("@")))
        return MagicMock(returncode=returncode)

    with _vars_patches(), patch(PATCH_RUN, side_effect=fake_run):
        runner.apply(provider)
    assert paths
    assert not paths[0].exists()
    assert not paths[0].parent.exists()


def test_unresolved_output_fails_without_running_ansible(
    runner: HostRunner, provider: HostProvider
) -> None:
    _generate(provider, _vars_host())
    err = OutputReferenceError(f"Cannot resolve '{_OUT_REF}': storage has no output")
    with (
        patch.object(HostProvider, "_iac_binary", return_value="tf"),
        patch(_PATCH_OUTPUTS, side_effect=err),
        patch(PATCH_RUN) as run,
    ):
        result = runner.apply(provider)
    run.assert_not_called()
    assert result["success"] is False
    assert _OUT_REF in result["error"]


def test_no_value_in_output_errors_or_logs(
    runner: HostRunner,
    provider: HostProvider,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _generate(provider, _vars_host())
    with (
        caplog.at_level(logging.DEBUG),
        _vars_patches(),
        patch(PATCH_RUN, return_value=MagicMock(returncode=2)),
    ):
        result = runner.apply(provider)
    assert OUTPUT_VALUE not in result["error"]
    assert OUTPUT_VALUE not in caplog.text
    assert OUTPUT_VALUE not in capsys.readouterr().out


def test_plan_resolves_leniently_and_never_runs_ansible(
    runner: HostRunner, provider: HostProvider
) -> None:
    _generate(provider, _vars_host())
    with (
        patch.object(HostProvider, "_iac_binary", return_value="tf"),
        patch(_PATCH_OUTPUTS, return_value={_OUT_REF: "x"}) as outputs,
        patch(PATCH_RUN) as run,
    ):
        result = runner.plan(provider)
    run.assert_not_called()
    assert outputs.call_args.kwargs["strict"] is False
    assert result["has_changes"] is True


def test_hosts_without_vars_get_no_extra_vars_argument(
    runner: HostRunner, provider: HostProvider
) -> None:
    _generate(provider, host("a", ansible={"playbooks": ["playbooks/base.yml"]}))
    with patch(PATCH_RUN, return_value=_ok()) as run, patch(_PATCH_OUTPUTS) as outputs:
        runner.apply(provider)
    assert "-e" not in run.call_args.args[0]
    outputs.assert_not_called()
