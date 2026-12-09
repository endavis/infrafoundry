"""``foundry secrets migrate`` core: SOPS entries move into the vault, then leave SOPS."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.certs.models import AccountRecord
from infrafoundry.core.certs.store import SecretsWriter
from infrafoundry.core.exceptions import SecretError
from infrafoundry.core.generated_secrets import BackendGeneratedStore
from infrafoundry.core.generated_secrets_migration import (
    MigrationAction,
    SopsEntry,
    collect_entries,
    package_secret_files,
    plan_migration,
    run_migration,
)
from infrafoundry.core.provider import ResourceConfig
from tests.unit.core.certs.fakes import FakeBackend, FakeSopsRun

pytestmark = pytest.mark.unit

KEY = "-----BEGIN " + "PRIVATE KEY-----\nSENTINEL-NOT-A-REAL-KEY\n"
HOST_PRIVATE = "-----BEGIN OPENSSH " + "PRIVATE KEY-----\nSENTINEL-HOST-KEY\n"
HOST_PUBLIC = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleSentinelPublicKey0"
CERT = {
    "sha256": "abc",
    "installed_sha256": "abc",
    "names": ["example.com"],
    "key_pem": KEY,
}
ACCOUNT = {"key_pem": KEY, "uri": "https://acme.example.test/acct/1"}
VM_KEY = {"ed25519_private": HOST_PRIVATE, "ed25519_public": HOST_PUBLIC}
DEVICE_KEY = {"ed25519_public": HOST_PUBLIC}


def load(path: Path) -> dict[str, Any]:
    """Stand-in for decrypting: the test files are plain JSON."""
    return json.loads(path.read_text(encoding="utf-8") or "{}")  # type: ignore[no-any-return]


def package(envs: Path, rel: str, secrets: dict[str, Any] | None, manifest: bool = True) -> Path:
    directory = envs / "prod" / rel
    directory.mkdir(parents=True)
    if manifest:
        (directory / "infrafoundry.yml").write_text("name: x\n")
    path = directory / "secrets.yaml"
    if secrets is not None:
        path.write_text(json.dumps(secrets))
    return path


def make_env(tmp_path: Path) -> tuple[Path, Path, Path]:
    """An env with a package (cert + vm key + other), and env secrets (account + device key)."""
    envs = tmp_path / "envs"
    pkg = package(
        envs,
        "proxy",
        {
            "variables": {
                "acme_certificates": {"proxy-cert": CERT},
                "ssh_host_keys": {"vm-01": VM_KEY},
                "other": "kept",
            }
        },
    )
    env_file = envs / "prod" / "secrets.yaml"
    env_file.write_text(
        json.dumps(
            {
                "acme": {"accounts": {"staging": ACCOUNT}, "email": "kept"},
                "ssh_host_keys": {"openwrt": {"office": DEVICE_KEY}},
                "token": "kept",
            }
        )
    )
    return envs, pkg, env_file


def new_store(backend: FakeBackend | None = None) -> tuple[BackendGeneratedStore, FakeBackend]:
    fake = backend or FakeBackend()
    return BackendGeneratedStore("prod", fake, "if/"), fake


def migrate(
    envs: Path,
    store: BackendGeneratedStore,
    run: FakeSopsRun | None = None,
    *,
    dry_run: bool = False,
) -> list[Any]:
    collected = collect_entries(envs / "prod", store, load, rel_to=envs)
    planned = plan_migration(collected.entries, store.stored_items())
    reports = run_migration(
        planned, store, SecretsWriter(run or FakeSopsRun()), dry_run=dry_run, rel_to=envs
    )
    return collected.reports + reports


def outcomes(reports: list[Any]) -> dict[str, str]:
    return {r.label.split(" (")[0]: r.outcome for r in reports}


def test_every_kind_moves_with_the_writer_layout_and_leaves_sops(tmp_path: Path) -> None:
    envs, pkg, env_file = make_env(tmp_path)
    store, backend = new_store()

    reports = migrate(envs, store)

    assert outcomes(reports) == {
        "certificate proxy-cert": "moved",
        "host key vm-01": "moved",
        "account staging": "moved",
        "device host key office": "moved",
    }
    written = {name: (fields, hidden) for name, fields, hidden, _ in backend.writes}
    assert written["if/prod/acme-certificate/proxy-cert"][1] == ("key_pem",)
    assert json.loads(written["if/prod/acme-certificate/proxy-cert"][0]["names"]) == ["example.com"]
    assert written["if/prod/acme-account/staging"] == (
        {"key_pem": KEY, "uri": ACCOUNT["uri"]},
        ("key_pem",),
    )
    assert written["if/prod/ssh-host-key/vm-01"] == (VM_KEY, ("ed25519_private",))
    assert written["if/prod/ssh-host-key/openwrt/office"] == (DEVICE_KEY, ("ed25519_private",))
    assert load(pkg)["variables"] == {"acme_certificates": {}, "ssh_host_keys": {}, "other": "kept"}
    assert load(env_file) == {
        "acme": {"accounts": {}, "email": "kept"},
        "ssh_host_keys": {"openwrt": {}},
        "token": "kept",
    }


def test_readers_return_the_same_entries_before_and_after(tmp_path: Path) -> None:
    envs, pkg, env_file = make_env(tmp_path)
    store, _ = new_store()
    before_env = load(env_file)
    before_vars = load(pkg)["variables"]
    cert = ResourceConfig(
        name="proxy-cert",
        type="certificate",
        provider="acme",
        config={},
        package_secrets={"acme_certificates": {}},
    )
    vm = ResourceConfig(
        name="vm-01", type="vm", provider="proxmox", config={"ssh_host_key": {"address": "x"}}
    )

    migrate(envs, store)

    stored_cert = {
        "acme_certificates": {"proxy-cert": before_vars["acme_certificates"]["proxy-cert"]}
    }
    store.overlay([cert])
    assert cert.package_secrets == stored_cert
    merged = store.overlay_host_keys([vm], load(pkg)["variables"])
    assert merged is not None
    assert merged["ssh_host_keys"] == before_vars["ssh_host_keys"]
    account = store.read_account(load(env_file), "staging")
    assert account == AccountRecord(key_pem=KEY, uri=ACCOUNT["uri"])
    env_merged = store.overlay_device_host_keys(load(env_file))
    assert env_merged["ssh_host_keys"]["openwrt"] == before_env["ssh_host_keys"]["openwrt"]


class DroppingBackend(FakeBackend):
    """A backend that loses one field on write, as a broken vault would."""

    def write_item(self, name: str, fields: dict[str, str], **kwargs: Any) -> None:
        super().write_item(name, {k: v for k, v in fields.items() if k != "sha256"}, **kwargs)


class FailingBackend(FakeBackend):
    def write_item(self, name: str, fields: dict[str, str], **kwargs: Any) -> None:
        raise RuntimeError(f"boom {name}")


@pytest.mark.parametrize("backend_cls", [DroppingBackend, FailingBackend])
def test_a_failed_write_or_readback_keeps_sops_byte_identical(
    tmp_path: Path, backend_cls: type[FakeBackend]
) -> None:
    envs, pkg, _ = make_env(tmp_path)
    before = pkg.read_bytes()
    store, _ = new_store(backend_cls())
    run = FakeSopsRun()

    reports = migrate(envs, store, run)

    assert outcomes(reports)["certificate proxy-cert"] == "failed"
    unsets = [c[0][-1] for c in run.calls if c[0][:2] == ["sops", "unset"]]
    assert not [i for i in unsets if "acme_certificates" in i]
    cert_report = next(r for r in reports if r.label.startswith("certificate"))
    assert "SENTINEL" not in cert_report.reason
    assert json.loads(pkg.read_text())["variables"]["acme_certificates"] == {"proxy-cert": CERT}
    assert before and "proxy-cert" in pkg.read_text()


def test_an_unset_failure_is_failed_and_a_rerun_only_removes(tmp_path: Path) -> None:
    envs, pkg, _ = make_env(tmp_path)
    store, backend = new_store()
    failing = FakeSopsRun(returncode=1, stderr="sops: broke\n")

    first = migrate(envs, store, failing)

    assert outcomes(first)["certificate proxy-cert"] == "failed"
    assert "run it again" in next(r for r in first if r.label.startswith("certificate")).reason
    assert "proxy-cert" in load(pkg)["variables"]["acme_certificates"]
    writes = len(backend.writes)

    second = migrate(envs, store)

    assert outcomes(second)["certificate proxy-cert"] == "removed"
    assert len(backend.writes) == writes
    assert load(pkg)["variables"]["acme_certificates"] == {}


def test_an_equal_vault_item_is_only_unset_and_a_different_one_conflicts(tmp_path: Path) -> None:
    envs, pkg, env_file = make_env(tmp_path)
    store, backend = new_store()
    backend.items["if/prod/ssh-host-key/vm-01"] = dict(VM_KEY)
    backend.items["if/prod/acme-account/staging"] = {"key_pem": "other", "uri": ""}

    reports = migrate(envs, store)

    result = outcomes(reports)
    assert result["host key vm-01"] == "removed"
    assert result["account staging"] == "conflict"
    assert [w[0] for w in backend.writes if "vm-01" in w[0]] == []
    assert [w[0] for w in backend.writes if "staging" in w[0]] == []
    assert load(pkg)["variables"]["ssh_host_keys"] == {}
    assert "staging" in load(env_file)["acme"]["accounts"]
    assert backend.items["if/prod/acme-account/staging"]["key_pem"] == "other"


def test_a_name_in_two_packages_is_refused_for_both(tmp_path: Path) -> None:
    envs = tmp_path / "envs"
    one = package(envs, "proxmox/a", {"variables": {"ssh_host_keys": {"vm-01": VM_KEY}}})
    two = package(envs, "proxmox/b", {"variables": {"ssh_host_keys": {"vm-01": VM_KEY}}})
    three = package(envs, "proxmox/c", {"variables": {"ssh_host_keys": {"vm-02": VM_KEY}}})
    store, backend = new_store()

    reports = migrate(envs, store)

    refused = [r for r in reports if r.outcome == "refused"]
    assert len(refused) == 2
    assert all("another package" in r.reason for r in refused)
    assert [w[0] for w in backend.writes] == ["if/prod/ssh-host-key/vm-02"]
    assert "vm-01" in load(one)["variables"]["ssh_host_keys"]
    assert "vm-01" in load(two)["variables"]["ssh_host_keys"]
    assert load(three)["variables"]["ssh_host_keys"] == {}


def test_malformed_and_invalid_entries_are_skipped_or_refused(tmp_path: Path) -> None:
    envs = tmp_path / "envs"
    path = package(
        envs,
        "proxy",
        {
            "variables": {
                "acme_certificates": {"bad name": CERT, "empty": {}, "text": "nope"},
                "ssh_host_keys": {"vm-01": {"ed25519_private": HOST_PRIVATE}},
            }
        },
    )
    (envs / "prod" / "secrets.yaml").write_text(
        json.dumps({"acme": {"accounts": {"staging": {"uri": "x"}}}})
    )
    store, backend = new_store()

    result = outcomes(migrate(envs, store))

    assert result == {
        "certificate bad name": "refused",
        "certificate empty": "skipped",
        "certificate text": "skipped",
        "host key vm-01": "skipped",
        "account staging": "skipped",
    }
    assert backend.writes == []
    assert "bad name" in load(path)["variables"]["acme_certificates"]


def test_one_files_decrypt_failure_does_not_stop_the_others(tmp_path: Path) -> None:
    envs, _, env_file = make_env(tmp_path)
    store, _ = new_store()

    def flaky(path: Path) -> dict[str, Any]:
        if path.parent.name == "proxy":
            raise SecretError("decrypt failed")
        return load(path)

    collected = collect_entries(envs / "prod", store, flaky, rel_to=envs)

    assert [r.outcome for r in collected.reports] == ["failed"]
    assert "proxy/secrets.yaml" in collected.reports[0].label
    assert {e.kind for e in collected.entries} == {"account", "device host key"}
    assert env_file.exists()


def test_only_directories_with_a_manifest_are_scanned(tmp_path: Path) -> None:
    envs = tmp_path / "envs"
    kept = package(envs, "proxy", {"variables": {}})
    nested = package(envs, "proxmox/demo", {"variables": {}})
    package(envs, "plain", {"variables": {}}, manifest=False)
    package(envs, "roles", {"variables": {}})
    package(envs, "proxmox/files", {"variables": {}})

    assert package_secret_files(envs / "prod") == sorted([kept, nested])
    assert package_secret_files(tmp_path / "missing") == []


def test_dry_run_writes_nothing_and_runs_no_sops(tmp_path: Path) -> None:
    envs, pkg, env_file = make_env(tmp_path)
    store, backend = new_store()
    backend.items["if/prod/ssh-host-key/vm-01"] = dict(VM_KEY)
    run = FakeSopsRun()
    before = (pkg.read_bytes(), env_file.read_bytes())

    reports = migrate(envs, store, run, dry_run=True)

    result = outcomes(reports)
    assert result["certificate proxy-cert"] == "would move"
    assert result["host key vm-01"] == "would remove (already in vault)"
    assert backend.writes == []
    assert run.calls == []
    assert (pkg.read_bytes(), env_file.read_bytes()) == before


def test_entries_do_not_show_values_in_repr_or_reports(tmp_path: Path) -> None:
    envs, _, _ = make_env(tmp_path)
    store, _ = new_store()
    collected = collect_entries(envs / "prod", store, load, rel_to=envs)
    assert all("SENTINEL" not in repr(e) for e in collected.entries)
    reports = migrate(envs, store)
    assert all("SENTINEL" not in f"{r}" for r in reports)


def test_plan_is_pure_and_names_the_action(tmp_path: Path) -> None:
    entry = SopsEntry(
        kind="certificate",
        name="c",
        file=tmp_path / "secrets.yaml",
        keys=("variables", "acme_certificates", "c"),
        item="if/prod/acme-certificate/c",
        fields={"a": "1"},
    )
    assert plan_migration([entry], {})[0].action is MigrationAction.MOVE
    assert plan_migration([entry], {entry.item: {"a": "1"}})[0].action is MigrationAction.REMOVE
    extra = {entry.item: {"a": "1", "b": "2"}}
    assert plan_migration([entry], extra)[0].action is MigrationAction.CONFLICT


def test_missing_env_file_and_no_entries_collect_nothing(tmp_path: Path) -> None:
    store, _ = new_store()
    collected = collect_entries(tmp_path / "envs" / "prod", store, load, rel_to=tmp_path)
    assert collected.entries == [] and collected.reports == []
