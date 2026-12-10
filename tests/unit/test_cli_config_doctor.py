"""Unit tests for the config doctor command."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from click.testing import CliRunner, Result

from infrafoundry.cli.commands.config.doctor import _check_sops_keys
from infrafoundry.cli.commands.doctor_utils import CheckResult
from infrafoundry.cli.main import main

# Patch targets (on the config/doctor module namespace)
_STATE_BACKEND = "infrafoundry.cli.commands.config.doctor._check_state_backend"
_SOPS_KEYS = "infrafoundry.cli.commands.config.doctor._check_sops_keys"
_CONSISTENCY = "infrafoundry.cli.commands.config.doctor._check_consistency"
_BLUEPRINTS = "infrafoundry.cli.commands.config.doctor._check_blueprints"
_STATE_DB_ENVS = "infrafoundry.cli.commands.config.doctor._get_state_db_environments"


@pytest.fixture
def cli_runner() -> CliRunner:
    """Fixture for invoking CLI commands."""
    return CliRunner()


@pytest.fixture
def temp_config_dir(tmp_path: Path) -> Path:
    """Create a temporary config directory with two environments."""
    config_dir = tmp_path / "config"
    envs_dir = config_dir / "envs"

    for env_name in ("dev", "prod"):
        env_dir = envs_dir / env_name
        env_dir.mkdir(parents=True)
        settings = {
            "name": env_name,
            "description": f"{env_name} environment",
            "providers": ["proxmox"],
        }
        (env_dir / "settings.yaml").write_text(yaml.safe_dump(settings))

    return config_dir


def _ok(name: str, message: str = "OK") -> CheckResult:
    """Build a mock CheckResult with ok status."""
    from infrafoundry.cli.commands.doctor_utils import CheckResult

    return CheckResult(name=name, status="ok", message=message)


def _error(name: str, message: str = "Failed") -> CheckResult:
    """Build a mock CheckResult with error status."""
    from infrafoundry.cli.commands.doctor_utils import CheckResult

    return CheckResult(name=name, status="error", message=message, suggestion="Fix it")


def _warning(name: str, message: str = "Warn") -> CheckResult:
    """Build a mock CheckResult with warning status."""
    from infrafoundry.cli.commands.doctor_utils import CheckResult

    return CheckResult(name=name, status="warning", message=message)


@pytest.mark.unit
class TestConfigDoctorHelp:
    """Tests for config doctor --help."""

    def test_help(self, cli_runner: CliRunner) -> None:
        """--help exits 0 and shows usage."""
        result = cli_runner.invoke(main, ["config", "doctor", "--help"])
        assert result.exit_code == 0
        assert "configuration repository health" in result.output.lower()

    def test_config_no_check_command(self, cli_runner: CliRunner) -> None:
        """config check is no longer available."""
        result = cli_runner.invoke(main, ["config", "check"])
        assert result.exit_code != 0

    def test_config_no_validate_command(self, cli_runner: CliRunner) -> None:
        """config validate is no longer available."""
        result = cli_runner.invoke(main, ["config", "validate"])
        assert result.exit_code != 0


@pytest.mark.unit
class TestConfigDoctorAllPass:
    """Tests when all checks pass."""

    def test_all_pass_exit_zero(self, cli_runner: CliRunner, temp_config_dir: Path) -> None:
        """All checks passing results in exit code 0."""
        with (
            patch(_STATE_BACKEND, return_value=_ok("State Backend")),
            patch(_SOPS_KEYS, return_value=_ok("SOPS/Age Keys")),
            patch(_CONSISTENCY, return_value=_ok("State Consistency")),
            patch(_BLUEPRINTS, return_value=_ok("Blueprints")),
        ):
            result = cli_runner.invoke(main, ["-c", str(temp_config_dir), "config", "doctor"])
            assert result.exit_code == 0
            assert "All checks passed" in result.output


@pytest.mark.unit
class TestConfigDoctorConfigRepoMissing:
    """Tests when config repo is missing."""

    def test_no_config_repo_warning(
        self, cli_runner: CliRunner, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Missing config repo shows warning in output."""
        monkeypatch.delenv("INFRAFOUNDRY_CONFIG_REPO", raising=False)
        with (
            patch(_STATE_BACKEND, return_value=_ok("State Backend")),
            patch(_SOPS_KEYS, return_value=_ok("SOPS/Age Keys")),
            patch(_CONSISTENCY, return_value=_ok("State Consistency")),
            patch(_BLUEPRINTS, return_value=_ok("Blueprints")),
        ):
            result = cli_runner.invoke(main, ["config", "doctor"])
            assert result.exit_code == 0
            assert "Not configured" in result.output or "WARN" in result.output


@pytest.mark.unit
class TestConfigDoctorConsistencyError:
    """Tests when state/filesystem consistency fails."""

    def test_consistency_error_exit_one(self, cli_runner: CliRunner, temp_config_dir: Path) -> None:
        """Consistency error results in exit code 1."""
        with (
            patch(_STATE_BACKEND, return_value=_ok("State Backend")),
            patch(_SOPS_KEYS, return_value=_ok("SOPS/Age Keys")),
            patch(
                _CONSISTENCY,
                return_value=_error("State Consistency", "Mismatch found"),
            ),
            patch(_BLUEPRINTS, return_value=_ok("Blueprints")),
        ):
            result = cli_runner.invoke(main, ["-c", str(temp_config_dir), "config", "doctor"])
            assert result.exit_code == 1
            assert "FAIL" in result.output


@pytest.mark.unit
class TestConfigDoctorBlueprintError:
    """Tests when blueprint validation fails."""

    def test_blueprint_error_exit_one(self, cli_runner: CliRunner, temp_config_dir: Path) -> None:
        """Blueprint validation errors result in exit code 1."""
        with (
            patch(_STATE_BACKEND, return_value=_ok("State Backend")),
            patch(_SOPS_KEYS, return_value=_ok("SOPS/Age Keys")),
            patch(_CONSISTENCY, return_value=_ok("State Consistency")),
            patch(
                _BLUEPRINTS,
                return_value=_error("Blueprints", "2 error(s)"),
            ),
        ):
            result = cli_runner.invoke(main, ["-c", str(temp_config_dir), "config", "doctor"])
            assert result.exit_code == 1
            assert "FAIL" in result.output


@pytest.mark.unit
class TestConfigDoctorSopsWarning:
    """Tests when SOPS keys are missing."""

    def test_sops_warning(self, cli_runner: CliRunner, temp_config_dir: Path) -> None:
        """Missing SOPS keys show warning but exit 0."""
        with (
            patch(_STATE_BACKEND, return_value=_ok("State Backend")),
            patch(
                _SOPS_KEYS,
                return_value=_warning("SOPS/Age Keys", "Not found"),
            ),
            patch(_CONSISTENCY, return_value=_ok("State Consistency")),
            patch(_BLUEPRINTS, return_value=_ok("Blueprints")),
        ):
            result = cli_runner.invoke(main, ["-c", str(temp_config_dir), "config", "doctor"])
            assert result.exit_code == 0
            assert "WARN" in result.output


@pytest.mark.unit
class TestConfigDoctorDeep:
    """Tests for --deep flag."""

    def test_deep_flag_accepted(self, cli_runner: CliRunner, temp_config_dir: Path) -> None:
        """--deep flag is accepted without error."""
        with (
            patch(_STATE_BACKEND, return_value=_ok("State Backend")),
            patch(_SOPS_KEYS, return_value=_ok("SOPS/Age Keys")),
            patch(
                _CONSISTENCY,
                return_value=_ok(
                    "State Consistency",
                    "All environments consistent (resource counts: dev: 5, prod: 12)",
                ),
            ),
            patch(_BLUEPRINTS, return_value=_ok("Blueprints")),
        ):
            result = cli_runner.invoke(
                main,
                ["-c", str(temp_config_dir), "config", "doctor", "--deep"],
            )
            assert result.exit_code == 0


@pytest.mark.unit
class TestConfigDoctorJsonFormat:
    """Tests for --format json output."""

    def test_json_output_structure(self, cli_runner: CliRunner, temp_config_dir: Path) -> None:
        """JSON output has expected structure."""
        with (
            patch(_STATE_BACKEND, return_value=_ok("State Backend")),
            patch(_SOPS_KEYS, return_value=_ok("SOPS/Age Keys")),
            patch(_CONSISTENCY, return_value=_ok("State Consistency")),
            patch(_BLUEPRINTS, return_value=_ok("Blueprints")),
        ):
            result = cli_runner.invoke(
                main,
                [
                    "-c",
                    str(temp_config_dir),
                    "config",
                    "doctor",
                    "--format",
                    "json",
                ],
            )
            assert result.exit_code == 0
            data = json.loads(result.output)
            assert "checks" in data
            assert "summary" in data
            # Six repository-wide checks plus one requirements check per environment (#1046).
            assert data["summary"]["total"] == 6 + 2
            check_names = {c["name"] for c in data["checks"]}
            assert "Config Repository" in check_names
            assert "Blueprints" in check_names


@pytest.mark.unit
class TestConfigDoctorStateDbUnavailable:
    """Tests when state database is unavailable."""

    def test_state_db_unavailable_graceful(
        self, cli_runner: CliRunner, temp_config_dir: Path
    ) -> None:
        """State DB unavailable produces warning, not crash."""
        with (
            patch(
                _STATE_BACKEND,
                return_value=_warning("State Backend", "Not initialized"),
            ),
            patch(_SOPS_KEYS, return_value=_ok("SOPS/Age Keys")),
            patch(
                _CONSISTENCY,
                return_value=_warning(
                    "State Consistency",
                    "State database unavailable",
                ),
            ),
            patch(_BLUEPRINTS, return_value=_ok("Blueprints")),
        ):
            result = cli_runner.invoke(main, ["-c", str(temp_config_dir), "config", "doctor"])
            assert result.exit_code == 0
            assert "WARN" in result.output


def _validation(*provs: tuple[str, list[str], list[str]]) -> object:
    """Build a BlueprintValidationResult from (provider, errors, warnings) tuples."""
    from infrafoundry.core.config.blueprint_validator import (
        BlueprintValidationResult,
        ProviderValidationResult,
    )

    return BlueprintValidationResult(
        blueprint_name="bp",
        is_multi_provider=len(provs) > 1,
        providers=[
            ProviderValidationResult(provider=p, errors=errs, warnings=warns)
            for p, errs, warns in provs
        ],
    )


@pytest.mark.unit
class TestCheckBlueprintsDetails:
    """``_check_blueprints`` reports the text of every warning and error (#1200)."""

    def _run(self, results: dict[str, object]) -> CheckResult:
        from infrafoundry.cli.commands.config.doctor import _check_blueprints

        with (
            patch("infrafoundry.core.config.blueprint_resolver.BlueprintResolver") as resolver_cls,
            patch(
                "infrafoundry.core.config.blueprint_validator.BlueprintValidator"
            ) as validator_cls,
        ):
            resolver_cls.return_value.list_blueprints.return_value = list(results)
            resolver_cls.return_value.resolve.side_effect = lambda n: n
            validator_cls.side_effect = lambda n: type(
                "V", (), {"validate": lambda self: results[n]}
            )()
            return _check_blueprints()

    def test_single_warning_shown_in_message(self) -> None:
        res = self._run({"k3s": _validation(("proxmox", [], ["Asymmetric variable: 'x'"]))})

        assert res.status == "warning"
        assert res.message == (
            "1 blueprint(s) checked, 1 warning(s): k3s/proxmox: Asymmetric variable: 'x'"
        )
        assert res.details == ["k3s/proxmox: Asymmetric variable: 'x'"]
        assert res.suggestion == ""

    def test_multiple_warnings_list_all_in_details(self) -> None:
        res = self._run(
            {
                "a": _validation(("oci", [], ["w1"])),
                "b": _validation(("proxmox", [], ["w2", "w3"])),
            }
        )

        assert res.status == "warning"
        assert res.message.endswith("3 warning(s): a/oci: w1 (+2 more)")
        assert res.details == ["a/oci: w1", "b/proxmox: w2", "b/proxmox: w3"]
        assert "--format json" in res.suggestion

    def test_errors_lead_and_warnings_follow_in_details(self) -> None:
        res = self._run({"a": _validation(("oci", ["e1"], ["w1"]))})

        assert res.status == "error"
        assert res.message == "1 blueprint(s) checked, 1 error(s), 1 warning(s): a/oci: e1"
        assert res.details == ["a/oci: e1", "a/oci: w1"]

    def test_clean_has_no_details(self) -> None:
        res = self._run({"a": _validation(("oci", [], []))})

        assert res.status == "ok"
        assert res.details == []

    def test_json_output_includes_details(
        self, cli_runner: CliRunner, temp_config_dir: Path
    ) -> None:
        warn = CheckResult(
            name="Blueprints", status="warning", message="1 warning(s)", details=["a/oci: w1"]
        )
        with (
            patch(_STATE_BACKEND, return_value=_ok("State Backend")),
            patch(_SOPS_KEYS, return_value=_ok("SOPS/Age Keys")),
            patch(_CONSISTENCY, return_value=_ok("State Consistency")),
            patch(_BLUEPRINTS, return_value=warn),
        ):
            result = cli_runner.invoke(
                main, ["-c", str(temp_config_dir), "config", "doctor", "--format", "json"]
            )

        checks = {c["name"]: c for c in json.loads(result.output)["checks"]}
        assert checks["Blueprints"]["details"] == ["a/oci: w1"]
        assert "details" not in checks["State Backend"]


@pytest.mark.unit
class TestConfigDoctorConfigEnvFile:
    """The infrafoundry.env check."""

    _KEY = "INFRAFOUNDRY_STATE_CONNECTION"

    def _run(
        self, cli_runner: CliRunner, config_dir: Path
    ) -> tuple[int, dict[str, dict[str, str]]]:
        with (
            patch(_STATE_BACKEND, return_value=_ok("State Backend")),
            patch(_SOPS_KEYS, return_value=_ok("SOPS/Age Keys")),
            patch(_CONSISTENCY, return_value=_ok("State Consistency")),
            patch(_BLUEPRINTS, return_value=_ok("Blueprints")),
        ):
            result = cli_runner.invoke(
                main, ["-c", str(config_dir), "config", "doctor", "--format", "json"]
            )
        checks = {c["name"]: c for c in json.loads(result.output)["checks"]}
        return result.exit_code, checks

    def test_ok_when_file_applied(
        self, cli_runner: CliRunner, temp_config_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv(self._KEY, raising=False)
        (temp_config_dir / "infrafoundry.env").write_text(f"{self._KEY}=sqlite:///x.db\n")
        code, checks = self._run(cli_runner, temp_config_dir)
        assert code == 0
        assert checks["Config Environment File"]["status"] == "ok"
        assert self._KEY in checks["Config Environment File"]["message"]

    def test_unknown_key_warns(
        self, cli_runner: CliRunner, temp_config_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("FOO_BAR", raising=False)
        (temp_config_dir / "infrafoundry.env").write_text("FOO_BAR=1\n")
        _, checks = self._run(cli_runner, temp_config_dir)
        check = checks["Config Environment File"]
        assert check["status"] == "warning"
        assert "FOO_BAR" in check["message"]

    def test_state_mismatch_warns_with_masked_password(
        self, cli_runner: CliRunner, temp_config_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(self._KEY, "sqlite:///other.db")
        (temp_config_dir / "infrafoundry.env").write_text(
            f"{self._KEY}=postgresql://user:hunter2@db.example.com/state\n"
        )
        _, checks = self._run(cli_runner, temp_config_dir)
        check = checks["Config Environment File"]
        assert check["status"] == "warning"
        assert "postgresql://user:***@db.example.com/state" in check["message"]
        assert "hunter2" not in check["message"]

    def test_absent_file_adds_no_check(self, cli_runner: CliRunner, temp_config_dir: Path) -> None:
        _, checks = self._run(cli_runner, temp_config_dir)
        assert "Config Environment File" not in checks


@pytest.fixture
def fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the home directory at an empty temp dir and clear SOPS_AGE_KEY_FILE."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", "")
    monkeypatch.delenv("SOPS_AGE_KEY_FILE")
    monkeypatch.delenv("INFRAFOUNDRY_CONFIG_REPO", raising=False)
    return home


@pytest.mark.unit
class TestCheckSopsKeys:
    """``_check_sops_keys`` reports the key in use and its source."""

    def test_env_var(
        self, fake_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        key = tmp_path / "custom.key"
        key.write_text("k")
        monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(key))
        result = _check_sops_keys()
        assert result.status == "ok"
        assert result.message == f"{key} (SOPS_AGE_KEY_FILE)"

    def test_config_repo_default(
        self, fake_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        key = tmp_path / "repo" / "secrets" / "age.key"
        key.parent.mkdir(parents=True)
        key.write_text("k")
        monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(key))
        result = _check_sops_keys(key)
        assert result.status == "ok"
        assert result.message == f"{key} (config repo default)"

    def test_missing_env_file_warns(
        self, fake_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(tmp_path / "missing.key"))
        result = _check_sops_keys()
        assert result.status == "warning"
        assert result.suggestion

    def test_sops_default(self, fake_home: Path) -> None:
        key = fake_home / ".config" / "sops" / "age" / "keys.txt"
        key.parent.mkdir(parents=True)
        key.write_text("k")
        result = _check_sops_keys()
        assert result.status == "ok"
        assert result.message == f"{key} (SOPS default)"

    def test_nothing_warns(self, fake_home: Path) -> None:
        result = _check_sops_keys()
        assert result.status == "warning"
        assert result.message == "Not found"
        assert result.suggestion
        assert "secrets/age.key" in result.suggestion

    def test_end_to_end_config_repo_default(
        self, fake_home: Path, cli_runner: CliRunner, temp_config_dir: Path
    ) -> None:
        key = temp_config_dir / "secrets" / "age.key"
        key.parent.mkdir()
        key.write_text("k")
        result = cli_runner.invoke(
            main, ["-c", str(temp_config_dir), "config", "doctor", "--format", "json"]
        )
        assert "config repo default" in result.output, result.output


_OLD_URI = "secret://env_secrets/app-db/password"


def _run_doctor(cli_runner: CliRunner, config_dir: Path, *extra: str) -> Result:
    with (
        patch(_STATE_BACKEND, return_value=_ok("State Backend")),
        patch(_SOPS_KEYS, return_value=_ok("SOPS/Age Keys")),
        patch(_CONSISTENCY, return_value=_ok("State Consistency")),
        patch(_BLUEPRINTS, return_value=_ok("Blueprints")),
    ):
        return cli_runner.invoke(main, ["-c", str(config_dir), "config", "doctor", *extra])


@pytest.mark.unit
class TestConfigDoctorDeprecatedSecretUris:
    """The deprecated ``secret://env_secrets/`` prefix is a warning, never an error (#1884)."""

    def test_warns_with_file_and_count_only(
        self, cli_runner: CliRunner, temp_config_dir: Path
    ) -> None:
        settings = temp_config_dir / "envs" / "dev" / "settings.yaml"
        settings.write_text(settings.read_text() + f"extra:\n  a: {_OLD_URI}\n  b: {_OLD_URI}\n")
        result = _run_doctor(cli_runner, temp_config_dir)
        assert result.exit_code == 0
        output = result.output
        assert "envs/dev/settings.yaml" in output
        assert "2" in output
        assert "app-db" not in output
        assert "secret://sops/" in output

    def test_json_includes_the_warning(self, cli_runner: CliRunner, temp_config_dir: Path) -> None:
        settings = temp_config_dir / "envs" / "dev" / "settings.yaml"
        settings.write_text(settings.read_text() + f"extra: {_OLD_URI}\n")
        result = _run_doctor(cli_runner, temp_config_dir, "--format", "json")
        assert result.exit_code == 0
        data = json.loads(result.output)
        rows = [c for c in data["checks"] if c["name"].startswith("Deprecated secret URI")]
        assert [c["status"] for c in rows] == ["warning"]
        assert "envs/dev/settings.yaml" in rows[0]["name"]
        assert data["summary"]["total"] == 6 + 2 + 1

    def test_encrypted_file_is_reported(self, cli_runner: CliRunner, temp_config_dir: Path) -> None:
        secrets = temp_config_dir / "envs" / "dev" / "secrets.yaml"
        secrets.write_text("sops: {}\nENC[AES256_GCM,data]\n")
        with patch(
            "infrafoundry.core.config.deprecated_secret_uris.load_yaml_with_sops",
            return_value={"x": _OLD_URI},
        ):
            result = _run_doctor(cli_runner, temp_config_dir)
        assert result.exit_code == 0
        assert "envs/dev/secrets.yaml" in result.output
        assert "app-db" not in result.output

    def test_clean_repo_adds_no_rows(self, cli_runner: CliRunner, temp_config_dir: Path) -> None:
        result = _run_doctor(cli_runner, temp_config_dir, "--format", "json")
        data = json.loads(result.output)
        assert data["summary"]["total"] == 6 + 2
        assert not [c for c in data["checks"] if c["name"].startswith("Deprecated")]


class TestDeprecatedNotificationsCheck:
    """``config doctor`` flags a ``notifications:`` block in settings.yaml (#1895)."""

    def test_block_gives_a_warning_pointing_to_health_notify(self, temp_config_dir: Path) -> None:
        from infrafoundry.cli.commands.config.doctor import _check_deprecated_notifications

        settings = temp_config_dir / "envs" / "dev" / "settings.yaml"
        settings.write_text(settings.read_text() + "notifications:\n  channels: []\n")
        (row,) = _check_deprecated_notifications(temp_config_dir)
        assert row.status == "warning"
        assert Path("envs", "dev", "settings.yaml").as_posix() in row.name
        assert "health.notify" in (row.suggestion or "")

    def test_clean_config_gives_no_rows(self, temp_config_dir: Path) -> None:
        from infrafoundry.cli.commands.config.doctor import _check_deprecated_notifications

        assert _check_deprecated_notifications(temp_config_dir) == []

    def test_unset_config_dir_gives_no_rows(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from infrafoundry.cli.commands.config.doctor import _check_deprecated_notifications

        monkeypatch.delenv("INFRAFOUNDRY_CONFIG_REPO", raising=False)
        assert _check_deprecated_notifications(None) == []
