"""``foundry secrets migrate``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal
from unittest.mock import Mock, patch

import pytest
from click.testing import CliRunner

from infrafoundry.cli.main import main
from infrafoundry.core.certs.store import SecretsWriter
from infrafoundry.core.config.models import (
    BitwardenBackendConfig,
    EnvironmentConfig,
    SecretBackendsConfig,
    SecretStoreConfig,
)
from infrafoundry.core.exceptions import SecretError
from tests.unit.core.certs.fakes import FakeBackend, FakeSopsRun
from tests.unit.core.test_generated_secrets_migration import KEY, load, make_env, package

pytestmark = pytest.mark.unit

_CLI = "infrafoundry.cli.commands.secrets.secrets"
_BACKEND = "infrafoundry.core.generated_secrets.default_backend_factory"


@pytest.fixture
def cli_runner() -> CliRunner:
    return CliRunner()


def env_config(backend: Literal["sops", "bitwarden"] | None = "bitwarden") -> EnvironmentConfig:
    return EnvironmentConfig(
        name="prod",
        secret_store=SecretStoreConfig(backend=backend, item_prefix="if/") if backend else None,
        secret_backends=SecretBackendsConfig(
            bitwarden=BitwardenBackendConfig(server="https://vault.example.com")
        ),
    )


def invoke(
    cli_runner: CliRunner,
    envs: Path,
    config: EnvironmentConfig,
    backend: FakeBackend | None,
    *args: str,
    run: FakeSopsRun | None = None,
) -> Any:
    orchestrator = Mock()
    orchestrator.config_manager.base_dir = envs
    orchestrator.config_manager.load_environment.return_value = config
    sops = run or FakeSopsRun()
    with (
        patch("infrafoundry.cli.main._get_orchestrator", return_value=orchestrator),
        patch("infrafoundry.cli.main._load_env_credentials"),
        patch(_BACKEND, return_value=backend),
        patch(f"{_CLI}.SecretsWriter", side_effect=lambda: SecretsWriter(sops)),
        patch(
            "infrafoundry.core.secrets.providers.sops.SopsSecretProvider.load_secret",
            side_effect=lambda p: load(Path(p)),
        ),
    ):
        return cli_runner.invoke(main, ["secrets", "migrate", "--env", "prod", *args])


def test_it_moves_the_entries_and_prints_no_value(cli_runner: CliRunner, tmp_path: Path) -> None:
    envs, pkg, env_file = make_env(tmp_path)
    backend = FakeBackend()

    result = invoke(cli_runner, envs, env_config(), backend)

    assert result.exit_code == 0, result.output
    assert "moved     certificate proxy-cert (prod/proxy/secrets.yaml)" in result.output
    assert "moved     account staging (prod/secrets.yaml)" in result.output
    assert "Commit the config repo" in result.output
    assert "SENTINEL" not in result.output and KEY not in result.output
    assert len(backend.writes) == 4
    assert load(pkg)["variables"]["acme_certificates"] == {}
    assert load(env_file)["acme"]["accounts"] == {}


def test_dry_run_changes_nothing(cli_runner: CliRunner, tmp_path: Path) -> None:
    envs, pkg, env_file = make_env(tmp_path)
    backend = FakeBackend()
    run = FakeSopsRun()
    before = (pkg.read_bytes(), env_file.read_bytes())

    result = invoke(cli_runner, envs, env_config(), backend, "--dry-run", run=run)

    assert result.exit_code == 0, result.output
    assert "would move" in result.output
    assert "Dry run" in result.output
    assert "SENTINEL" not in result.output
    assert backend.writes == [] and run.calls == []
    assert (pkg.read_bytes(), env_file.read_bytes()) == before


@pytest.mark.parametrize("backend", [None, "sops"])
def test_it_refuses_without_a_secret_backend(
    cli_runner: CliRunner, tmp_path: Path, backend: Literal["sops", "bitwarden"] | None
) -> None:
    envs, pkg, _ = make_env(tmp_path)
    before = pkg.read_bytes()

    result = invoke(cli_runner, envs, env_config(backend), None)

    assert result.exit_code != 0
    assert "secret_store.backend" in result.output
    assert pkg.read_bytes() == before


def test_it_says_clearly_when_the_backend_cannot_be_built(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    envs, pkg, _ = make_env(tmp_path)
    before = pkg.read_bytes()
    orchestrator = Mock()
    orchestrator.config_manager.base_dir = envs
    orchestrator.config_manager.load_environment.return_value = env_config()
    with (
        patch("infrafoundry.cli.main._get_orchestrator", return_value=orchestrator),
        patch("infrafoundry.cli.main._load_env_credentials"),
        patch(_BACKEND, side_effect=SecretError("secret_backends.bitwarden is not set up")),
    ):
        result = cli_runner.invoke(main, ["secrets", "migrate", "--env", "prod"])
    assert result.exit_code != 0
    assert "secret_backends.bitwarden" in result.output
    assert pkg.read_bytes() == before


def test_nothing_to_migrate(cli_runner: CliRunner, tmp_path: Path) -> None:
    envs = tmp_path / "envs"
    package(envs, "proxy", {"variables": {"other": "kept"}})

    result = invoke(cli_runner, envs, env_config(), FakeBackend())

    assert result.exit_code == 0, result.output
    assert "Nothing to migrate" in result.output


def test_a_conflict_exits_non_zero_and_changes_nothing(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    envs, _, env_file = make_env(tmp_path)
    backend = FakeBackend()
    backend.items["if/prod/acme-account/staging"] = {"key_pem": "other", "uri": ""}

    result = invoke(cli_runner, envs, env_config(), backend)

    assert result.exit_code == 1
    assert "conflict  account staging" in result.output
    assert "other" not in result.output.replace("another", "")
    assert "staging" in load(env_file)["acme"]["accounts"]


def test_a_vault_failure_exits_non_zero_without_the_value(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    envs, pkg, _ = make_env(tmp_path)
    backend = FakeBackend()
    backend.write_item = Mock(side_effect=RuntimeError("vault down"))  # type: ignore[method-assign]

    result = invoke(cli_runner, envs, env_config(), backend)

    assert result.exit_code == 1
    assert "failed" in result.output
    assert "SENTINEL" not in result.output
    assert "proxy-cert" in load(pkg)["variables"]["acme_certificates"]
    assert json.dumps(load(pkg))  # still readable
