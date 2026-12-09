"""``secrets migrate`` end to end through a real ``BitwardenSecretBackend`` and a stub ``bw``."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from infrafoundry.core.certs.store import SecretsWriter
from infrafoundry.core.config.models import (
    BitwardenBackendConfig,
    EnvironmentConfig,
    SecretBackendsConfig,
    SecretStoreConfig,
)
from infrafoundry.core.generated_secrets import BackendGeneratedStore, build_generated_store
from infrafoundry.core.generated_secrets_migration import (
    collect_entries,
    plan_migration,
    run_migration,
)
from infrafoundry.secrets.backends.bitwarden import close_bitwarden_sessions
from tests.unit.core.certs.fakes import FakeSopsRun
from tests.unit.core.test_generated_secrets_migration import KEY, load, make_env
from tests.unit.secrets.bw_stub import SERVER, StubBw, install_stub

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _sessions() -> Iterator[None]:
    close_bitwarden_sessions()
    yield
    close_bitwarden_sessions()


@pytest.fixture
def stub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> StubBw:
    return install_stub(tmp_path, monkeypatch)


def store_for(envs: Path) -> BackendGeneratedStore:
    config = EnvironmentConfig(
        name="prod",
        secret_store=SecretStoreConfig(backend="bitwarden", item_prefix="if/"),
        secret_backends=SecretBackendsConfig(bitwarden=BitwardenBackendConfig(server=SERVER)),
    )
    store = build_generated_store(config, "prod", envs, SecretsWriter())
    assert isinstance(store, BackendGeneratedStore)
    return store


def run_it(envs: Path, store: BackendGeneratedStore) -> list[str]:
    collected = collect_entries(envs / "prod", store, load, rel_to=envs)
    planned = plan_migration(collected.entries, store.stored_items())
    reports = run_migration(
        planned, store, SecretsWriter(FakeSopsRun()), dry_run=False, rel_to=envs
    )
    return [r.outcome for r in reports]


def test_values_reach_the_vault_only_on_stdin_and_sops_is_emptied(
    tmp_path: Path, stub: StubBw
) -> None:
    envs, pkg, _ = make_env(tmp_path)
    store = store_for(envs)

    assert run_it(envs, store) == ["moved"] * 4

    items = {i["name"]: i for i in json.loads(stub.fixture.read_text())["items"]}
    assert {"if/prod/acme-certificate/proxy-cert", "if/prod/acme-account/staging"} <= set(items)
    fields = {f["name"]: f for f in items["if/prod/acme-account/staging"]["fields"]}
    assert fields["key_pem"]["value"] == KEY and fields["key_pem"]["type"] == 1
    for call in stub.calls():
        assert "SENTINEL" not in " ".join(call["argv"])
    assert load(pkg)["variables"]["acme_certificates"] == {}


def test_a_field_the_vault_drops_fails_the_move_and_keeps_sops(
    tmp_path: Path, stub: StubBw, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STUB_BW_DROP_FIELD", "uri")
    envs, pkg, env_file = make_env(tmp_path)
    store = store_for(envs)

    outcomes = run_it(envs, store)

    assert outcomes.count("failed") == 1
    assert "staging" in load(env_file)["acme"]["accounts"]
    assert load(pkg)["variables"]["acme_certificates"] == {}
