"""Tests for pinned OpenWrt SSH host keys (#1849)."""

import stat
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import yaml

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.validation import ValidationReport
from infrafoundry.providers.openwrt import OpenWrtProvider
from infrafoundry.providers.openwrt.glinet import cli as glinet_cli
from infrafoundry.providers.openwrt.glinet.firmware import FirmwareUpgradeError
from infrafoundry.providers.openwrt.glinet.tailscale import SubprocessSsh
from infrafoundry.providers.openwrt.host_keys import (
    device_key_name,
    known_hosts_line,
    pinned_failure_hint,
    pinned_known_hosts,
    recorded_host_key,
)
from infrafoundry.providers.openwrt.settings import (
    OpenWrtSettings,
    OpenWrtSettingsError,
    load_settings,
)
from infrafoundry.providers.openwrt.validator import OpenWrtValidator, ssh_argv

from .conftest import lan, make_env

KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleSentinelPublicKey0"
PINNED = OpenWrtSettings(address="192.0.2.2", ssh_host_key=KEY, host_key_name="office")


def _secrets(name: str, value: Any) -> dict[str, Any]:
    return {"ssh_host_keys": {"openwrt": {name: {"ed25519_public": value}}}}


def _load(env: EnvironmentConfig, provider: str = "openwrt") -> OpenWrtSettings:
    with patch("infrafoundry.providers.openwrt.settings.ConfigManager") as manager:
        manager.return_value.load_environment.return_value = env
        return load_settings(Path("."), "test", provider)


def test_recorded_key_read_for_a_flat_config() -> None:
    env = make_env({"address": "192.0.2.2"})
    env.secrets = _secrets("openwrt", KEY)
    settings = _load(env)
    assert settings.ssh_host_key == KEY and settings.host_key_name == "openwrt"


def test_recorded_key_read_per_device() -> None:
    env = make_env(
        {
            "primary": "office",
            "devices": {"office": {"address": "192.0.2.2"}, "travel": {"address": "198.51.100.2"}},
        }
    )
    env.secrets = _secrets("travel", KEY)
    assert _load(env, "openwrt").ssh_host_key is None
    travel = _load(env, "openwrt@travel")
    assert travel.ssh_host_key == KEY and travel.host_key_name == "travel"


def test_no_recorded_key_keeps_defaults() -> None:
    settings = _load(make_env({"address": "192.0.2.2"}))
    assert settings.ssh_host_key is None


def test_malformed_key_rejected_naming_path_only() -> None:
    env = make_env({"address": "192.0.2.2"})
    env.secrets = _secrets("openwrt", "ssh-rsa NOT-THE-KEY")
    with pytest.raises(OpenWrtSettingsError) as err:
        _load(env)
    assert "ssh_host_keys.openwrt.openwrt.ed25519_public" in str(err.value)
    assert "NOT-THE-KEY" not in str(err.value)


def test_recorded_host_key_helpers() -> None:
    assert recorded_host_key(None, "x") is None
    assert recorded_host_key({"ssh_host_keys": {}}, "x") is None
    assert device_key_name(None, "openwrt") == "openwrt"
    assert known_hosts_line("192.0.2.2", KEY) == f"192.0.2.2 {KEY}"


def test_argv_without_pin_is_unchanged() -> None:
    argv = ssh_argv(OpenWrtSettings(address="192.0.2.2"), "true")
    assert not any("KnownHosts" in a or "StrictHostKeyChecking" in a for a in argv)


def test_argv_with_pin_is_strict_and_uses_the_file(tmp_path: Path) -> None:
    argv = ssh_argv(PINNED, "true", known_hosts=tmp_path / "kh")
    assert "StrictHostKeyChecking=yes" in argv
    assert f"UserKnownHostsFile={tmp_path / 'kh'}" in argv
    assert "GlobalKnownHostsFile=/dev/null" in argv
    assert "HostKeyAlias=192.0.2.2" in argv
    assert argv[-3:] == ["--", "192.0.2.2", "true"]


def test_pinned_known_hosts_lifecycle() -> None:
    with pinned_known_hosts(replace(PINNED, ssh_host_key=None)) as none:
        assert none is None
    with pinned_known_hosts(PINNED) as path:
        assert path is not None
        assert path.read_text() == f"192.0.2.2 {KEY}\n"
        if sys.platform != "win32":
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not path.exists()


def _provider(tmp_path: Path) -> OpenWrtProvider:
    return OpenWrtProvider(tmp_path, tmp_path / "generated")


def _render(provider: OpenWrtProvider, settings: OpenWrtSettings) -> None:
    with patch("infrafoundry.providers.openwrt.load_settings", return_value=settings):
        provider.render_run("test", [lan()])


def test_ansible_pin_written_and_removed(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    _render(provider, PINNED)
    known = provider.ansible_dir / "known_hosts"
    assert known.read_text() == f"192.0.2.2 {KEY}\n"
    inventory = yaml.safe_load((provider.ansible_dir / "inventory.yml").read_text())
    args = inventory["all"]["hosts"]["openwrt"]["ansible_ssh_common_args"]
    assert "StrictHostKeyChecking=yes" in args
    assert f"UserKnownHostsFile={known.resolve()}" in args
    assert "HostKeyAlias=192.0.2.2" in args
    _render(provider, replace(PINNED, ssh_host_key=None))
    assert not known.exists()
    inventory = yaml.safe_load((provider.ansible_dir / "inventory.yml").read_text())
    assert (
        inventory["all"]["hosts"]["openwrt"]["ansible_ssh_common_args"]
        == "-o HostKeyAlias=192.0.2.2"
    )


def test_validator_offline_flags_a_malformed_key() -> None:
    env = make_env({"address": "192.0.2.2"})
    env.secrets = _secrets("openwrt", "garbage")
    report = ValidationReport()
    OpenWrtValidator(env, report).validate_offline([])
    failed = [c for c in report.results if c.check_name == "openwrt_host_key"]
    assert failed and not failed[0].passed and "garbage" not in failed[0].message


def test_validator_offline_notes_a_pinned_key() -> None:
    env = make_env({"address": "192.0.2.2"})
    env.secrets = _secrets("openwrt", KEY)
    report = ValidationReport()
    OpenWrtValidator(env, report).validate_offline([])
    checks = [c for c in report.results if c.check_name == "openwrt_host_key"]
    assert checks and checks[0].passed


def test_validator_probe_uses_the_pin_and_hints_on_mismatch() -> None:
    seen: list[list[str]] = []

    def run(argv: list[str]) -> Any:
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 255, "", "Host key verification failed.")

    env = make_env({"address": "192.0.2.2"})
    report = ValidationReport()
    validator = OpenWrtValidator(
        env,
        report,
        Path("."),
        run=run,
        which=lambda _n: "/x",
        collections_lookup=lambda: {"community.openwrt": "1.11.0"},
    )
    with patch.object(validator, "_load", return_value=PINNED):
        validator.validate_connectivity([])
    assert "StrictHostKeyChecking=yes" in seen[0]
    [check] = [c for c in report.results if c.check_name == "openwrt_connectivity"]
    assert not check.passed and "foundry secrets host-keys" in check.message
    assert KEY not in check.message


def test_subprocess_ssh_pinned_mismatch_has_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_run(argv: list[str], **kwargs: object) -> Any:
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 255, b"", b"Host key verification failed.")

    monkeypatch.setattr("infrafoundry.providers.openwrt.glinet.tailscale.subprocess.run", fake_run)
    out = SubprocessSsh(PINNED).run("true")
    assert "UserKnownHostsFile" in " ".join(seen["argv"])
    assert out.returncode == 255 and "does not match" in out.stderr


def test_glinet_probe_pinned_mismatch_raises_with_hint() -> None:
    def fake_run(argv: list[str], **_kw: Any) -> Any:
        assert "GlobalKnownHostsFile=/dev/null" in argv
        return subprocess.CompletedProcess(argv, 255, "", "Host key verification failed.")

    with (
        patch.object(glinet_cli, "load_settings", return_value=PINNED),
        patch.object(glinet_cli.subprocess, "run", fake_run),
        pytest.raises(FirmwareUpgradeError, match="does not match the key recorded"),
    ):
        glinet_cli._ssh_host_key_probe(Path("."), "dev", "openwrt")()


def test_failure_hint_names_path_and_fix_not_key() -> None:
    hint = pinned_failure_hint(PINNED)
    assert "ssh_host_keys.openwrt.office.ed25519_public" in hint
    assert "--regenerate office" in hint and KEY not in hint


# --- host keys in a secret backend (#1868) ---

VAULT_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleVaultPublicKey0000"
_BACKEND = "infrafoundry.core.generated_secrets.default_backend_factory"


def _vault_env(settings: dict[str, Any]) -> EnvironmentConfig:
    from infrafoundry.core.config.models import (
        BitwardenBackendConfig,
        SecretBackendsConfig,
        SecretStoreConfig,
    )

    env = make_env(settings)
    env.secret_store = SecretStoreConfig(backend="bitwarden", item_prefix="if/")
    env.secret_backends = SecretBackendsConfig(
        bitwarden=BitwardenBackendConfig(server="https://vault.example.com")
    )
    return env


def _fake_vault(items: dict[str, dict[str, str]] | None = None) -> Any:
    from tests.unit.core.certs.fakes import FakeBackend

    backend = FakeBackend()
    backend.items.update(items or {})
    return backend


def test_stored_host_key_vault_wins_over_sops_and_does_not_mutate() -> None:
    from infrafoundry.providers.openwrt.host_keys import stored_host_key

    env = _vault_env({"address": "192.0.2.2"})
    env.secrets = _secrets("openwrt", KEY)
    backend = _fake_vault({"if/test/ssh-host-key/openwrt/openwrt": {"ed25519_public": VAULT_KEY}})
    with patch(_BACKEND, return_value=backend):
        assert stored_host_key(env, "test", "openwrt") == VAULT_KEY
    assert env.secrets == _secrets("openwrt", KEY)


def test_stored_host_key_falls_back_to_sops() -> None:
    from infrafoundry.providers.openwrt.host_keys import stored_host_key

    env = _vault_env({"address": "192.0.2.2"})
    env.secrets = _secrets("openwrt", KEY)
    with patch(_BACKEND, return_value=_fake_vault()):
        assert stored_host_key(env, "test", "openwrt") == KEY


def test_stored_host_key_malformed_vault_value_names_the_path_only() -> None:
    from infrafoundry.providers.openwrt.host_keys import stored_host_key

    env = _vault_env({"address": "192.0.2.2"})
    backend = _fake_vault({"if/test/ssh-host-key/openwrt/openwrt": {"ed25519_public": "garbage"}})
    with patch(_BACKEND, return_value=backend), pytest.raises(ValueError) as error:
        stored_host_key(env, "test", "openwrt")
    assert "ssh_host_keys.openwrt.openwrt.ed25519_public" in str(error.value)
    assert "garbage" not in str(error.value)


def test_stored_host_key_uses_no_backend_for_sops() -> None:
    from infrafoundry.providers.openwrt.host_keys import stored_host_key

    env = make_env({"address": "192.0.2.2"})
    env.secrets = _secrets("openwrt", KEY)
    with patch(_BACKEND, side_effect=AssertionError("no backend expected")):
        assert stored_host_key(env, "test", "openwrt") == KEY


def test_load_settings_reads_the_vault_key() -> None:
    env = _vault_env({"primary": "office", "devices": {"office": {"address": "192.0.2.2"}}})
    backend = _fake_vault({"if/test/ssh-host-key/openwrt/office": {"ed25519_public": VAULT_KEY}})
    with patch(_BACKEND, return_value=backend):
        settings = _load(env)
    assert settings.ssh_host_key == VAULT_KEY and settings.host_key_name == "office"


def test_load_settings_vault_error_becomes_a_settings_error() -> None:
    env = _vault_env({"address": "192.0.2.2"})
    backend = _fake_vault()
    backend.error = RuntimeError("bw list failed (exit 1)")
    with patch(_BACKEND, return_value=backend), pytest.raises(OpenWrtSettingsError) as error:
        _load(env)
    assert "bw list failed" in str(error.value)


def test_validator_counts_a_vault_key_as_pinned() -> None:
    env = _vault_env({"address": "192.0.2.2"})
    backend = _fake_vault({"if/test/ssh-host-key/openwrt/openwrt": {"ed25519_public": VAULT_KEY}})
    report = ValidationReport()
    with patch(_BACKEND, return_value=backend):
        OpenWrtValidator(env, report).validate_offline([])
    checks = [c for c in report.results if c.check_name == "openwrt_host_key"]
    assert checks and checks[0].passed


def test_validator_reports_a_vault_read_failure_as_a_failed_check() -> None:
    env = _vault_env({"address": "192.0.2.2"})
    backend = _fake_vault()
    backend.error = RuntimeError("bw list failed (exit 1)")
    report = ValidationReport()
    with patch(_BACKEND, return_value=backend):
        OpenWrtValidator(env, report).validate_offline([])
    checks = [c for c in report.results if c.check_name == "openwrt_host_key"]
    assert checks and not checks[0].passed
