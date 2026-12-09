"""The orchestrator tells each provider which providers share the state (#1464)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from infrafoundry.core.config import ConfigManager
from infrafoundry.core.config.backend_config import BackendConfig
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.exceptions import InvalidConfigurationError, ProviderFilterError
from infrafoundry.core.orchestrator import Orchestrator
from infrafoundry.core.provider import ResourceConfig


def _backend(pin: str | None = None) -> BackendConfig:
    return BackendConfig(
        type="s3",  # type: ignore[arg-type]
        s3={"bucket": "example-tfstate", "key": "dev/terraform.tfstate", "region": "r"},  # type: ignore[arg-type]
        bare_key_provider=pin,
    )


def _orchestrator(tmp_path: Path, provider_ids: list[str], backend: BackendConfig | None) -> Any:
    config_manager = Mock(spec=ConfigManager)
    config_manager.base_dir = tmp_path
    config_manager.get_all_resources_all_providers.return_value = [
        ResourceConfig(name=f"r-{i}", type="t", provider=pid, config={})
        for i, pid in enumerate(provider_ids)
    ]
    config_manager.get_package_events.return_value = {}
    config_manager.load_environment.return_value = EnvironmentConfig(name="dev", backend=backend)
    orchestrator = Orchestrator(config_manager=config_manager, output_dir=tmp_path / "out")
    orchestrator.providers = {pid: Mock(renders_terraform_backend=True) for pid in provider_ids}
    return orchestrator


BARE_KEY = "dev/terraform.tfstate"
DERIVED_KEY = "dev/opnsense@fw-b/terraform.tfstate"


def _record(tmp_path: Path, pid: str, key: str, type_: str = "s3") -> None:
    state = tmp_path / "out" / "dev" / "terraform" / pid / ".terraform" / "terraform.tfstate"
    state.parent.mkdir(parents=True)
    backend = {
        "type": type_,
        "config": {"bucket": "example-tfstate", "key": key, "region": "r"},
    }
    state.write_text(json.dumps({"version": 3, "backend": backend}), encoding="utf-8")


def test_peers_are_set_and_warning_emitted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    warnings_file = tmp_path / "warnings.jsonl"
    monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
    _record(tmp_path, "opnsense@fw-b", BARE_KEY)
    orchestrator = _orchestrator(tmp_path, ["opnsense", "opnsense@fw-b"], _backend())
    orchestrator.console = Mock()
    with caplog.at_level(logging.WARNING):
        orchestrator._load_resources("dev")
    for provider in orchestrator.providers.values():
        assert provider.backend_peer_ids == {"opnsense", "opnsense@fw-b"}
    lines = warnings_file.read_text().splitlines()
    assert len(lines) == 1
    assert "opnsense@fw-b" in lines[0]
    assert DERIVED_KEY in lines[0]
    assert "terraform init -migrate-state" in lines[0]
    orchestrator.console.print.assert_called_once()
    assert "Warning" in orchestrator.console.print.call_args.args[0]
    assert not [r for r in caplog.records if "opnsense@fw-b" in r.getMessage()]


def test_warning_is_shown_once_per_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    warnings_file = tmp_path / "warnings.jsonl"
    monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
    _record(tmp_path, "opnsense@fw-b", BARE_KEY)
    orchestrator = _orchestrator(tmp_path, ["opnsense", "opnsense@fw-b"], _backend())
    orchestrator.console = Mock()
    orchestrator._load_resources("dev")
    orchestrator._load_resources("dev")
    assert len(warnings_file.read_text().splitlines()) == 1
    orchestrator.console.print.assert_called_once()


@pytest.mark.parametrize(
    ("key", "type_"),
    [(None, "s3"), (BARE_KEY, "local"), (DERIVED_KEY, "s3")],
    ids=["never-initialised", "local-only", "already-derived"],
)
def test_no_warning_without_remote_state_at_the_bare_location(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str | None, type_: str
) -> None:
    warnings_file = tmp_path / "warnings.jsonl"
    monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
    if key is not None:
        _record(tmp_path, "opnsense@fw-b", key, type_)
    orchestrator = _orchestrator(tmp_path, ["opnsense", "opnsense@fw-b"], _backend())
    orchestrator.console = Mock()
    orchestrator._load_resources("dev")
    assert not warnings_file.exists()
    orchestrator.console.print.assert_not_called()


SOLO_DERIVED_KEY = "dev/opnsense/terraform.tfstate"


def test_warning_when_the_peer_set_shrinks_to_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    warnings_file = tmp_path / "warnings.jsonl"
    monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
    _record(tmp_path, "opnsense", SOLO_DERIVED_KEY)
    orchestrator = _orchestrator(tmp_path, ["opnsense"], _backend())
    orchestrator.console = Mock()
    orchestrator._load_resources("dev")
    orchestrator._load_resources("dev")
    lines = warnings_file.read_text().splitlines()
    assert len(lines) == 1
    assert SOLO_DERIVED_KEY in lines[0]
    assert BARE_KEY in lines[0]
    orchestrator.console.print.assert_called_once()


def test_warning_for_a_newly_pinned_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    warnings_file = tmp_path / "warnings.jsonl"
    monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
    _record(tmp_path, "opnsense@fw-b", DERIVED_KEY)
    orchestrator = _orchestrator(tmp_path, ["opnsense", "opnsense@fw-b"], _backend("opnsense@fw-b"))
    orchestrator.console = Mock()
    orchestrator._load_resources("dev")
    lines = warnings_file.read_text().splitlines()
    assert len(lines) == 1
    assert "bare_key_provider" in lines[0]


@pytest.mark.parametrize(
    ("key", "type_"),
    [(None, "s3"), (BARE_KEY, "s3"), (SOLO_DERIVED_KEY, "local")],
    ids=["never-initialised", "at-bare-key", "local-only"],
)
def test_no_warning_for_a_single_provider_without_derived_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str | None, type_: str
) -> None:
    warnings_file = tmp_path / "warnings.jsonl"
    monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
    if key is not None:
        _record(tmp_path, "opnsense", key, type_)
    orchestrator = _orchestrator(tmp_path, ["opnsense"], _backend())
    orchestrator.console = Mock()
    orchestrator._load_resources("dev")
    assert not warnings_file.exists()
    orchestrator.console.print.assert_not_called()


def test_no_warning_for_single_provider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    warnings_file = tmp_path / "warnings.jsonl"
    monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
    orchestrator = _orchestrator(tmp_path, ["opnsense"], _backend())
    orchestrator._load_resources("dev")
    assert not warnings_file.exists()


def test_no_warning_for_the_pinned_provider_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    warnings_file = tmp_path / "warnings.jsonl"
    monkeypatch.setenv("INFRAFOUNDRY_WARNINGS_FILE", str(warnings_file))
    _record(tmp_path, "opnsense@fw-b", BARE_KEY)
    orchestrator = _orchestrator(tmp_path, ["opnsense", "opnsense@fw-b"], _backend("opnsense"))
    orchestrator._load_resources("dev")
    assert len(warnings_file.read_text().splitlines()) == 1


def test_invalid_pin_fails_loading(tmp_path: Path) -> None:
    orchestrator = _orchestrator(tmp_path, ["opnsense"], _backend("missing"))
    with pytest.raises(InvalidConfigurationError):
        orchestrator._load_resources("dev")


def test_no_backend_sets_peers_without_warning(tmp_path: Path) -> None:
    orchestrator = _orchestrator(tmp_path, ["opnsense", "opnsense@fw-b"], None)
    orchestrator._load_resources("dev")
    assert orchestrator.providers["opnsense"].backend_peer_ids == {"opnsense", "opnsense@fw-b"}


def test_two_opnsense_instances_render_different_keys(tmp_path: Path) -> None:
    import yaml

    from infrafoundry.providers.opnsense import OPNsenseProvider

    cfg = tmp_path / "cfg"
    (cfg / "dev").mkdir(parents=True)
    (cfg / "dev" / "settings.yaml").write_text(
        yaml.dump(
            {
                "name": "dev",
                "backend": {
                    "type": "s3",
                    "s3": {
                        "bucket": "example-tfstate",
                        "key": "dev/terraform.tfstate",
                        "region": "us-east-1",
                    },
                },
            }
        )
    )
    keys = []
    for firewall in (None, "fw-b"):
        provider = OPNsenseProvider(config_dir=cfg, output_dir=tmp_path / "out", firewall=firewall)
        provider.set_environment("dev")
        provider.backend_peer_ids = frozenset({"opnsense", "opnsense@fw-b"})
        out = tmp_path / "out" / "dev" / "terraform" / provider.name
        out.mkdir(parents=True)
        assert provider.render_backend()
        text = (out / "backend.tf").read_text()
        keys.append(next(line for line in text.splitlines() if line.strip().startswith("key")))
    assert keys[0] != keys[1]
    assert "opnsense@fw-b" in keys[1]


def test_backend_providers_returns_all_with_environment_set(tmp_path: Path) -> None:
    orchestrator = _orchestrator(tmp_path, ["opnsense@fw-b", "opnsense"], _backend())
    selected = orchestrator.backend_providers("dev")
    assert list(selected) == ["opnsense", "opnsense@fw-b"]
    for provider in selected.values():
        provider.set_environment.assert_called_once_with("dev")
        assert provider.backend_peer_ids == {"opnsense", "opnsense@fw-b"}


def test_backend_providers_filter_keeps_the_full_peer_set(tmp_path: Path) -> None:
    orchestrator = _orchestrator(tmp_path, ["opnsense", "opnsense@fw-b"], _backend())
    selected = orchestrator.backend_providers("dev", ["opnsense@fw-b"])
    assert list(selected) == ["opnsense@fw-b"]
    assert selected["opnsense@fw-b"].backend_peer_ids == {"opnsense", "opnsense@fw-b"}


def test_backend_providers_unknown_filter_raises(tmp_path: Path) -> None:
    orchestrator = _orchestrator(tmp_path, ["opnsense"], _backend())
    with pytest.raises(ProviderFilterError):
        orchestrator.backend_providers("dev", ["nope"])


def test_backend_providers_excludes_providers_without_a_backend(tmp_path: Path) -> None:
    orchestrator = _orchestrator(tmp_path, ["opnsense", "mikrotik"], _backend())
    orchestrator.providers["mikrotik"].renders_terraform_backend = False
    assert list(orchestrator.backend_providers("dev")) == ["opnsense"]
    with pytest.raises(ProviderFilterError):
        orchestrator.backend_providers("dev", ["mikrotik"])
