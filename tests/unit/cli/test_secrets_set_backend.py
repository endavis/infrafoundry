"""``foundry secrets set`` with a ``secret://`` reference."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

import pytest
from click.testing import CliRunner

from infrafoundry.cli.main import main
from infrafoundry.core.config_edit import BackendSecretEditor
from infrafoundry.secrets.protocol import SecretBackendError, SecretNotFoundError

pytestmark = pytest.mark.unit

_CLI = "infrafoundry.cli.commands.secrets.secrets"
SENTINEL = "cli-backend-sentinel-4242"
URI = "secret://bitwarden/app-db/password"


class FakeWriter:
    supports_write = True

    def __init__(self, *, item_exists: bool = True, refuse: str | None = None) -> None:
        self.values: dict[str, str] = {}
        self.item_exists = item_exists
        self.refuse = refuse

    def update_field(self, key: str, value: str) -> None:
        self.values[key] = value

    def get_secret(self, key: str) -> str:
        return self.values[key]

    def describe_field(self, key: str) -> Any:
        if self.refuse:
            raise SecretBackendError(self.refuse)
        return SimpleNamespace(item_exists=self.item_exists, field_exists=False)


class FakeReadOnly:
    def get_secret(self, key: str) -> str:
        return "x"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture
def envs(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "test").mkdir(parents=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Test User")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "commit.gpgsign", "false")
    (root / "test" / "settings.yaml").write_text(f"db:\n  password: {URI}\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "init")
    return root


def invoke(
    envs: Path,
    *args: str,
    backend: object | None = None,
    stdin: str | None = None,
    tty: bool = False,
    read_value: Any = None,
) -> Any:
    orchestrator = Mock()
    orchestrator.config_manager.base_dir = envs
    env_config = SimpleNamespace(
        name="test", secrets={}, secret_backends=SimpleNamespace(bitwarden=object())
    )

    def build(_orch: Any, env: str) -> BackendSecretEditor:
        return BackendSecretEditor(envs / env, env, env_config, lambda _name: backend)

    patches: list[Any] = [
        patch("infrafoundry.cli.main._get_orchestrator", return_value=orchestrator),
        patch("infrafoundry.cli.main._load_env_credentials"),
        patch(f"{_CLI}.build_backend_editor", side_effect=build),
        patch(f"{_CLI}._stdin_is_tty", return_value=tty),
    ]
    if read_value is not None:
        patches.append(patch(f"{_CLI}._read_secret_value", read_value))
    for p in patches:
        p.start()
    try:
        return CliRunner().invoke(main, ["secrets", "set", "--env", "test", *args], input=stdin)
    finally:
        for p in patches:
            p.stop()


def test_stdin_value_is_written_not_printed_and_not_committed(envs: Path) -> None:
    fake = FakeWriter()
    before = _git(envs, "log", "--format=%H")
    result = invoke(envs, URI, backend=fake, stdin=SENTINEL + "\n")
    assert result.exit_code == 0, result.output
    assert "No commit" in " ".join(result.output.split())
    assert SENTINEL not in result.output
    assert "Warning" not in result.output
    assert fake.values == {"app-db/password": SENTINEL}
    assert _git(envs, "log", "--format=%H") == before


def test_tty_uses_a_hidden_confirmed_prompt(envs: Path) -> None:
    fake = FakeWriter()
    with patch(f"{_CLI}.click.prompt", return_value=SENTINEL) as prompt:
        result = invoke(envs, URI, backend=fake, tty=True)
    assert result.exit_code == 0, result.output
    prompt.assert_called_once_with("Value", hide_input=True, confirmation_prompt=True)
    assert fake.values == {"app-db/password": SENTINEL}


def test_dry_run_reads_and_writes_nothing(envs: Path) -> None:
    fake = FakeWriter()
    fail = Mock(side_effect=AssertionError("value read"))
    result = invoke(envs, URI, "--dry-run", backend=fake, read_value=fail)
    assert result.exit_code == 0, result.output
    flat = " ".join(result.output.split())
    assert "would add" in flat
    assert "item exists: yes, field exists: no" in flat
    assert fake.values == {}


def test_unreferenced_uri_warns_and_still_writes(envs: Path) -> None:
    fake = FakeWriter()
    other = "secret://bitwarden/other/password"
    result = invoke(envs, other, backend=fake, stdin=SENTINEL)
    assert result.exit_code == 0, result.output
    assert f"no config in environment 'test' references {other}" in " ".join(result.output.split())
    assert fake.values == {"other/password": SENTINEL}


def test_uri_with_key_path_is_a_usage_error(envs: Path) -> None:
    result = invoke(envs, URI, "variables.x", backend=FakeWriter(), stdin=SENTINEL)
    assert result.exit_code == 2


def test_file_without_key_path_is_a_usage_error(envs: Path) -> None:
    result = invoke(envs, "secrets.yaml", backend=FakeWriter(), stdin=SENTINEL)
    assert result.exit_code == 2


def test_empty_value_fails(envs: Path) -> None:
    result = invoke(envs, URI, backend=FakeWriter(), stdin="")
    assert result.exit_code == 1


def test_unconfigured_and_read_only_backends_fail_before_reading_a_value(envs: Path) -> None:
    fail = Mock(side_effect=AssertionError("value read"))
    result = invoke(envs, "secret://vault/x/y", backend=FakeWriter(), read_value=fail)
    assert result.exit_code == 1
    assert "not configured" in result.output
    result = invoke(envs, "secret://env_secrets/x", backend=FakeReadOnly(), read_value=fail)
    assert result.exit_code == 1
    assert "cannot be written" in result.output


def test_no_commit_is_accepted_and_ignored(envs: Path) -> None:
    fake = FakeWriter()
    result = invoke(envs, URI, "--no-commit", backend=fake, stdin=SENTINEL)
    assert result.exit_code == 0, result.output
    assert "No commit" in " ".join(result.output.split())
    assert fake.values == {"app-db/password": SENTINEL}


def test_dry_run_on_a_missing_item_fails_naming_it(envs: Path) -> None:
    result = invoke(envs, URI, "--dry-run", backend=FakeWriter(item_exists=False))
    assert result.exit_code == 1
    assert "app-db" in " ".join(result.output.split())
    assert "Dry run: would" not in result.output


def test_dry_run_mirrors_a_backend_refusal(envs: Path) -> None:
    msg = "Bitwarden item 'app-db' has no login; 'password' cannot be set"
    result = invoke(envs, URI, "--dry-run", backend=FakeWriter(refuse=msg))
    assert result.exit_code == 1
    assert "has no login" in " ".join(result.output.split())


class FakeCreator(FakeWriter):
    supports_create = True

    def update_field(  # type: ignore[override]
        self, key: str, value: str, *, create: bool = False
    ) -> bool:
        if not self.item_exists and not create:
            raise SecretNotFoundError("Bitwarden item 'app-db' not found")
        super().update_field(key, value)
        return not self.item_exists

    def describe_field(self, key: str, *, create: bool = False) -> Any:
        return super().describe_field(key)


def test_create_from_stdin_creates_without_printing_the_value(envs: Path) -> None:
    fake = FakeCreator(item_exists=False)
    result = invoke(envs, URI, "--create", backend=fake, stdin=SENTINEL + "\n")
    assert result.exit_code == 0, result.output
    flat = " ".join(result.output.split())
    assert f"Created item 'app-db' and set {URI}" in flat
    assert SENTINEL not in result.output
    assert fake.values == {"app-db/password": SENTINEL}


def test_dry_run_create_says_the_item_would_be_created(envs: Path) -> None:
    fake = FakeCreator(item_exists=False)
    fail = Mock(side_effect=AssertionError("value read"))
    result = invoke(envs, URI, "--dry-run", "--create", backend=fake, read_value=fail)
    assert result.exit_code == 0, result.output
    flat = " ".join(result.output.split())
    assert f"would create item 'app-db' with {URI}" in flat
    assert "item exists: no, field exists: no" in flat
    assert fake.values == {}


def test_create_with_a_file_target_is_a_usage_error(envs: Path) -> None:
    fail = Mock(side_effect=AssertionError("value read"))
    result = invoke(envs, "secrets.yaml", "variables.x", "--create", read_value=fail)
    assert result.exit_code == 2
    assert "--create applies only" in result.output
    fail.assert_not_called()


def test_missing_item_without_create_names_the_flag(envs: Path) -> None:
    fake = FakeCreator(item_exists=False)
    result = invoke(envs, URI, backend=fake, stdin=SENTINEL)
    assert result.exit_code == 1
    assert "--create" in result.output
    assert SENTINEL not in result.output
    assert fake.values == {}
