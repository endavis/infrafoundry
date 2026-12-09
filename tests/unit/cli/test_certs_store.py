"""``foundry certs`` with ``secret_store: bitwarden`` against the stub ``bw`` (no SOPS file)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from infrafoundry.core.config.models import (
    BitwardenBackendConfig,
    EnvironmentConfig,
    SecretBackendsConfig,
    SecretStoreConfig,
)
from infrafoundry.core.generated_secrets import apply_generated_store
from infrafoundry.secrets.backends.bitwarden import close_bitwarden_sessions
from tests.unit.cli.test_certs import SECRETS, SETTINGS, Harness
from tests.unit.secrets.bw_stub import SERVER, StubBw, install_stub

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _close_sessions() -> Iterator[None]:
    close_bitwarden_sessions()
    yield
    close_bitwarden_sessions()


@pytest.fixture
def stub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> StubBw:
    return install_stub(tmp_path, monkeypatch)


def vault_harness() -> Harness:
    h = Harness()
    h.env_config = EnvironmentConfig(
        name="dev",
        provider_settings={"acme": SETTINGS},
        secrets=SECRETS,
        secret_store=SecretStoreConfig(backend="bitwarden", item_prefix="if/"),
        secret_backends=SecretBackendsConfig(bitwarden=BitwardenBackendConfig(server=SERVER)),
    )
    h.orchestrator.config_manager.load_environment.return_value = h.env_config
    return h


def items(stub: StubBw) -> dict[str, dict[str, str]]:
    data = json.loads(stub.fixture.read_text(encoding="utf-8"))
    return {
        i["name"]: {f["name"]: f["value"] for f in i.get("fields", [])}
        for i in data["items"]
        if i["name"].startswith("if/")
    }


def test_issue_stores_the_certificate_and_account_in_the_vault(stub: StubBw) -> None:
    h = vault_harness()
    result = h.run("issue", "--env", "dev")
    assert result.exit_code == 0, result.output
    assert "issued     proxy-cert" in result.output
    assert "Commit the config repo" not in result.output
    assert "vault" in result.output
    stored = items(stub)
    assert set(stored) == {
        "if/dev/acme-certificate/proxy-cert",
        "if/dev/acme-account/staging",
    }
    entry = stored["if/dev/acme-certificate/proxy-cert"]
    assert entry["installed_sha256"] == entry["sha256"] != ""
    assert h.writer.history == [] and h.writer.created == []
    assert len(h.host.installed) == 1


def test_status_and_a_dry_run_renew_read_the_vault_entry(stub: StubBw) -> None:
    h = vault_harness()
    assert h.run("issue", "--env", "dev").exit_code == 0
    # ConfigManager does this at load time; the harness mocks it, so apply it here
    apply_generated_store(h.env_config, "dev", h.resources)
    status = h.run("status", "--env", "dev")
    assert status.exit_code == 0, status.output
    assert "valid" in status.output and "installed=yes" in status.output
    dry = h.run("renew", "--env", "dev", "--dry-run")
    assert dry.exit_code == 0, dry.output
    assert "Nothing is due." in dry.output
    assert h.writer.history == []


def test_the_second_issue_reuses_the_vault_account(stub: StubBw) -> None:
    h = vault_harness()
    assert h.run("issue", "--env", "dev").exit_code == 0
    apply_generated_store(h.env_config, "dev", h.resources)
    h.acme.calls.clear()
    result = h.run("issue", "--env", "dev", "--force")
    assert result.exit_code == 0, result.output
    account_writes = [
        c for c in stub.calls() if c["argv"][0] == "create" and c.get("stdin_len", 0) > 0
    ]
    # one create for the account, one for the certificate; the forced reissue only edits
    assert len(account_writes) == 2


def test_a_vault_failure_exits_with_usage_error_and_no_secret(
    stub: StubBw, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STUB_BW_FAIL", "list")
    h = vault_harness()
    result = h.run("issue", "--env", "dev")
    assert result.exit_code == 2
    assert "bw list failed" in result.output
    assert h.host.installed == []
