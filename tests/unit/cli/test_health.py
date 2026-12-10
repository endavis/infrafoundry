"""The ``foundry health check`` and ``health status`` commands (#1755). No network."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner, Result

from infrafoundry.cli.main import main
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.health.store import HealthStore
from infrafoundry.core.health.types import CheckResult, HealthContext, HealthStatus
from infrafoundry.core.state import StateManager
from infrafoundry.core.validation import ValidationLevel, ValidationReport

SENTINEL = "sentinel-secret-value-123"


class _Provider:
    """A provider whose connectivity hook passes or fails with a fixed message."""

    def __init__(self, failure: str | None = None) -> None:
        self._failure = failure

    def validate_connectivity(self, env_config: Any, report: ValidationReport) -> None:
        if self._failure is None:
            report.add_check("c", True, "ok", ValidationLevel.INFO)
        else:
            report.add_check("c", False, self._failure, ValidationLevel.ERROR)


@pytest.fixture
def state(tmp_path: Path) -> Iterator[StateManager]:
    mgr = StateManager(f"sqlite:///{tmp_path / 'state.db'}")
    mgr.initialize()
    yield mgr
    mgr.cleanup()


@pytest.fixture
def orchestrator(state: StateManager) -> Iterator[MagicMock]:
    with patch("infrafoundry.cli.main._get_orchestrator") as get_orchestrator:
        orch = get_orchestrator.return_value
        orch.state_manager = state
        yield orch


def _context(**providers: _Provider) -> HealthContext:
    return HealthContext("prod", object(), {pid: (p, []) for pid, p in providers.items()})


def _invoke(tmp_path: Path, *args: str) -> Result:
    with patch("infrafoundry.cli.main._load_env_credentials"):
        return CliRunner().invoke(main, ["-c", str(tmp_path), "health", *args])


def test_group_and_command_help(tmp_path: Path) -> None:
    for args in (["--help"], ["-h"], ["check", "--help"], ["status", "-h"]):
        result = _invoke(tmp_path, *args)
        assert result.exit_code == 0, result.output
    assert "check" in _invoke(tmp_path, "--help").output
    assert "status" in _invoke(tmp_path, "-h").output


def test_check_exits_zero_and_persists(orchestrator: MagicMock, tmp_path: Path) -> None:
    orchestrator.health_context.return_value = _context(**{"fw-prod": _Provider()})

    result = _invoke(tmp_path, "check", "--env", "prod")

    assert result.exit_code == 0, result.output
    assert "fw-prod" in result.output
    status = _invoke(tmp_path, "status", "--env", "prod", "--json")
    rows = json.loads(status.output)["results"]
    assert [(r["provider"], r["status"]) for r in rows] == [("fw-prod", "ok")]


def test_check_exits_one_on_failure_and_json_is_scrubbed(
    orchestrator: MagicMock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FW_API_TOKEN", SENTINEL)
    orchestrator.health_context.return_value = _context(
        **{"fw-prod": _Provider(f"401 Unauthorized for {SENTINEL}")}
    )

    result = _invoke(tmp_path, "check", "--env", "prod", "--json")

    assert result.exit_code == 1
    assert SENTINEL not in result.output
    data = json.loads(result.output)
    assert data["failed"] is True
    assert data["results"][0]["status"] == "auth_failed"
    stored = _invoke(tmp_path, "status", "--env", "prod", "--json")
    assert SENTINEL not in stored.output


def test_check_rejects_unknown_check(orchestrator: MagicMock, tmp_path: Path) -> None:
    result = _invoke(tmp_path, "check", "--env", "prod", "--checks", "nope")

    assert result.exit_code == 2
    assert "nope" in result.output
    orchestrator.health_context.assert_not_called()


def test_check_accepts_named_check(orchestrator: MagicMock, tmp_path: Path) -> None:
    orchestrator.health_context.return_value = _context(**{"fw-prod": _Provider()})

    result = _invoke(tmp_path, "check", "--env", "prod", "--checks", "connectivity")

    assert result.exit_code == 0, result.output


def test_status_with_nothing_recorded(orchestrator: MagicMock, tmp_path: Path) -> None:
    result = _invoke(tmp_path, "status", "--env", "prod")

    assert result.exit_code == 0
    assert "No health results recorded" in result.output


def test_status_latest_vs_history(orchestrator: MagicMock, tmp_path: Path) -> None:
    orchestrator.health_context.return_value = _context(**{"fw-prod": _Provider()})
    _invoke(tmp_path, "check", "--env", "prod")
    _invoke(tmp_path, "check", "--env", "prod")

    latest = json.loads(_invoke(tmp_path, "status", "--env", "prod", "--json").output)
    history = json.loads(
        _invoke(tmp_path, "status", "--env", "prod", "--history", "5", "--json").output
    )

    assert len(latest["results"]) == 1
    assert len(history["results"]) == 2
    text = _invoke(tmp_path, "status", "--env", "prod", "--history", "5")
    assert text.exit_code == 0
    assert "fw-prod" in text.output


def test_status_rejects_zero_history(orchestrator: MagicMock, tmp_path: Path) -> None:
    result = _invoke(tmp_path, "status", "--env", "prod", "--history", "0")

    assert result.exit_code == 2


# -- scheduling, notifications, mutes and the unattended preflight (#1756) ----------------------

_CHECK = "infrafoundry.cli.commands.health.check"


def _health_context(settings: dict[str, Any], **providers: _Provider) -> HealthContext:
    env_config = EnvironmentConfig.model_validate({"name": "prod", "health": settings})
    return HealthContext("prod", env_config, {pid: (p, []) for pid, p in providers.items()})


def _flap(orchestrator: MagicMock, tmp_path: Path, settings: dict[str, Any], *args: str) -> Result:
    """Record an ok run, then run again with the provider offline and return the second."""
    orchestrator.health_context.return_value = _health_context(settings, **{"fw-prod": _Provider()})
    first = _invoke(tmp_path, "check", "--env", "prod")
    assert first.exit_code == 0, first.output
    orchestrator.health_context.return_value = _health_context(
        settings, **{"fw-prod": _Provider("connection timed out")}
    )
    return _invoke(tmp_path, "check", "--env", "prod", *args)


_NOTIFY = {"notify": [{"name": "ops", "type": "ntfy", "url": "https://ntfy.example.com/t"}]}


def test_transition_is_sent_and_reported(orchestrator: MagicMock, tmp_path: Path) -> None:
    with patch(f"{_CHECK}.send_transitions", return_value=[]) as send:
        result = _flap(orchestrator, tmp_path, _NOTIFY, "--json")

    assert result.exit_code == 1
    data = json.loads(result.output)
    assert [(t["old_status"], t["new_status"], t["muted"]) for t in data["transitions"]] == [
        ("ok", "offline", False)
    ]
    assert data["notify_errors"] == []
    (_, sent), _ = send.call_args
    assert [t.new_status for t in sent] == ["offline"]


def test_no_transition_when_the_status_is_unchanged(
    orchestrator: MagicMock, tmp_path: Path
) -> None:
    orchestrator.health_context.return_value = _health_context(
        _NOTIFY, **{"fw-prod": _Provider("connection timed out")}
    )
    _invoke(tmp_path, "check", "--env", "prod")
    with patch(f"{_CHECK}.send_transitions", return_value=[]) as send:
        result = _invoke(tmp_path, "check", "--env", "prod", "--json")

    assert json.loads(result.output)["transitions"] == []
    assert send.call_args.args[1] == []


def test_muted_transition_is_recorded_and_printed_but_not_sent(
    orchestrator: MagicMock, tmp_path: Path
) -> None:
    until = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    settings = {**_NOTIFY, "mute": [{"target": "fw-*", "until": until, "reason": "maintenance"}]}
    with patch(f"{_CHECK}.send_transitions", return_value=[]) as send:
        result = _flap(orchestrator, tmp_path, settings)

    assert "muted" in result.output
    assert send.call_args.args[1] == []
    status = json.loads(_invoke(tmp_path, "status", "--env", "prod", "--json").output)
    assert status["results"][0]["status"] == "offline"


def test_delivery_error_fails_the_run(orchestrator: MagicMock, tmp_path: Path) -> None:
    orchestrator.health_context.return_value = _health_context(_NOTIFY, **{"fw-prod": _Provider()})
    _invoke(tmp_path, "check", "--env", "prod")
    orchestrator.health_context.return_value = _health_context(_NOTIFY, **{"fw-prod": _Provider()})
    # A recovery from a stored failure whose delivery fails still exits 1.
    HealthStore(orchestrator.state_manager.SessionLocal).record(
        "seed",
        "prod",
        [CheckResult("connectivity", "fw-prod", HealthStatus.OFFLINE)],
        datetime.now(UTC) + timedelta(seconds=1),
    )
    with patch(f"{_CHECK}.send_transitions", return_value=["ops (https://ntfy.example.com): boom"]):
        result = _invoke(tmp_path, "check", "--env", "prod", "--json")

    assert result.exit_code == 1
    assert json.loads(result.output)["notify_errors"] == ["ops (https://ntfy.example.com): boom"]


def test_unresolvable_notifier_fails_before_any_check(
    orchestrator: MagicMock, tmp_path: Path
) -> None:
    settings = {"notify": [{"name": "ops", "type": "ntfy", "url": "secret://sops/health/missing"}]}
    orchestrator.health_context.return_value = _health_context(settings, **{"fw-prod": _Provider()})

    result = _invoke(tmp_path, "check", "--env", "prod")

    assert result.exit_code == 1
    assert "secret://sops/health/missing" in result.output
    assert _invoke(tmp_path, "status", "--env", "prod").output.count("fw-prod") == 0


def test_unknown_scheduled_check_is_an_error(orchestrator: MagicMock, tmp_path: Path) -> None:
    settings = {"checks": {"nope": {"interval": "5m"}}}
    orchestrator.health_context.return_value = _health_context(settings, **{"fw-prod": _Provider()})

    result = _invoke(tmp_path, "check", "--env", "prod")

    assert result.exit_code == 2
    assert "nope" in result.output


def test_due_only_runs_a_check_that_never_ran_then_skips_it(
    orchestrator: MagicMock, tmp_path: Path
) -> None:
    settings = {"checks": {"connectivity": {"interval": "1h"}}}
    orchestrator.health_context.return_value = _health_context(settings, **{"fw-prod": _Provider()})

    first = _invoke(tmp_path, "check", "--env", "prod", "--due-only")
    second = _invoke(tmp_path, "check", "--env", "prod", "--due-only")

    assert first.exit_code == 0
    assert "No check is due" not in first.output
    assert second.exit_code == 0
    assert "No check is due" in second.output
    history = json.loads(
        _invoke(tmp_path, "status", "--env", "prod", "--history", "10", "--json").output
    )
    assert len(history["results"]) == 1


def test_due_only_with_nothing_due_records_nothing_in_json(
    orchestrator: MagicMock, tmp_path: Path
) -> None:
    settings = {"checks": {"connectivity": {"interval": "1h"}}}
    orchestrator.health_context.return_value = _health_context(settings, **{"fw-prod": _Provider()})
    _invoke(tmp_path, "check", "--env", "prod")

    result = _invoke(tmp_path, "check", "--env", "prod", "--due-only", "--json")

    assert result.exit_code == 0
    assert json.loads(result.output)["results"] == []


def test_without_due_only_the_interval_is_ignored(orchestrator: MagicMock, tmp_path: Path) -> None:
    settings = {"checks": {"connectivity": {"interval": "1h"}}}
    orchestrator.health_context.return_value = _health_context(settings, **{"fw-prod": _Provider()})
    _invoke(tmp_path, "check", "--env", "prod")
    _invoke(tmp_path, "check", "--env", "prod")

    history = json.loads(
        _invoke(tmp_path, "status", "--env", "prod", "--history", "10", "--json").output
    )
    assert len(history["results"]) == 2


def test_unattended_without_an_age_key_fails_before_loading_anything(
    orchestrator: MagicMock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_dir = tmp_path / "envs" / "prod"
    env_dir.mkdir(parents=True)
    (env_dir / "secrets.yaml").write_text(
        "a: ENC[AES256_GCM,data:xx]\nsops:\n  version: 3.9\n", encoding="utf-8"
    )
    home = tmp_path / "home"
    home.mkdir()
    for var in ("SOPS_AGE_KEY_FILE", "SOPS_AGE_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "xdg"))

    with patch("infrafoundry.cli.main._load_env_credentials") as load:
        result = CliRunner().invoke(
            main, ["-c", str(tmp_path), "health", "check", "--env", "prod", "--unattended"]
        )

    assert result.exit_code == 1
    assert "Unattended run cannot continue" in result.output
    assert "never prompts" in result.output
    load.assert_not_called()
    orchestrator.health_context.assert_not_called()


def test_unattended_passes_when_nothing_needs_a_person(
    orchestrator: MagicMock, tmp_path: Path
) -> None:
    orchestrator.health_context.return_value = _health_context({}, **{"fw-prod": _Provider()})

    result = _invoke(tmp_path, "check", "--env", "prod", "--unattended")

    assert result.exit_code == 0, result.output


def test_unattended_backend_problem_stops_before_the_engine(
    orchestrator: MagicMock, tmp_path: Path
) -> None:
    orchestrator.health_context.return_value = _health_context({}, **{"fw-prod": _Provider()})
    with patch(
        f"{_CHECK}.backend_problems", return_value=["the Bitwarden CLI (bw) is not on PATH"]
    ):
        result = _invoke(tmp_path, "check", "--env", "prod", "--unattended")

    assert result.exit_code == 1
    assert "bw" in result.output
    assert _invoke(tmp_path, "status", "--env", "prod").output.count("fw-prod") == 0


def _sops_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_dir = tmp_path / "envs" / "prod"
    env_dir.mkdir(parents=True)
    (env_dir / "secrets.yaml").write_text(
        "a: ENC[AES256_GCM,data:xx]\nsops:\n  version: 3.9\n", encoding="utf-8"
    )
    home = tmp_path / "home"
    home.mkdir()
    for var in ("SOPS_AGE_KEY_FILE", "SOPS_AGE_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "xdg"))


def test_unattended_preflight_runs_before_the_state_manager_is_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The state password can come from SOPS, so building the orchestrator decrypts."""
    _sops_env(tmp_path, monkeypatch)
    protected = tmp_path / "protected.key"
    protected.write_text("age-encryption.org/v1\n-> scrypt\n", encoding="utf-8")
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(protected))

    with (
        patch("infrafoundry.cli.main._load_env_credentials") as load,
        patch(
            "infrafoundry.cli.main._get_orchestrator",
            side_effect=AssertionError("the state manager was built before the preflight"),
        ) as get_orchestrator,
    ):
        result = CliRunner().invoke(
            main, ["-c", str(tmp_path), "health", "check", "--env", "prod", "--unattended"]
        )

    assert result.exit_code == 1, result.output
    assert "Unattended run cannot continue" in result.output
    assert "interactive" in result.output
    get_orchestrator.assert_not_called()
    load.assert_not_called()


def test_credentials_load_before_the_orchestrator_is_built(
    tmp_path: Path, orchestrator: MagicMock
) -> None:
    order: list[str] = []

    def fake_load(*_a: Any, **_k: Any) -> None:
        order.append("credentials")

    def fake_get(*_a: Any, **_k: Any) -> MagicMock:
        order.append("orchestrator")
        return orchestrator

    orchestrator.health_context.return_value = _context(**{"fw-prod": _Provider()})
    with (
        patch(
            "infrafoundry.cli.main._load_env_credentials",
            side_effect=fake_load,
        ),
        patch(
            "infrafoundry.cli.main._get_orchestrator",
            side_effect=fake_get,
        ),
    ):
        result = CliRunner().invoke(main, ["-c", str(tmp_path), "health", "check", "--env", "prod"])

    assert result.exit_code == 0, result.output
    assert order == ["credentials", "orchestrator"]
