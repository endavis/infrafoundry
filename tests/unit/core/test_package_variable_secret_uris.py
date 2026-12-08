"""Tests for ``secret://`` URIs as package variables: validator and loader (#1852)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.config.blueprint_resolver import BlueprintResolver
from infrafoundry.core.config.package_loader import PackageLoader
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationReport
from infrafoundry.core.validation_helpers import report_package_variable_secret_problems
from infrafoundry.secrets.backends.bitwarden import close_bitwarden_sessions
from tests.unit.core.test_secret_uri_bridges import (
    SOPS_URI,
    VAULT_URI,
    make_env,
)
from tests.unit.secrets.bw_stub import StubBw, install_stub
from tests.unit.test_package_loader import _create_blueprint, _create_package


@pytest.fixture(autouse=True)
def _close_sessions() -> Iterator[None]:
    close_bitwarden_sessions()
    yield
    close_bitwarden_sessions()


@pytest.fixture
def stub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> StubBw:
    return install_stub(tmp_path, monkeypatch)


def _res(
    name: str, variables: dict[str, Any], package: str = "pkg", **config: Any
) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="vm",
        provider="test",
        config=config,
        package_name=package,
        package_variables=variables,
    )


def _run(env: Any, resources: list[ResourceConfig]) -> ValidationReport:
    report = ValidationReport()
    report_package_variable_secret_problems(env, resources, report)
    return report


class TestValidator:
    def test_present_env_secrets_uri_passes(self) -> None:
        report = _run(make_env(), [_res("a", {"pw": SOPS_URI})])
        assert not report.has_errors()

    def test_missing_env_secrets_uri_errors(self) -> None:
        uri = "secret://env_secrets/db/missing"
        report = _run(make_env(), [_res("a", {"pw": uri})])
        assert report.has_errors()
        message = report.results[-1].message
        assert "pkg" in message
        assert "pw" in message
        assert uri in message

    def test_bitwarden_configured_passes_without_bw(self, stub: StubBw) -> None:
        assert not _run(make_env(), [_res("a", {"pw": VAULT_URI})]).has_errors()
        assert stub.calls() == []

    def test_bitwarden_not_configured_errors(self, stub: StubBw) -> None:
        report = _run(make_env(vault=False), [_res("a", {"pw": VAULT_URI})])
        assert report.has_errors()
        assert stub.calls() == []

    def test_malformed_bitwarden_uri_errors(self) -> None:
        assert _run(make_env(), [_res("a", {"pw": "secret://bitwarden"})]).has_errors()

    def test_env_backend_errors(self) -> None:
        assert _run(make_env(), [_res("a", {"pw": "secret://env/X"})]).has_errors()

    def test_embedded_use_warns(self) -> None:
        resource = _res("a", {"pw": SOPS_URI}, script=f"export X={SOPS_URI}")
        report = _run(make_env(), [resource])
        assert not report.has_errors()
        assert report.has_warnings()
        assert SOPS_URI in report.results[-1].message

    def test_whole_value_use_does_not_warn(self) -> None:
        report = _run(make_env(), [_res("a", {"pw": SOPS_URI}, password=SOPS_URI)])
        assert not report.has_errors()
        assert not report.has_warnings()

    def test_two_resources_report_once(self) -> None:
        uri = "secret://env_secrets/db/missing"
        report = _run(make_env(), [_res("a", {"pw": uri}), _res("b", {"pw": uri})])
        assert len([r for r in report.results if not r.passed]) == 1

    def test_non_uri_variables_ignored(self) -> None:
        report = _run(make_env(), [_res("a", {"x": "plain", "y": ["secret://env_secrets/a/b"]})])
        assert report.results == []


class TestLoaderRendersUriUnchanged:
    def test_template_gets_raw_uri(self, tmp_path: Path) -> None:
        resolver = BlueprintResolver(tmp_path)
        resolver.blueprints_dir = tmp_path / "blueprints"
        _create_blueprint(
            tmp_path,
            "uri-bp",
            {"name": "uri-bp", "defaults": {}, "resources": ["vm.yaml"]},
            {"vm.yaml": "vm:\n  - name: web\n    password: {{ pw }}\n    again: {{ b }}\n"},
        )
        loader = PackageLoader(tmp_path, blueprint_resolver=resolver)
        pkg_dir = _create_package(
            tmp_path,
            "dev",
            "proxmox",
            "uri-pkg",
            {"name": "uri-pkg", "blueprint": "uri-bp", "variables": {"b": "{{ pw }}"}},
            {"secrets.yaml": "variables:\n  pw: secret://bitwarden/Item/password\n"},
        )

        resources, _, variables = loader.load_package(pkg_dir, "proxmox", "dev")

        assert variables["pw"] == "secret://bitwarden/Item/password"
        assert resources[0].config["password"] == "secret://bitwarden/Item/password"
        assert resources[0].config["again"] == "secret://bitwarden/Item/password"
