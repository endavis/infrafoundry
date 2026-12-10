"""``secret://sops/`` works exactly like the deprecated ``secret://env_secrets/`` (#1884).

Each test is parametrized over both prefixes and covers a place that accepts them: provider
settings resolution, package variables, the Terraform secret bridge and the OPNsense managers.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest

from infrafoundry.cli.commands.infra._secret_sources import SourceStatus, collect_secret_sources
from infrafoundry.core.provider_mixins import collect_terraform_secret_vars, secret_ref_tf_var
from infrafoundry.core.validation import ValidationReport
from infrafoundry.core.validation_helpers import (
    report_package_variable_secret_problems,
    report_settings_secret_problems,
    resolved_env_or_report,
    validate_terraform_secrets_references,
)
from infrafoundry.providers.host import HostProvider
from infrafoundry.providers.opnsense.components.virtual_ip import VirtualIPManager
from infrafoundry.secrets.backends.bitwarden import close_bitwarden_sessions
from infrafoundry.secrets.environment import (
    provider_settings_secret_problems,
    resolve_secret_settings,
    resolved_provider_settings,
)
from infrafoundry.secrets.resolver import SecretResolutionError
from tests.unit.core.test_secret_uri_bridges import SOPS_VALUE, _Harness, make_env, res
from tests.unit.providers.opnsense.test_virtual_ip_manager import (
    CONFIG_MANAGER_PATH,
    SERVICE_PATH,
    Diff,
    _make_service_mock,
    _patch_config_manager,
    _resource,
)
from tests.unit.secrets.bw_stub import StubBw, install_stub
from tests.unit.secrets.test_settings_resolution import make_env as make_settings_env

PREFIXES = pytest.mark.parametrize("prefix", ["sops", "env_secrets"])


@pytest.fixture(autouse=True)
def _close_sessions() -> Iterator[None]:
    close_bitwarden_sessions()
    yield
    close_bitwarden_sessions()


@pytest.fixture
def stub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> StubBw:
    return install_stub(tmp_path, monkeypatch)


class TestSettingsResolution:
    @PREFIXES
    def test_resolves_nested_value(self, prefix: str) -> None:
        env = make_settings_env({})
        uri = f"secret://{prefix}/db/password"
        out = resolve_secret_settings(env, {"a": {"b": [uri]}})
        assert out == {"a": {"b": ["from-sops"]}}

    @PREFIXES
    def test_provider_accessor(self, prefix: str) -> None:
        env = make_settings_env({"opnsense": {"api_key": f"secret://{prefix}/db/password"}})
        assert resolved_provider_settings(env, "opnsense") == {"api_key": "from-sops"}

    @PREFIXES
    def test_missing_names_uri_not_value(self, prefix: str) -> None:
        uri = f"secret://{prefix}/db/missing"
        with pytest.raises(SecretResolutionError) as exc:
            resolve_secret_settings(make_settings_env({}), {"x": uri})
        assert uri in str(exc.value)
        assert "from-sops" not in str(exc.value)

    @PREFIXES
    def test_offline_problems(self, prefix: str) -> None:
        present = f"secret://{prefix}/db/password"
        missing = f"secret://{prefix}/db/nope"
        env = make_settings_env({"tailscale": {"ok": present, "bad": missing}})
        problems = provider_settings_secret_problems(env, "tailscale")
        assert len(problems) == 1
        assert "provider_settings.tailscale.bad:" in problems[0]
        assert provider_settings_secret_problems(env, "tailscale", check_presence=False) == []

    @PREFIXES
    def test_report_and_resolved_env(self, prefix: str) -> None:
        env = make_settings_env({"oci": {"k": f"secret://{prefix}/db/password"}})
        report = ValidationReport()
        report_settings_secret_problems(env, "oci", report)
        assert not report.has_errors()
        resolved = resolved_env_or_report(env, "oci", report)
        assert resolved is not None
        assert resolved.provider_settings["oci"]["k"] == "from-sops"


class TestPackageVariables:
    @staticmethod
    def _run(uri: str, **config: str) -> ValidationReport:
        from tests.unit.core.test_package_variable_secret_uris import _res

        report = ValidationReport()
        report_package_variable_secret_problems(
            make_env(), [_res("a", {"pw": uri}, **config)], report
        )
        return report

    @PREFIXES
    def test_present_passes(self, prefix: str) -> None:
        assert not self._run(f"secret://{prefix}/db/password").has_errors()

    @PREFIXES
    def test_missing_errors(self, prefix: str) -> None:
        uri = f"secret://{prefix}/db/missing"
        report = self._run(uri)
        assert report.has_errors()
        assert uri in report.results[-1].message

    @PREFIXES
    def test_embedded_use_warns(self, prefix: str) -> None:
        uri = f"secret://{prefix}/db/password"
        report = self._run(uri, script=f"export X={uri}")
        assert not report.has_errors()
        assert report.has_warnings()


class TestTerraformSecrets:
    @PREFIXES
    def test_variable_naming_and_declaration(self, prefix: str) -> None:
        uri = f"secret://{prefix}/db/password"
        name = f"secret_{prefix}_db_password"
        assert secret_ref_tf_var(uri) == name
        assert collect_terraform_secret_vars([res("a", [uri])]) == [{"name": name, "source": uri}]

    @PREFIXES
    def test_env_var_build(self, prefix: str, stub: StubBw) -> None:
        uri = f"secret://{prefix}/db/password"
        out = _Harness()._build_terraform_secret_env_vars(make_env(), [res("a", [uri])])
        assert out == {f"TF_VAR_secret_{prefix}_db_password": SOPS_VALUE}
        assert stub.calls() == []

    @PREFIXES
    def test_validator_present_and_missing(self, prefix: str) -> None:
        def run(uri: str) -> ValidationReport:
            report = ValidationReport()
            validate_terraform_secrets_references("test", [res("a", [uri])], make_env(), report)
            return report

        assert not run(f"secret://{prefix}/db/password").has_errors()
        missing = f"secret://{prefix}/db/missing"
        report = run(missing)
        assert report.has_errors()
        assert missing in report.results[-1].message

    @PREFIXES
    def test_doctor_sources(self, prefix: str) -> None:
        env = make_env()
        rows = collect_secret_sources(
            [res("a", [f"secret://{prefix}/db/password", f"secret://{prefix}/db/missing"])],
            "test",
            lambda: env.secrets,
            env_config=lambda: env,
        )
        assert [r.status for r in rows] == [SourceStatus.RESOLVED, SourceStatus.UNRESOLVED]
        assert rows[0].source == "envs/test/secrets.yaml"

    @PREFIXES
    def test_host_tailscale_auth(self, prefix: str, tmp_path: Path) -> None:
        provider = HostProvider(tmp_path / "envs", tmp_path / "output")
        provider.set_environment("test")
        with patch.object(HostProvider, "_load_environment_config", return_value=make_env()):
            value = provider.resolve_tailscale_auth(f"secret://{prefix}/db/password")
        assert value == SOPS_VALUE


class TestOpnsenseResolution:
    @PREFIXES
    def test_virtual_ip_password_resolved(self, prefix: str, tmp_path: Path) -> None:
        secrets = {"opnsense": {"carp_passwords": {"lan_carp_1": "s3kr1t-carp-pass"}}}
        uri = f"secret://{prefix}/opnsense/carp_passwords/lan_carp_1"
        resources = [_resource("lan-carp", mode="carp", extras={"vhid": "1", "password": uri})]
        service_mock = _make_service_mock(diff=Diff(adds=[]))
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(CONFIG_MANAGER_PATH, _patch_config_manager(secrets=secrets)),
        ):
            svc_cls.from_environment.return_value = service_mock
            VirtualIPManager(tmp_path).plan("test-env", resources)
        desired = service_mock.compute_diff.call_args.args[0]
        assert desired[0].password == "s3kr1t-carp-pass"

    @PREFIXES
    def test_virtual_ip_missing_secret_raises(self, prefix: str, tmp_path: Path) -> None:
        uri = f"secret://{prefix}/opnsense/carp_passwords/MISSING"
        resources = [_resource("lan-carp", mode="carp", extras={"vhid": "1", "password": uri})]
        with (
            patch(SERVICE_PATH) as svc_cls,
            patch(CONFIG_MANAGER_PATH, _patch_config_manager(secrets={"opnsense": {}})),
        ):
            svc_cls.from_environment.return_value = _make_service_mock()
            with pytest.raises(SecretResolutionError):
                VirtualIPManager(tmp_path).plan("test-env", resources)
