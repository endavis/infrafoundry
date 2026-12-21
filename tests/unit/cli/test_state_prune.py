"""CLI tests for ``foundry state prune`` against the per-test isolated state DB."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from click.testing import CliRunner
from sqlalchemy import select

from infrafoundry.cli.main import main
from infrafoundry.core.audit import AuditLogger
from infrafoundry.core.state import StateManager
from infrafoundry.core.state.models import DeploymentStatus, HealthCheckResult, ResourceState

_SQLITE_PATH = "infrafoundry.cli.commands.state.prune.sqlite_db_path"


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    """Config repo whose only environment is ``live``."""
    (tmp_path / "config" / "envs" / "live").mkdir(parents=True)
    return tmp_path / "config"


@pytest.fixture
def backup_dir(tmp_path: Path) -> Path:
    return tmp_path / "backups"


@pytest.fixture
def manager() -> StateManager:
    """StateManager on the isolated default DB the CLI will also open."""
    mgr = StateManager()
    mgr.initialize()
    return mgr


def _seed(mgr: StateManager, env: str) -> None:
    dep_id = mgr.create_deployment(env, "apply")
    mgr.update_deployment_status(dep_id, DeploymentStatus.COMPLETED)
    mgr.track_resource(dep_id, env, "p", "vm", f"{env}-vm", ResourceState.ACTIVE)


def _seed_health(mgr: StateManager, env: str, providers: list[str]) -> None:
    with mgr.SessionLocal() as s:
        for provider in providers:
            s.add(
                HealthCheckResult(
                    run_id="r1",
                    environment=env,
                    check_name="connectivity",
                    provider=provider,
                    resource=None,
                    status="ok",
                    expected=False,
                    message="",
                )
            )
        s.commit()


def _health_providers(mgr: StateManager, env: str) -> list[str]:
    with mgr.SessionLocal() as s:
        return sorted(
            s.execute(
                select(HealthCheckResult.provider).where(HealthCheckResult.environment == env)
            ).scalars()
        )


def _run(config_dir: Path, *args: str, input: str | None = None):  # type: ignore[no-untyped-def]
    return CliRunner().invoke(main, ["-c", str(config_dir), "state", "prune", *args], input=input)


def _db_file(mgr: StateManager) -> Path:
    return Path(str(mgr.engine.url.database))


def test_dry_run_changes_nothing(manager: StateManager, config_dir: Path, backup_dir: Path) -> None:
    _seed(manager, "stale")

    result = _run(config_dir, "--env", "stale", "--dry-run", "--backup-dir", str(backup_dir))

    assert result.exit_code == 0, result.output
    assert "resources" in result.output
    assert manager.list_environments() == ["stale"]
    assert not backup_dir.exists()
    assert AuditLogger(session_factory=manager.SessionLocal).query(action="state_pruned") == []


def test_yes_prunes_backs_up_and_audits(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed(manager, "stale")
    _seed(manager, "keep")

    result = _run(config_dir, "--env", "stale", "--yes", "--backup-dir", str(backup_dir))

    assert result.exit_code == 0, result.output
    assert manager.list_environments() == ["keep"]
    backups = list(backup_dir.glob("infrafoundry_state_*.db"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as conn:
        envs = {r[0] for r in conn.execute("SELECT DISTINCT environment FROM resources")}
    assert envs == {"stale", "keep"}

    audit = AuditLogger(session_factory=manager.SessionLocal)
    entries = audit.query(action="state_pruned")
    assert len(entries) == 1
    assert entries[0].event_type == "state_pruned"
    assert entries[0].environment == "stale"
    assert entries[0].changes_summary is not None
    assert entries[0].request_metadata is not None
    assert entries[0].changes_summary["resources"] == 1
    assert entries[0].request_metadata["backup_path"] == str(backups[0])
    assert entries[0].request_metadata["force"] is False
    assert audit.verify_integrity(entries[0].id)


def test_pruned_environment_leaves_list_environments(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed(manager, "stale")
    _run(config_dir, "--env", "stale", "--yes", "--backup-dir", str(backup_dir))
    assert "stale" not in StateManager().list_environments()


def test_config_repo_environment_refused_without_force(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed(manager, "live")

    refused = _run(config_dir, "--env", "live", "--yes", "--backup-dir", str(backup_dir))
    assert refused.exit_code != 0
    assert "--force" in refused.output
    assert manager.list_environments() == ["live"]

    forced = _run(config_dir, "--env", "live", "--yes", "--force", "--backup-dir", str(backup_dir))
    assert forced.exit_code == 0, forced.output
    assert manager.list_environments() == []
    entry = AuditLogger(session_factory=manager.SessionLocal).query(action="state_pruned")[0]
    assert entry.request_metadata is not None
    assert entry.request_metadata["force"] is True


def test_declining_prompt_deletes_nothing(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed(manager, "stale")

    result = _run(config_dir, "--env", "stale", "--backup-dir", str(backup_dir), input="n\n")

    assert result.exit_code == 0
    assert "Prune cancelled" in result.output
    assert manager.list_environments() == ["stale"]
    assert not backup_dir.exists()


def test_empty_environment_is_nothing_to_prune(manager: StateManager, config_dir: Path) -> None:
    result = _run(config_dir, "--env", "ghost", "--yes")

    assert result.exit_code == 0
    assert "nothing to prune" in result.output.lower()


def test_active_lock_refuses_prune(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed(manager, "stale")
    manager.acquire_lock("stale", 3600, "someone")

    result = _run(config_dir, "--env", "stale", "--yes", "--backup-dir", str(backup_dir))

    assert result.exit_code != 0
    assert "infra unlock" in result.output
    assert manager.list_environments() == ["stale"]


def test_expired_lock_is_pruned(manager: StateManager, config_dir: Path, backup_dir: Path) -> None:
    _seed(manager, "stale")
    lock = manager.acquire_lock("stale", 3600, "someone")
    assert lock is not None
    manager.extend_lock("stale", "someone", datetime.now(UTC) - timedelta(minutes=1))

    result = _run(config_dir, "--env", "stale", "--yes", "--backup-dir", str(backup_dir))

    assert result.exit_code == 0, result.output
    assert manager.list_locks() == []


def test_backup_failure_aborts_prune(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed(manager, "stale")

    with patch(
        "infrafoundry.cli.commands.state.prune.copy_state_db", side_effect=OSError("disk full")
    ):
        result = _run(config_dir, "--env", "stale", "--yes", "--backup-dir", str(backup_dir))

    assert result.exit_code != 0
    assert "nothing was deleted" in result.output
    assert manager.list_environments() == ["stale"]


def test_no_backup_skips_copy(manager: StateManager, config_dir: Path, backup_dir: Path) -> None:
    _seed(manager, "stale")

    result = _run(
        config_dir, "--env", "stale", "--yes", "--no-backup", "--backup-dir", str(backup_dir)
    )

    assert result.exit_code == 0, result.output
    assert not backup_dir.exists()
    assert manager.list_environments() == []


def test_non_sqlite_refused_without_no_backup(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed(manager, "stale")

    with patch(_SQLITE_PATH, return_value=None):
        refused = _run(config_dir, "--env", "stale", "--yes")
        assert refused.exit_code != 0
        assert "pg_dump" in refused.output
        assert manager.list_environments() == ["stale"]

        allowed = _run(config_dir, "--env", "stale", "--yes", "--no-backup")
    assert allowed.exit_code == 0, allowed.output
    assert manager.list_environments() == []


def test_doctor_suggestion_names_prune(config_dir: Path) -> None:
    from infrafoundry.cli.commands.config.doctor import _check_consistency

    with patch(
        "infrafoundry.cli.commands.config.doctor._get_state_db_environments",
        return_value=(["stale"], {}, True),
    ):
        result = _check_consistency(config_dir, deep=False)

    assert result.suggestion is not None
    assert "foundry state prune --env stale" in result.suggestion


def test_copy_state_db_never_overwrites(tmp_path: Path) -> None:
    from infrafoundry.cli.commands.state.state import copy_state_db

    src = tmp_path / "src.db"
    with sqlite3.connect(src) as conn:
        conn.execute("CREATE TABLE t (v TEXT)")
        conn.execute("INSERT INTO t VALUES ('one')")
    out = tmp_path / "out"
    out.mkdir()
    first = copy_state_db(src, out, "20260101_000000")
    with sqlite3.connect(src) as conn:
        conn.execute("UPDATE t SET v = 'two'")
    conn.close()
    second = copy_state_db(src, out, "20260101_000000")

    def value(path: Path) -> str:
        with closing(sqlite3.connect(path)) as db:
            return str(db.execute("SELECT v FROM t").fetchone()[0])

    assert first != second
    assert second.name == "infrafoundry_state_20260101_000000-1.db"
    assert value(first) == "one"
    assert value(second) == "two"


def test_default_backup_dir_is_next_to_state_db(
    manager: StateManager, config_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(manager, "stale")
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)

    result = _run(config_dir, "--env", "stale", "--yes")

    assert result.exit_code == 0, result.output
    assert len(list((_db_file(manager).parent / "backups").glob("infrafoundry_state_*.db"))) == 1
    assert list(cwd.rglob("infrafoundry_state_*")) == []


def test_explicit_backup_dir_honored(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed(manager, "stale")

    result = _run(config_dir, "--env", "stale", "--yes", "--backup-dir", str(backup_dir))

    assert result.exit_code == 0, result.output
    assert len(list(backup_dir.glob("infrafoundry_state_*.db"))) == 1
    assert not (_db_file(manager).parent / "backups").exists()


# --- --provider ----------------------------------------------------------------------------


def _seed_providers(mgr: StateManager, env: str, providers: list[str]) -> None:
    dep_id = mgr.create_deployment(env, "apply")
    mgr.update_deployment_status(dep_id, DeploymentStatus.COMPLETED)
    for provider in providers:
        mgr.track_resource(dep_id, env, provider, "vm", f"{provider}-vm", ResourceState.ACTIVE)


def _providers_in(mgr: StateManager, env: str) -> list[str]:
    return sorted(r.provider for r in mgr.get_resources(env))


def _write_settings(config_dir: Path, env: str, text: str) -> Path:
    env_dir = config_dir / "envs" / env
    env_dir.mkdir(parents=True, exist_ok=True)
    (env_dir / "settings.yaml").write_text(text)
    return env_dir


def test_provider_dry_run_lists_rows_and_deletes_nothing(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed_providers(manager, "stale", ["fw", "dns"])

    result = _run(
        config_dir, "--env", "stale", "-P", "fw", "--dry-run", "--backup-dir", str(backup_dir)
    )

    assert result.exit_code == 0, result.output
    assert "fw-vm" in result.output
    assert "dns-vm" not in result.output
    assert "vm" in result.output
    assert _providers_in(manager, "stale") == ["dns", "fw"]
    assert not backup_dir.exists()
    assert AuditLogger(session_factory=manager.SessionLocal).query(action="state_pruned") == []


def test_provider_yes_prunes_only_that_provider_and_audits(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed_providers(manager, "stale", ["fw", "dns"])
    _seed_providers(manager, "keep", ["fw"])

    result = _run(
        config_dir, "--env", "stale", "--provider", "fw", "--yes", "--backup-dir", str(backup_dir)
    )

    assert result.exit_code == 0, result.output
    assert _providers_in(manager, "stale") == ["dns"]
    assert _providers_in(manager, "keep") == ["fw"]
    assert len(list(backup_dir.glob("infrafoundry_state_*.db"))) == 1
    entries = AuditLogger(session_factory=manager.SessionLocal).query(action="state_pruned")
    assert len(entries) == 1
    assert entries[0].request_metadata is not None
    assert entries[0].request_metadata["providers"] == ["fw"]
    assert entries[0].changes_summary is not None
    assert entries[0].changes_summary["resources"] == 1


def test_provider_multiple(manager: StateManager, config_dir: Path, backup_dir: Path) -> None:
    _seed_providers(manager, "stale", ["fw", "dns", "dhcp"])

    result = _run(
        config_dir,
        "--env",
        "stale",
        "-P",
        "fw",
        "-P",
        "dns",
        "--yes",
        "--backup-dir",
        str(backup_dir),
    )

    assert result.exit_code == 0, result.output
    assert _providers_in(manager, "stale") == ["dhcp"]


def test_provider_instance_id_matches_only_itself(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed_providers(manager, "stale", ["opnsense", "opnsense@fw-b"])

    result = _run(
        config_dir,
        "--env",
        "stale",
        "-P",
        "opnsense@fw-b",
        "--yes",
        "--backup-dir",
        str(backup_dir),
    )

    assert result.exit_code == 0, result.output
    assert _providers_in(manager, "stale") == ["opnsense"]


@pytest.mark.parametrize(
    ("settings", "provider"),
    [
        ("name: live\nproviders:\n  - fw\n", "fw"),
        ("name: live\nprovider_settings:\n  fw:\n    api_url: https://fw.example.com\n", "fw"),
        (
            "name: live\nprovider_settings:\n  opnsense:\n    primary: fw-a\n    firewalls:\n"
            "      fw-a:\n        api_url: https://fw-a.example.com\n"
            "      fw-b:\n        api_url: https://fw-b.example.com\n",
            "opnsense@fw-b",
        ),
    ],
    ids=["providers-list", "provider-settings", "declared-instance"],
)
def test_provider_configured_in_settings_refused_without_force(
    manager: StateManager,
    config_dir: Path,
    backup_dir: Path,
    settings: str,
    provider: str,
) -> None:
    _write_settings(config_dir, "live", settings)
    _seed_providers(manager, "live", [provider, "other"])

    refused = _run(
        config_dir, "--env", "live", "-P", provider, "--yes", "--backup-dir", str(backup_dir)
    )
    assert refused.exit_code != 0
    assert "--force" in refused.output
    assert "still configured" in refused.output
    assert _providers_in(manager, "live") == sorted([provider, "other"])

    forced = _run(
        config_dir,
        "--env",
        "live",
        "-P",
        provider,
        "--yes",
        "--force",
        "--backup-dir",
        str(backup_dir),
    )
    assert forced.exit_code == 0, forced.output
    assert _providers_in(manager, "live") == ["other"]
    entry = AuditLogger(session_factory=manager.SessionLocal).query(action="state_pruned")[0]
    assert entry.request_metadata is not None
    assert entry.request_metadata["force"] is True


def test_provider_configured_by_yaml_resource_refused_without_force(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    env_dir = _write_settings(config_dir, "live", "name: live\n")
    (env_dir / "resources").mkdir()
    (env_dir / "resources" / "web.yaml").write_text(
        "resources:\n  - provider: fw\n    type: vm\n    name: web-01\n"
        "    config:\n      cores: 1\n"
    )
    _seed_providers(manager, "live", ["fw"])

    refused = _run(
        config_dir, "--env", "live", "-P", "fw", "--yes", "--backup-dir", str(backup_dir)
    )
    assert refused.exit_code != 0
    assert "still configured" in refused.output
    assert _providers_in(manager, "live") == ["fw"]

    forced = _run(
        config_dir, "--env", "live", "-P", "fw", "--yes", "--force", "--backup-dir", str(backup_dir)
    )
    assert forced.exit_code == 0, forced.output
    assert _providers_in(manager, "live") == []


def test_provider_not_configured_allowed_in_config_environment(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    """The environment exists in the config repo, but the pruned provider does not."""
    _write_settings(config_dir, "live", "name: live\nproviders:\n  - dns\n")
    _seed_providers(manager, "live", ["fw", "dns"])

    result = _run(config_dir, "--env", "live", "-P", "fw", "--yes", "--backup-dir", str(backup_dir))

    assert result.exit_code == 0, result.output
    assert _providers_in(manager, "live") == ["dns"]


def test_provider_environment_without_settings_file_is_allowed(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed_providers(manager, "live", ["fw"])

    result = _run(config_dir, "--env", "live", "-P", "fw", "--yes", "--backup-dir", str(backup_dir))

    assert result.exit_code == 0, result.output
    assert _providers_in(manager, "live") == []


def test_provider_active_lock_refuses_prune(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed_providers(manager, "stale", ["fw"])
    manager.acquire_lock("stale", 3600, "someone")

    result = _run(
        config_dir, "--env", "stale", "-P", "fw", "--yes", "--backup-dir", str(backup_dir)
    )

    assert result.exit_code != 0
    assert "infra unlock" in result.output
    assert _providers_in(manager, "stale") == ["fw"]


def test_provider_declining_prompt_deletes_nothing(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed_providers(manager, "stale", ["fw"])

    result = _run(
        config_dir, "--env", "stale", "-P", "fw", "--backup-dir", str(backup_dir), input="n\n"
    )

    assert result.exit_code == 0
    assert "Prune cancelled" in result.output
    assert _providers_in(manager, "stale") == ["fw"]
    assert not backup_dir.exists()


def test_provider_without_rows_is_nothing_to_prune(manager: StateManager, config_dir: Path) -> None:
    _seed_providers(manager, "stale", ["dns"])

    result = _run(config_dir, "--env", "stale", "-P", "fw", "--yes")

    assert result.exit_code == 0
    assert "nothing to prune" in result.output.lower()
    assert _providers_in(manager, "stale") == ["dns"]


def test_whole_environment_prune_unchanged_without_provider(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _write_settings(config_dir, "live", "name: live\nproviders:\n  - fw\n")
    _seed_providers(manager, "live", ["fw"])
    _seed_providers(manager, "stale", ["fw", "dns"])

    refused = _run(config_dir, "--env", "live", "--yes", "--backup-dir", str(backup_dir))
    assert refused.exit_code != 0
    assert "still exists in the config repo" in refused.output

    result = _run(config_dir, "--env", "stale", "--yes", "--backup-dir", str(backup_dir))
    assert result.exit_code == 0, result.output
    assert manager.list_environments() == ["live"]


def test_dry_run_shows_health_rows_and_deletes_nothing(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed(manager, "stale")
    _seed_health(manager, "stale", ["fw", "dns"])

    result = _run(config_dir, "--env", "stale", "--dry-run", "--backup-dir", str(backup_dir))

    assert result.exit_code == 0, result.output
    assert "health_check_results" in result.output
    assert _health_providers(manager, "stale") == ["dns", "fw"]


def test_yes_prunes_health_rows_and_audits_count(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed(manager, "stale")
    _seed_health(manager, "stale", ["fw", "dns"])
    _seed_health(manager, "keep", ["fw"])

    result = _run(config_dir, "--env", "stale", "--yes", "--backup-dir", str(backup_dir))

    assert result.exit_code == 0, result.output
    assert _health_providers(manager, "stale") == []
    assert _health_providers(manager, "keep") == ["fw"]
    entry = AuditLogger(session_factory=manager.SessionLocal).query(action="state_pruned")[0]
    assert entry.changes_summary is not None
    assert entry.changes_summary["health_check_results"] == 2


def test_provider_prune_removes_only_that_providers_health_rows(
    manager: StateManager, config_dir: Path, backup_dir: Path
) -> None:
    _seed(manager, "stale")
    _seed_health(manager, "stale", ["fw", "dns", "*"])

    result = _run(
        config_dir, "--env", "stale", "-P", "fw", "--yes", "--backup-dir", str(backup_dir)
    )

    assert result.exit_code == 0, result.output
    assert _health_providers(manager, "stale") == ["*", "dns"]


def test_prune_holds_the_environment_lock_while_it_deletes(
    manager: StateManager,
    config_dir: Path,
    backup_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The lock is held from the backup to the delete, not only checked before (#2046)."""
    _seed(manager, "stale")
    seen: list[str | None] = []
    real = StateManager.prune_environment

    def spy(self: StateManager, env: str, dry_run: bool = False) -> dict[str, int]:
        if not dry_run:
            lock = manager.get_lock(env)
            seen.append(lock.locked_by if lock else None)
        return real(self, env, dry_run=dry_run)

    monkeypatch.setattr(StateManager, "prune_environment", spy)

    result = _run(config_dir, "--env", "stale", "--yes", "--backup-dir", str(backup_dir))

    assert result.exit_code == 0, result.output
    assert len(seen) == 1
    assert seen[0] is not None
    assert manager.list_locks() == []
