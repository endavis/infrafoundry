"""Unit tests for the 'secrets' CLI command group."""

import shutil
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
import yaml
from click.testing import CliRunner

from infrafoundry.cli.main import main


@pytest.fixture
def cli_runner() -> CliRunner:
    """Fixture for invoking CLI commands."""
    return CliRunner()


PUBLIC_KEY = "age1xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"


def fake_age_keygen(argv: list[str], **_kwargs: Any) -> Mock:
    """Stand in for age-keygen 1.2: -o writes the key, -y prints the public key."""
    if argv[1] == "-o":
        Path(argv[2]).write_text("AGE-SECRET-KEY-FAKE\n", encoding="utf-8")
        return Mock(returncode=0, stdout="", stderr=f"Public key: {PUBLIC_KEY}\n")
    return Mock(returncode=0, stdout=f"{PUBLIC_KEY}\n", stderr="")


def run_init(cli_runner: CliRunner, key_file: Path, run: Any = fake_age_keygen) -> Any:
    with (
        patch("subprocess.run", side_effect=run),
        patch("shutil.which", return_value="/usr/bin/age-keygen"),
    ):
        return cli_runner.invoke(main, ["secrets", "init", "--key-file", str(key_file)])


def test_secrets_init_basic(cli_runner: CliRunner, tmp_path: Path) -> None:
    """The key and a .sops.yaml for its public key are created."""
    key_file = tmp_path / "envs" / "age.key"

    result = run_init(cli_runner, key_file)

    assert result.exit_code == 0, result.output
    assert "Created age key:" in result.output
    assert "Created .sops.yaml" in result.output
    assert key_file.exists()
    config = yaml.safe_load((key_file.parent / ".sops.yaml").read_text(encoding="utf-8"))
    assert config["creation_rules"][0]["age"] == PUBLIC_KEY


def test_secrets_init_key_exists(cli_runner: CliRunner, tmp_path: Path) -> None:
    """With the key and .sops.yaml in place, nothing changes."""
    key_file = tmp_path / "age.key"
    key_file.write_text("AGE-SECRET-KEY-OLD\n", encoding="utf-8")
    sops_config = tmp_path / ".sops.yaml"
    sops_config.write_text("creation_rules: []\n", encoding="utf-8")

    result = run_init(cli_runner, key_file)

    assert result.exit_code == 0
    assert "Key file already exists" in result.output
    assert key_file.read_text(encoding="utf-8") == "AGE-SECRET-KEY-OLD\n"
    assert sops_config.read_text(encoding="utf-8") == "creation_rules: []\n"


def test_secrets_init_completes_a_missing_sops_config(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    """A run that stopped after creating the key is finished by the next one."""
    key_file = tmp_path / "age.key"
    key_file.write_text("AGE-SECRET-KEY-OLD\n", encoding="utf-8")

    result = run_init(cli_runner, key_file)

    assert result.exit_code == 0, result.output
    assert key_file.read_text(encoding="utf-8") == "AGE-SECRET-KEY-OLD\n"
    assert PUBLIC_KEY in (tmp_path / ".sops.yaml").read_text(encoding="utf-8")


def test_secrets_init_keeps_an_existing_sops_config(cli_runner: CliRunner, tmp_path: Path) -> None:
    """A new key never replaces the rules of an existing .sops.yaml."""
    sops_config = tmp_path / ".sops.yaml"
    sops_config.write_text("creation_rules:\n  - age: age1other\n", encoding="utf-8")

    result = run_init(cli_runner, tmp_path / "age.key")

    assert result.exit_code == 0, result.output
    assert "was not changed" in result.output
    assert PUBLIC_KEY in result.output
    assert sops_config.read_text(encoding="utf-8") == "creation_rules:\n  - age: age1other\n"


def test_secrets_init_leaves_no_key_when_the_public_key_cannot_be_read(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    """A failed run can be repeated."""

    def broken(argv: list[str], **kwargs: Any) -> Mock:
        if argv[1] == "-y":
            return Mock(returncode=1, stdout="", stderr="malformed key")
        return fake_age_keygen(argv, **kwargs)

    result = run_init(cli_runner, tmp_path / "age.key", broken)

    assert result.exit_code != 0
    assert list(tmp_path.iterdir()) == []


def test_secrets_init_age_keygen_failure(cli_runner: CliRunner, tmp_path: Path) -> None:
    """A failing age-keygen is reported."""

    def failing(argv: list[str], **_kwargs: Any) -> Mock:
        raise subprocess.CalledProcessError(1, argv, stderr="cannot write")

    result = run_init(cli_runner, tmp_path / "age.key", failing)

    assert result.exit_code != 0
    assert "Failed to generate age key" in result.output


@pytest.mark.skipif(shutil.which("age-keygen") is None, reason="needs age-keygen")
def test_secrets_init_with_the_real_age_keygen(cli_runner: CliRunner, tmp_path: Path) -> None:
    """The installed age-keygen is understood (throwaway key)."""
    result = cli_runner.invoke(main, ["secrets", "init", "--key-file", str(tmp_path / "age.key")])

    assert result.exit_code == 0, result.output
    config = yaml.safe_load((tmp_path / ".sops.yaml").read_text(encoding="utf-8"))
    assert config["creation_rules"][0]["age"].startswith("age1")


def test_secrets_encrypt_basic(cli_runner: CliRunner, tmp_path: Path) -> None:
    """Test secrets encrypt command."""
    test_file = tmp_path / "test.yaml"
    test_file.write_text("secret: value")

    # Mock subprocess.run for sops
    mock_result = Mock()
    mock_result.returncode = 0
    mock_result.stderr = ""

    with patch("subprocess.run", return_value=mock_result):
        result = cli_runner.invoke(main, ["secrets", "encrypt", str(test_file)])

        assert result.exit_code == 0
        assert "Encrypted:" in result.output


def test_secrets_encrypt_file_not_found(cli_runner: CliRunner, tmp_path: Path) -> None:
    """Test secrets encrypt when file doesn't exist."""
    nonexistent_file = tmp_path / "nonexistent.yaml"

    result = cli_runner.invoke(main, ["secrets", "encrypt", str(nonexistent_file)])

    assert result.exit_code != 0
    assert "File not found" in result.output


def test_secrets_encrypt_sops_failure(cli_runner: CliRunner, tmp_path: Path) -> None:
    """Test secrets encrypt when sops fails."""
    test_file = tmp_path / "test.yaml"
    test_file.write_text("secret: value")

    mock_result = Mock()
    mock_result.returncode = 1
    mock_result.stderr = "sops: error: no key found"

    with patch("subprocess.run", return_value=mock_result):
        result = cli_runner.invoke(main, ["secrets", "encrypt", str(test_file)])

        assert result.exit_code != 0
        assert "Encryption failed" in result.output


def test_secrets_decrypt_basic(cli_runner: CliRunner, tmp_path: Path) -> None:
    """Test secrets decrypt command."""
    test_file = tmp_path / "test.yaml"
    test_file.write_text("encrypted content")

    # Mock subprocess.run for sops
    mock_result = Mock()
    mock_result.returncode = 0
    mock_result.stdout = "secret: value\n"
    mock_result.stderr = ""

    with patch("subprocess.run", return_value=mock_result):
        result = cli_runner.invoke(main, ["secrets", "decrypt", str(test_file)])

        assert result.exit_code == 0
        assert "secret: value" in result.output


def test_secrets_decrypt_file_not_found(cli_runner: CliRunner, tmp_path: Path) -> None:
    """Test secrets decrypt when file doesn't exist."""
    nonexistent_file = tmp_path / "nonexistent.yaml"

    result = cli_runner.invoke(main, ["secrets", "decrypt", str(nonexistent_file)])

    assert result.exit_code != 0
    assert "File not found" in result.output


def test_secrets_decrypt_sops_failure(cli_runner: CliRunner, tmp_path: Path) -> None:
    """Test secrets decrypt when sops fails."""
    test_file = tmp_path / "test.yaml"
    test_file.write_text("encrypted content")

    mock_result = Mock()
    mock_result.returncode = 1
    mock_result.stderr = "sops: error: failed to decrypt"

    with patch("subprocess.run", return_value=mock_result):
        result = cli_runner.invoke(main, ["secrets", "decrypt", str(test_file)])

        assert result.exit_code != 0
        assert "Decryption failed" in result.output


# --- secrets host-keys (#1581) ---

_HK_PUBLIC = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleSentinelPublicKey0"
_HK_PRIVATE = "-----BEGIN OPENSSH " + "PRIVATE KEY-----\nSENTINEL-NOT-A-REAL-KEY\n"
_STORE = "infrafoundry.cli.commands.secrets.secrets.host_key_store"


def _hk_vm(name: str, secrets: dict[str, Any] | None = None) -> Any:
    from infrafoundry.core.provider import ResourceConfig

    return ResourceConfig(
        name=name,
        type="vm",
        provider="proxmox",
        config={"ssh_host_key": {"address": "192.0.2.10"}},
        package_name="demo",
        package_path="proxmox/demo",
        package_variables={"jumphost": "ansible@jump.example"},
        package_secrets=secrets,
    )


def _hk_orchestrator(
    tmp_path: Path, resources: list[Any], deployed: set[str], provider: str = "proxmox"
) -> Mock:
    from types import SimpleNamespace

    from infrafoundry.core.state.models import ResourceState

    records = [
        SimpleNamespace(
            provider=provider,
            name=name,
            state=ResourceState.ACTIVE,
            created_at=1,
        )
        for name in deployed
    ]
    orchestrator = Mock()
    orchestrator.config_manager.get_all_resources_all_providers.return_value = resources
    orchestrator.config_manager.base_dir = tmp_path / "envs"
    orchestrator.state_manager.get_resources.return_value = records
    return orchestrator


def _invoke_host_keys(
    cli_runner: CliRunner, orchestrator: Mock, *args: str
) -> tuple[Any, dict[str, Mock]]:
    with (
        patch("infrafoundry.cli.main._get_orchestrator", return_value=orchestrator),
        patch("infrafoundry.cli.main._load_env_credentials"),
        patch(f"{_STORE}.generate_keypair", return_value=(_HK_PRIVATE, _HK_PUBLIC)) as gen,
        patch(f"{_STORE}.scan_public_key", return_value=_HK_PUBLIC) as scan,
        patch(f"{_STORE}.fingerprint", return_value="SHA256:abc") as fp,
        patch(f"{_STORE}.write_entry") as write,
        patch(f"{_STORE}.ensure_secrets_file", return_value=False) as ensure,
    ):
        result = cli_runner.invoke(main, ["secrets", "host-keys", "--env", "dev", *args])
    store = {"gen": gen, "scan": scan, "fp": fp, "write": write, "ensure": ensure}
    return result, store


def test_host_keys_generates_for_an_undeployed_vm(cli_runner: CliRunner, tmp_path: Path) -> None:
    orchestrator = _hk_orchestrator(tmp_path, [_hk_vm("vm-01", {})], deployed=set())

    result, mocks = _invoke_host_keys(cli_runner, orchestrator)

    assert result.exit_code == 0, result.output
    assert "generated SHA256:abc" in result.output
    assert "SENTINEL" not in result.output
    write = mocks["write"]
    path, name, entry = write.call_args.args[:3]
    assert path == tmp_path / "envs" / "dev" / "proxmox/demo" / "secrets.yaml"
    assert name == "vm-01"
    assert entry == {"ed25519_private": _HK_PRIVATE, "ed25519_public": _HK_PUBLIC}
    mocks["scan"].assert_not_called()
    # sops finds .sops.yaml from its cwd, so the config repo root is passed.
    mocks["ensure"].assert_called_once_with(path, tmp_path)


def test_host_keys_pins_a_deployed_vm_from_the_jumphost(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    orchestrator = _hk_orchestrator(tmp_path, [_hk_vm("vm-01", {})], deployed={"vm-01"})

    result, mocks = _invoke_host_keys(cli_runner, orchestrator)

    assert result.exit_code == 0, result.output
    assert "pinned    SHA256:abc" in result.output
    mocks["scan"].assert_called_once_with("192.0.2.10", "ansible@jump.example")
    assert mocks["write"].call_args.args[2] == {"ed25519_public": _HK_PUBLIC}
    mocks["gen"].assert_not_called()


def _hk_instance(name: str) -> Any:
    from infrafoundry.core.provider import ResourceConfig

    return ResourceConfig(
        name=name,
        type="instance",
        provider="oci",
        config={"ssh_host_key": {"address": f"{name}.example.net"}},
        package_name="demo",
        package_path="oci/demo",
        package_secrets={},
    )


def test_host_keys_generates_for_an_undeployed_oci_instance(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    orchestrator = _hk_orchestrator(tmp_path, [_hk_instance("node-01")], deployed=set())

    result, mocks = _invoke_host_keys(cli_runner, orchestrator)

    assert result.exit_code == 0, result.output
    assert "generated SHA256:abc" in result.output
    assert mocks["write"].call_args.args[1] == "node-01"
    mocks["scan"].assert_not_called()


def test_host_keys_pins_a_deployed_oci_instance_locally(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    orchestrator = _hk_orchestrator(
        tmp_path, [_hk_instance("node-01")], deployed={"node-01"}, provider="oci"
    )

    result, mocks = _invoke_host_keys(cli_runner, orchestrator)

    assert result.exit_code == 0, result.output
    assert "pinned    SHA256:abc" in result.output
    mocks["scan"].assert_called_once_with("node-01.example.net", None)
    assert mocks["write"].call_args.args[2] == {"ed25519_public": _HK_PUBLIC}


def test_host_keys_skips_recorded_vms(cli_runner: CliRunner, tmp_path: Path) -> None:
    secrets = {"ssh_host_keys": {"vm-01": {"ed25519_public": _HK_PUBLIC}}}
    orchestrator = _hk_orchestrator(tmp_path, [_hk_vm("vm-01", secrets)], deployed={"vm-01"})

    result, mocks = _invoke_host_keys(cli_runner, orchestrator)

    assert result.exit_code == 0
    assert "skipped" in result.output
    mocks["write"].assert_not_called()


def test_host_keys_dry_run_writes_nothing(cli_runner: CliRunner, tmp_path: Path) -> None:
    orchestrator = _hk_orchestrator(
        tmp_path, [_hk_vm("vm-01", {}), _hk_vm("vm-02", {})], deployed={"vm-02"}
    )

    result, mocks = _invoke_host_keys(cli_runner, orchestrator, "--dry-run")

    assert result.exit_code == 0
    assert "would generate" in result.output
    assert "would pin" in result.output
    for name in ("write", "gen", "scan", "ensure"):
        mocks[name].assert_not_called()


def test_host_keys_refuses_regenerate_of_a_deployed_vm(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    secrets = {"ssh_host_keys": {"vm-01": {"ed25519_public": _HK_PUBLIC}}}
    orchestrator = _hk_orchestrator(tmp_path, [_hk_vm("vm-01", secrets)], deployed={"vm-01"})

    result, mocks = _invoke_host_keys(cli_runner, orchestrator, "--regenerate", "vm-01")

    assert result.exit_code != 0
    assert "refused" in result.output
    mocks["write"].assert_not_called()


def test_host_keys_unknown_regenerate_name_is_an_error(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    orchestrator = _hk_orchestrator(tmp_path, [_hk_vm("vm-01", {})], deployed=set())

    result, _ = _invoke_host_keys(cli_runner, orchestrator, "--regenerate", "nope")

    assert result.exit_code != 0
    assert "nope" in result.output


def test_host_keys_error_exits_non_zero_without_the_key(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    from infrafoundry.core.exceptions import SecretError

    orchestrator = _hk_orchestrator(tmp_path, [_hk_vm("vm-01", {})], deployed=set())
    with (
        patch("infrafoundry.cli.main._get_orchestrator", return_value=orchestrator),
        patch("infrafoundry.cli.main._load_env_credentials"),
        patch(f"{_STORE}.generate_keypair", return_value=(_HK_PRIVATE, _HK_PUBLIC)),
        patch(f"{_STORE}.ensure_secrets_file", return_value=False),
        patch(f"{_STORE}.write_entry", side_effect=SecretError("sops failed (exit 1)")),
    ):
        result = cli_runner.invoke(main, ["secrets", "host-keys", "--env", "dev"])

    assert result.exit_code != 0
    assert "failed" in result.output
    assert "SENTINEL" not in result.output


def test_host_keys_limits_to_a_package(cli_runner: CliRunner, tmp_path: Path) -> None:
    orchestrator = _hk_orchestrator(tmp_path, [_hk_vm("vm-01", {})], deployed=set())

    result, mocks = _invoke_host_keys(cli_runner, orchestrator, "--package", "other/pkg")

    assert result.exit_code == 0
    assert "nothing to do" in result.output
    mocks["write"].assert_not_called()


# --- secrets host-keys, OpenWrt devices (#1849) ---


def _openwrt_orchestrator(
    tmp_path: Path, devices: dict[str, Any] | None = None, secrets: dict[str, Any] | None = None
) -> Mock:
    from infrafoundry.core.config.models import EnvironmentConfig

    orchestrator = _hk_orchestrator(tmp_path, [], deployed=set())
    settings: dict[str, Any] = (
        {"primary": "office", "devices": devices}
        if devices is not None
        else {"address": "192.0.2.2"}
    )
    orchestrator.config_manager.load_environment.return_value = EnvironmentConfig(
        name="dev", provider_settings={"openwrt": settings}, secrets=secrets
    )
    return orchestrator


def _invoke_openwrt(cli_runner: CliRunner, orchestrator: Mock, *args: str) -> tuple[Any, Any]:
    """Run host-keys with ``load_settings`` reading the orchestrator's environment."""
    with patch("infrafoundry.providers.openwrt.settings.ConfigManager") as manager:
        manager.return_value.load_environment.return_value = (
            orchestrator.config_manager.load_environment.return_value
        )
        return _invoke_host_keys(cli_runner, orchestrator, *args)


def test_host_keys_pins_a_flat_openwrt_device(cli_runner: CliRunner, tmp_path: Path) -> None:
    result, mocks = _invoke_openwrt(cli_runner, _openwrt_orchestrator(tmp_path))

    assert result.exit_code == 0
    assert "pinned    openwrt openwrt SHA256:abc" in result.output
    mocks["scan"].assert_called_once_with("192.0.2.2", None, port=22)
    args, kwargs = mocks["write"].call_args
    assert args[1] == "openwrt" and args[2] == {"ed25519_public": _HK_PUBLIC}
    assert kwargs["index"] == '["ssh_host_keys"]["openwrt"]["openwrt"]'
    assert _HK_PUBLIC not in result.output


def test_host_keys_pins_each_device_and_skips_recorded(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    devices = {"office": {"address": "192.0.2.2"}, "travel": {"address": "198.51.100.2"}}
    secrets = {"ssh_host_keys": {"openwrt": {"office": {"ed25519_public": _HK_PUBLIC}}}}
    result, mocks = _invoke_openwrt(cli_runner, _openwrt_orchestrator(tmp_path, devices, secrets))

    assert result.exit_code == 0
    assert "skipped   openwrt office" in result.output
    assert "pinned    openwrt travel" in result.output
    mocks["scan"].assert_called_once_with("198.51.100.2", None, port=22)


def test_host_keys_regenerate_repins_a_recorded_device(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    devices = {"office": {"address": "192.0.2.2"}}
    secrets = {"ssh_host_keys": {"openwrt": {"office": {"ed25519_public": _HK_PUBLIC}}}}
    result, mocks = _invoke_openwrt(
        cli_runner,
        _openwrt_orchestrator(tmp_path, devices, secrets),
        "--regenerate",
        "office",
    )

    assert result.exit_code == 0
    assert "pinned    openwrt office" in result.output
    mocks["write"].assert_called_once()


def test_host_keys_package_filter_skips_devices(cli_runner: CliRunner, tmp_path: Path) -> None:
    result, mocks = _invoke_openwrt(
        cli_runner, _openwrt_orchestrator(tmp_path), "--package", "other"
    )

    assert "openwrt" not in result.output.replace("No VM or instance", "")
    mocks["scan"].assert_not_called()


def test_host_keys_dry_run_does_not_scan_devices(cli_runner: CliRunner, tmp_path: Path) -> None:
    result, mocks = _invoke_openwrt(cli_runner, _openwrt_orchestrator(tmp_path), "--dry-run")

    assert result.exit_code == 0 and "would pin" in result.output
    mocks["scan"].assert_not_called()
    mocks["write"].assert_not_called()


def test_host_keys_unreachable_device_fails_with_exit_1(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    from infrafoundry.core.exceptions import SecretError

    orchestrator = _openwrt_orchestrator(tmp_path)
    with (
        patch("infrafoundry.cli.main._get_orchestrator", return_value=orchestrator),
        patch("infrafoundry.cli.main._load_env_credentials"),
        patch(f"{_STORE}.scan_public_key", side_effect=SecretError("scan timed out")),
        patch(f"{_STORE}.ensure_secrets_file"),
        patch(f"{_STORE}.write_entry") as write,
        patch("infrafoundry.providers.openwrt.settings.ConfigManager") as manager,
    ):
        manager.return_value.load_environment.return_value = (
            orchestrator.config_manager.load_environment.return_value
        )
        result = cli_runner.invoke(main, ["secrets", "host-keys", "--env", "dev"])

    assert result.exit_code == 1
    assert "failed    openwrt openwrt: scan timed out" in result.output
    write.assert_not_called()


def test_host_keys_without_openwrt_is_unchanged(cli_runner: CliRunner, tmp_path: Path) -> None:
    orchestrator = _hk_orchestrator(tmp_path, [], deployed=set())
    result, mocks = _invoke_host_keys(cli_runner, orchestrator)

    assert "nothing to do" in result.output
    mocks["scan"].assert_not_called()


# --- secrets host-keys with a secret_store backend (#1868) ---

_BACKEND = "infrafoundry.core.generated_secrets.default_backend_factory"


def _bw_env_config(secrets: dict[str, Any] | None = None, settings: Any = None) -> Any:
    from infrafoundry.core.config.models import (
        BitwardenBackendConfig,
        EnvironmentConfig,
        SecretBackendsConfig,
        SecretStoreConfig,
    )

    return EnvironmentConfig(
        name="dev",
        secret_store=SecretStoreConfig(backend="bitwarden", item_prefix="if/"),
        secret_backends=SecretBackendsConfig(
            bitwarden=BitwardenBackendConfig(server="https://vault.example.com")
        ),
        provider_settings=settings or {},
        secrets=secrets,
    )


def _invoke_vault(
    cli_runner: CliRunner, orchestrator: Mock, backend: Any, *args: str
) -> tuple[Any, dict[str, Mock]]:
    """Run host-keys against a fake vault; ``load_settings`` reads the orchestrator's env."""
    with (
        patch(_BACKEND, return_value=backend),
        patch("infrafoundry.providers.openwrt.settings.ConfigManager") as manager,
    ):
        manager.return_value.load_environment.return_value = (
            orchestrator.config_manager.load_environment.return_value
        )
        return _invoke_host_keys(cli_runner, orchestrator, *args)


def test_host_keys_generate_into_the_vault_with_no_sops_call(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    from tests.unit.core.certs.fakes import FakeBackend

    backend = FakeBackend()
    orchestrator = _hk_orchestrator(tmp_path, [_hk_vm("vm-01", {})], deployed=set())
    orchestrator.config_manager.load_environment.return_value = _bw_env_config()

    result, mocks = _invoke_vault(cli_runner, orchestrator, backend)

    assert result.exit_code == 0, result.output
    assert "generated SHA256:abc" in result.output
    assert "SENTINEL" not in result.output
    name, fields, hidden, _notes = backend.writes[0]
    assert name == "if/dev/ssh-host-key/vm-01"
    assert fields == {"ed25519_private": _HK_PRIVATE, "ed25519_public": _HK_PUBLIC}
    assert hidden == ("ed25519_private",)
    mocks["write"].assert_not_called()
    mocks["ensure"].assert_not_called()


def test_host_keys_pin_an_openwrt_device_into_the_vault(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    from tests.unit.core.certs.fakes import FakeBackend

    backend = FakeBackend()
    orchestrator = _hk_orchestrator(tmp_path, [], deployed=set())
    orchestrator.config_manager.load_environment.return_value = _bw_env_config(
        settings={"openwrt": {"primary": "office", "devices": {"office": {"address": "192.0.2.2"}}}}
    )

    result, mocks = _invoke_vault(cli_runner, orchestrator, backend)

    assert result.exit_code == 0, result.output
    assert "pinned    openwrt office SHA256:abc" in result.output
    assert backend.writes[0][0] == "if/dev/ssh-host-key/openwrt/office"
    assert backend.writes[0][1] == {"ed25519_public": _HK_PUBLIC}
    mocks["write"].assert_not_called()
    assert _HK_PUBLIC not in result.output


def test_host_keys_skip_a_device_whose_key_is_in_the_vault(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    from tests.unit.core.certs.fakes import FakeBackend

    backend = FakeBackend()
    backend.items["if/dev/ssh-host-key/openwrt/office"] = {"ed25519_public": _HK_PUBLIC}
    orchestrator = _hk_orchestrator(tmp_path, [], deployed=set())
    orchestrator.config_manager.load_environment.return_value = _bw_env_config(
        settings={"openwrt": {"primary": "office", "devices": {"office": {"address": "192.0.2.2"}}}}
    )

    result, mocks = _invoke_vault(cli_runner, orchestrator, backend)

    assert result.exit_code == 0, result.output
    assert "skipped   openwrt office: key already recorded" in result.output
    mocks["scan"].assert_not_called()
    assert backend.writes == []


def test_host_keys_vault_write_failure_prints_failed_without_the_key(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    from tests.unit.core.certs.fakes import FakeBackend

    backend = FakeBackend()
    backend.error = RuntimeError("bw create item failed (exit 1)")
    orchestrator = _hk_orchestrator(tmp_path, [_hk_vm("vm-01", {})], deployed=set())
    orchestrator.config_manager.load_environment.return_value = _bw_env_config()

    result, _mocks = _invoke_vault(cli_runner, orchestrator, backend)

    assert result.exit_code == 1
    assert "failed    vm-01 (proxmox/demo)" in result.output
    assert "SENTINEL" not in result.output


def test_host_keys_refuse_names_shared_by_two_packages_with_a_vault(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    from tests.unit.core.certs.fakes import FakeBackend

    backend = FakeBackend()
    other = _hk_vm("vm-01", {})
    other.package_path = "proxmox/other"
    orchestrator = _hk_orchestrator(tmp_path, [_hk_vm("vm-01", {}), other], deployed=set())
    orchestrator.config_manager.load_environment.return_value = _bw_env_config()

    result, _mocks = _invoke_vault(cli_runner, orchestrator, backend)

    assert result.exit_code == 1
    assert result.output.count("refused   vm-01") == 2
    assert backend.writes == []


def test_host_keys_same_names_in_two_packages_are_fine_with_sops(
    cli_runner: CliRunner, tmp_path: Path
) -> None:
    other = _hk_vm("vm-01", {})
    other.package_path = "proxmox/other"
    orchestrator = _hk_orchestrator(tmp_path, [_hk_vm("vm-01", {}), other], deployed=set())

    result, mocks = _invoke_host_keys(cli_runner, orchestrator)

    assert result.exit_code == 0, result.output
    assert mocks["write"].call_count == 2
