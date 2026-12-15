"""Integration tests for the secrets→TF_VAR_* bridge.

Phase 1 of issue #212. Verifies the end-to-end flow:

    EnvironmentConfig(secrets=...) + ResourceConfig(terraform_secrets=...)
        --[build_terraform_env_vars]-->
            {"TF_VAR_<sanitized>": "<plaintext>"}

The validator path is also covered: a resource that references an
unknown dotted secret key must produce a clear validation error rather
than silently returning an empty value at terraform invocation time.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.provider_mixins import (
    TerraformGeneratorMixin,
    collect_terraform_secret_vars,
    sanitize_secret_ref_to_tf_var,
    secret_ref_tf_var,
)
from infrafoundry.core.validation import ValidationReport
from infrafoundry.core.validation_helpers import validate_terraform_secrets_references

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _BridgeHarness(TerraformGeneratorMixin):
    """Minimal mixin host that lets us call ``build_terraform_env_vars``.

    The mixin's only env-config dependency is its ``_load_environment_config``
    helper, which we override to inject a synthetic env. That keeps the test
    free of filesystem and SOPS dependencies.
    """

    name = "test"

    def __init__(self, env_config: EnvironmentConfig | None) -> None:
        self.config_dir = Path("/nonexistent")
        self.terraform_dir = Path("/nonexistent/terraform")
        self._env_config = env_config

    def _load_environment_config(self) -> EnvironmentConfig | None:
        return self._env_config

    def _write_terraform_file(self, filename: str, content: str) -> None:  # pragma: no cover
        raise AssertionError("Should not be called in these tests")


def _make_env(
    *, secrets: dict[str, Any] | None = None, provider_settings: dict[str, Any] | None = None
) -> EnvironmentConfig:
    """Build a minimal EnvironmentConfig with optional secrets/settings."""
    return EnvironmentConfig(
        name="test",
        provider_settings=provider_settings or {},
        secrets=secrets,
    )


def _resource(name: str, terraform_secrets: list[str] | None = None) -> ResourceConfig:
    config: dict[str, Any] = {}
    if terraform_secrets is not None:
        config["terraform_secrets"] = terraform_secrets
    return ResourceConfig(name=name, type="instance", provider="test", config=config)


# ---------------------------------------------------------------------------
# sanitize_secret_ref_to_tf_var
# ---------------------------------------------------------------------------


class TestSanitization:
    """Sanitization rules for dotted secret refs → TF variable names."""

    def test_basic(self) -> None:
        assert (
            sanitize_secret_ref_to_tf_var("tailscale.oauth_client_secret")
            == "tailscale_oauth_client_secret"
        )

    def test_lowercases(self) -> None:
        assert sanitize_secret_ref_to_tf_var("Tailscale.OAuthSecret") == "tailscale_oauthsecret"

    def test_deeply_nested(self) -> None:
        assert sanitize_secret_ref_to_tf_var("a.b.c.d") == "a_b_c_d"

    def test_rejects_leading_digit(self) -> None:
        with pytest.raises(ValueError, match="not a valid Terraform variable name"):
            sanitize_secret_ref_to_tf_var("1bad.key")

    def test_rejects_special_chars(self) -> None:
        with pytest.raises(ValueError, match="not a valid Terraform variable name"):
            sanitize_secret_ref_to_tf_var("bad-key.x")


# ---------------------------------------------------------------------------
# build_terraform_env_vars resource secrets path
# ---------------------------------------------------------------------------


class TestBuildTerraformEnvVarsSecrets:
    """Resource ``terraform_secrets`` are resolved into ``TF_VAR_*`` entries."""

    def test_no_resources_no_secret_vars(self) -> None:
        env = _make_env(secrets={"tailscale": {"oauth_client_secret": "abc"}})
        harness = _BridgeHarness(env)

        result = harness.build_terraform_env_vars(provider_name="test", mapping={}, resources=None)
        assert result == {}

    def test_resource_without_terraform_secrets_emits_nothing(self) -> None:
        env = _make_env(secrets={"tailscale": {"oauth_client_secret": "abc"}})
        harness = _BridgeHarness(env)

        result = harness.build_terraform_env_vars(
            provider_name="test",
            mapping={},
            resources=[_resource("vm-1")],
        )
        assert result == {}

    def test_single_secret_reference_emits_tf_var(self) -> None:
        env = _make_env(secrets={"tailscale": {"oauth_client_secret": "abc-secret"}})
        harness = _BridgeHarness(env)

        result = harness.build_terraform_env_vars(
            provider_name="test",
            mapping={},
            resources=[_resource("vm-1", terraform_secrets=["tailscale.oauth_client_secret"])],
        )
        assert result == {"TF_VAR_tailscale_oauth_client_secret": "abc-secret"}

    def test_multiple_resources_dedupe_secret_refs(self) -> None:
        env = _make_env(
            secrets={
                "tailscale": {
                    "oauth_client_id": "id-value",
                    "oauth_client_secret": "secret-value",
                }
            }
        )
        harness = _BridgeHarness(env)

        result = harness.build_terraform_env_vars(
            provider_name="test",
            mapping={},
            resources=[
                _resource(
                    "vm-1",
                    terraform_secrets=[
                        "tailscale.oauth_client_id",
                        "tailscale.oauth_client_secret",
                    ],
                ),
                _resource(
                    "vm-2",
                    terraform_secrets=[
                        "tailscale.oauth_client_id",  # duplicate
                    ],
                ),
            ],
        )
        assert result == {
            "TF_VAR_tailscale_oauth_client_id": "id-value",
            "TF_VAR_tailscale_oauth_client_secret": "secret-value",
        }

    def test_unknown_secret_raises_keyerror(self) -> None:
        env = _make_env(secrets={"tailscale": {"oauth_client_id": "id"}})
        harness = _BridgeHarness(env)

        with pytest.raises(KeyError, match=r"tailscale\.oauth_client_secret"):
            harness.build_terraform_env_vars(
                provider_name="test",
                mapping={},
                resources=[_resource("vm-1", terraform_secrets=["tailscale.oauth_client_secret"])],
            )

    def test_secret_ref_with_no_secrets_loaded_raises(self) -> None:
        env = _make_env(secrets=None)
        harness = _BridgeHarness(env)

        with pytest.raises(KeyError, match=r"tailscale\.oauth_client_secret"):
            harness.build_terraform_env_vars(
                provider_name="test",
                mapping={},
                resources=[_resource("vm-1", terraform_secrets=["tailscale.oauth_client_secret"])],
            )

    def test_provider_settings_and_secrets_coexist(self) -> None:
        env = _make_env(
            provider_settings={"test": {"api_url": "https://api.example.com"}},
            secrets={"tailscale": {"auth_key": "tskey-xyz"}},
        )
        harness = _BridgeHarness(env)

        result = harness.build_terraform_env_vars(
            provider_name="test",
            mapping={"api_url": "test_api_url"},
            resources=[_resource("vm-1", terraform_secrets=["tailscale.auth_key"])],
        )
        assert result == {
            "TF_VAR_test_api_url": "https://api.example.com",
            "TF_VAR_tailscale_auth_key": "tskey-xyz",
        }

    def test_collect_terraform_secret_refs_rejects_non_list(self) -> None:
        bad = ResourceConfig(
            name="vm-1",
            type="instance",
            provider="test",
            config={"terraform_secrets": "not-a-list"},
        )
        with pytest.raises(TypeError, match="non-list"):
            TerraformGeneratorMixin.collect_terraform_secret_refs([bad])

    def test_collect_terraform_secret_refs_rejects_non_string_entries(self) -> None:
        bad = ResourceConfig(
            name="vm-1",
            type="instance",
            provider="test",
            config={"terraform_secrets": ["ok.path", 42]},
        )
        with pytest.raises(TypeError, match="non-string"):
            TerraformGeneratorMixin.collect_terraform_secret_refs([bad])


# ---------------------------------------------------------------------------
# validate_terraform_secrets_references
# ---------------------------------------------------------------------------


class TestTerraformSecretsValidator:
    """Validator surfaces missing/invalid refs as ValidationReport entries."""

    def test_resource_without_terraform_secrets_is_skipped(self) -> None:
        env = _make_env(secrets={"tailscale": {"auth_key": "x"}})
        report = ValidationReport()

        validate_terraform_secrets_references("test", [_resource("vm-1")], env, report)

        # No checks should have been added.
        assert all("terraform_secrets" not in c.check_name for c in report.results)

    def test_valid_reference_passes(self) -> None:
        env = _make_env(secrets={"tailscale": {"oauth_client_secret": "abc"}})
        report = ValidationReport()

        validate_terraform_secrets_references(
            "test",
            [_resource("vm-1", terraform_secrets=["tailscale.oauth_client_secret"])],
            env,
            report,
        )

        matching = [c for c in report.results if "terraform_secrets" in c.check_name]
        assert len(matching) == 1
        assert matching[0].passed is True

    def test_missing_reference_fails(self) -> None:
        env = _make_env(secrets={"tailscale": {"oauth_client_id": "id"}})
        report = ValidationReport()

        validate_terraform_secrets_references(
            "test",
            [_resource("vm-1", terraform_secrets=["tailscale.oauth_client_secret"])],
            env,
            report,
        )

        matching = [c for c in report.results if "terraform_secrets" in c.check_name]
        assert len(matching) == 1
        assert matching[0].passed is False
        assert "tailscale.oauth_client_secret" in matching[0].message

    def test_non_list_terraform_secrets_fails(self) -> None:
        env = _make_env(secrets={"tailscale": {"auth_key": "x"}})
        report = ValidationReport()
        bad = ResourceConfig(
            name="vm-1",
            type="instance",
            provider="test",
            config={"terraform_secrets": "tailscale.auth_key"},  # string, not list
        )

        validate_terraform_secrets_references("test", [bad], env, report)

        matching = [c for c in report.results if "terraform_secrets" in c.check_name]
        assert len(matching) == 1
        assert matching[0].passed is False
        assert "non-list" in matching[0].message

    def test_non_string_entry_fails(self) -> None:
        env = _make_env(secrets={"tailscale": {"auth_key": "x"}})
        report = ValidationReport()
        bad = ResourceConfig(
            name="vm-1",
            type="instance",
            provider="test",
            config={"terraform_secrets": ["tailscale.auth_key", 99]},
        )

        validate_terraform_secrets_references("test", [bad], env, report)

        matching = [c for c in report.results if "terraform_secrets" in c.check_name]
        assert len(matching) == 1
        assert matching[0].passed is False
        assert "non-string" in matching[0].message


# ---------------------------------------------------------------------------
# build_terraform_env_vars provider-settings secret:// resolution (#870)
# ---------------------------------------------------------------------------


class TestResolveSecretUris:
    """Settings ``secret://env_secrets/...`` URIs resolve by default (#870, #1594)."""

    _SECRET = "sentinel-client-secret-870"  # pragma: allowlist secret

    def _env(self, secrets: dict[str, Any] | None) -> EnvironmentConfig:
        return _make_env(
            provider_settings={
                "test": {
                    "client_id": "secret://env_secrets/test/client_id",
                    "client_secret": "secret://env_secrets/test/client_secret",
                    "tailnet": "-",
                }
            },
            secrets=secrets,
        )

    def test_default_resolves_uri(self) -> None:
        harness = _BridgeHarness(self._env({"test": {"client_id": "id-1"}}))
        result = harness.build_terraform_env_vars(
            provider_name="test", mapping={"client_id": "test_client_id"}
        )
        assert result == {"TF_VAR_test_client_id": "id-1"}

    def test_resolve_secret_uris_kwarg_is_gone(self) -> None:
        harness = _BridgeHarness(self._env({"test": {"client_id": "id-1"}}))
        with pytest.raises(TypeError):
            harness.build_terraform_env_vars(  # type: ignore[call-arg]
                provider_name="test",
                mapping={"client_id": "test_client_id"},
                resolve_secret_uris=True,
            )

    def test_enabled_resolves_against_secrets(self) -> None:
        harness = _BridgeHarness(
            self._env({"test": {"client_id": "id-1", "client_secret": self._SECRET}})
        )
        result = harness.build_terraform_env_vars(
            provider_name="test",
            mapping={
                "client_id": "test_client_id",
                "client_secret": "test_client_secret",
                "tailnet": "test_tailnet",
            },
        )
        assert result == {
            "TF_VAR_test_client_id": "id-1",
            "TF_VAR_test_client_secret": self._SECRET,
            "TF_VAR_test_tailnet": "-",
        }

    def test_unknown_path_error_names_uri_not_values(self) -> None:
        from infrafoundry.secrets.resolver import SecretResolutionError

        harness = _BridgeHarness(self._env({"test": {"client_id": "id-1", "other": self._SECRET}}))
        with pytest.raises(SecretResolutionError) as excinfo:
            harness.build_terraform_env_vars(
                provider_name="test",
                mapping={"client_secret": "test_client_secret"},
            )
        assert "client_secret" in str(excinfo.value)
        assert self._SECRET not in str(excinfo.value)

    def test_none_secrets_still_allows_plaintext(self) -> None:
        env = _make_env(
            provider_settings={"test": {"tailnet": "example.com"}},
            secrets=None,
        )
        result = _BridgeHarness(env).build_terraform_env_vars(
            provider_name="test",
            mapping={"tailnet": "test_tailnet"},
        )
        assert result == {"TF_VAR_test_tailnet": "example.com"}


class TestOutputRefsSkipped:
    """``outputs.*`` refs are resolved by the runner, not looked up in SOPS (#1536)."""

    def test_output_ref_not_looked_up_in_secrets(self) -> None:
        harness = _BridgeHarness(_make_env(secrets={"app": {"token": "abc"}}))
        result = harness.build_terraform_env_vars(
            provider_name="test",
            mapping={},
            resources=[
                _resource(
                    "vm-1",
                    terraform_secrets=["outputs.tailscale.oauth_client_x_secret", "app.token"],
                )
            ],
        )
        assert result == {"TF_VAR_app_token": "abc"}

    def test_output_ref_still_declared_as_variable(self) -> None:
        refs = TerraformGeneratorMixin.collect_terraform_secret_refs(
            [_resource("vm-1", terraform_secrets=["outputs.tailscale.oauth_client_x_secret"])]
        )
        assert refs == ["outputs.tailscale.oauth_client_x_secret"]
        assert sanitize_secret_ref_to_tf_var(refs[0]) == "outputs_tailscale_oauth_client_x_secret"

    def test_helper_rejects_output_refs_by_default(self) -> None:
        report = ValidationReport()
        validate_terraform_secrets_references(
            "proxmox",
            [_resource("vm-1", terraform_secrets=["outputs.tailscale.x"])],
            _make_env(secrets={}),
            report,
        )
        assert [r.passed for r in report.results] == [False]
        assert "kubernetes provider only" in report.results[0].message


# ---------------------------------------------------------------------------
# package.<key> references (#1565)
# ---------------------------------------------------------------------------


def _pkg_resource(
    path: str | None,
    refs: list[str],
    secrets: dict[str, Any] | None,
    name: str = "app-admin",
) -> ResourceConfig:
    return ResourceConfig(
        name=name,
        type="secrets",
        provider="test",
        config={"terraform_secrets": refs},
        package_name="example-app",
        package_path=path,
        package_secrets=secrets,
    )


class TestPackageSecretRefs:
    """``package.<key>`` refs resolve from the owning package only."""

    def test_emits_own_tf_var_with_package_value(self) -> None:
        harness = _BridgeHarness(_make_env(secrets={"package": {"admin_token": "env-value"}}))
        res = _pkg_resource(
            "kubernetes/example-app", ["package.admin_token"], {"admin_token": "pkg"}
        )
        result = harness.build_terraform_env_vars("test", {}, resources=[res])
        assert result == {"TF_VAR_package_kubernetes_example_app_admin_token": "pkg"}

    def test_two_packages_same_key_get_distinct_vars(self) -> None:
        harness = _BridgeHarness(_make_env(secrets={}))
        a = _pkg_resource("kubernetes/app-a", ["package.admin_token"], {"admin_token": "value-a"})
        b = _pkg_resource("kubernetes/app-b", ["package.admin_token"], {"admin_token": "value-b"})
        result = harness.build_terraform_env_vars("test", {}, resources=[a, b])
        assert result == {
            "TF_VAR_package_kubernetes_app_a_admin_token": "value-a",
            "TF_VAR_package_kubernetes_app_b_admin_token": "value-b",
        }

    def test_env_key_does_not_satisfy_package_ref(self) -> None:
        harness = _BridgeHarness(_make_env(secrets={"admin_token": "env-value"}))
        res = _pkg_resource("kubernetes/example-app", ["package.admin_token"], {"other": "x"})
        with pytest.raises(KeyError) as exc:
            harness.build_terraform_env_vars("test", {}, resources=[res])
        assert "env-value" not in str(exc.value)

    def test_unprefixed_refs_unchanged_next_to_package_refs(self) -> None:
        harness = _BridgeHarness(_make_env(secrets={"tailscale": {"key": "abc"}}))
        res = _pkg_resource(
            "kubernetes/example-app",
            ["tailscale.key", "package.admin_token"],
            {"admin_token": "pkg"},
        )
        result = harness.build_terraform_env_vars("test", {}, resources=[res])
        assert result["TF_VAR_tailscale_key"] == "abc"
        assert result["TF_VAR_package_kubernetes_example_app_admin_token"] == "pkg"

    def test_package_only_refs_need_no_env_secrets(self) -> None:
        harness = _BridgeHarness(_make_env(secrets=None))
        res = _pkg_resource("example-app", ["package.admin_token"], {"admin_token": "pkg"})
        assert harness.build_terraform_env_vars("test", {}, resources=[res]) == {
            "TF_VAR_package_example_app_admin_token": "pkg"
        }

    @pytest.mark.parametrize(
        ("path", "secrets"),
        [
            ("kubernetes/example-app", {"other": "not-a-real-secret"}),
            ("kubernetes/example-app", None),
            (None, {"admin_token": "not-a-real-secret"}),
        ],
    )
    def test_unresolvable_refs_raise_without_value(
        self, path: str | None, secrets: dict[str, Any] | None
    ) -> None:
        harness = _BridgeHarness(_make_env(secrets={}))
        res = _pkg_resource(path, ["package.admin_token"], secrets)
        with pytest.raises(KeyError) as exc:
            harness.build_terraform_env_vars("test", {}, resources=[res])
        assert "not-a-real-secret" not in str(exc.value)
        assert "package.admin_token" in str(exc.value)

    def test_slug_collision_raises(self) -> None:
        a = _pkg_resource("kubernetes/app-a", ["package.k"], {"k": "1"})
        b = _pkg_resource("kubernetes/app_a", ["package.k"], {"k": "2"})
        with pytest.raises(ValueError, match="both map to Terraform variable"):
            collect_terraform_secret_vars([a, b])
        harness = _BridgeHarness(_make_env(secrets={}))
        with pytest.raises(ValueError, match="both map to Terraform variable"):
            harness.build_terraform_env_vars("test", {}, resources=[a, b])

    def test_same_package_same_ref_dedupes(self) -> None:
        a = _pkg_resource("kubernetes/app", ["package.k"], {"k": "1"}, name="one")
        b = _pkg_resource("kubernetes/app", ["package.k"], {"k": "1"}, name="two")
        assert collect_terraform_secret_vars([a, b]) == [
            {"name": "package_kubernetes_app_k", "source": "package.k (kubernetes/app)"}
        ]

    def test_secret_ref_tf_var_needs_package_for_package_ref(self) -> None:
        with pytest.raises(ValueError, match="needs a resource from a package"):
            secret_ref_tf_var("package.k", _pkg_resource(None, [], None))
        assert secret_ref_tf_var("a.b") == "a_b"

    def test_value_never_logged(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level("DEBUG")
        harness = _BridgeHarness(_make_env(secrets={}))
        res = _pkg_resource("example-app", ["package.k"], {"k": "not-a-real-secret"})
        harness.build_terraform_env_vars("test", {}, resources=[res])
        assert "not-a-real-secret" not in caplog.text


class TestPackageSecretUriValues:
    """A ``secret://`` value in a package's secrets.yaml resolves in the bridge (#1949)."""

    _VAR = "TF_VAR_package_kubernetes_example_app_admin_token"

    def test_bridge_emits_the_resolved_value(self) -> None:
        harness = _BridgeHarness(_make_env(secrets={"app": {"token": "resolved-1949"}}))
        res = _pkg_resource(
            "kubernetes/example-app",
            ["package.admin_token"],
            {"admin_token": "secret://env_secrets/app/token"},
        )
        result = harness.build_terraform_env_vars("test", {}, resources=[res])
        assert result == {self._VAR: "resolved-1949"}

    def test_unresolvable_uri_raises_naming_the_ref(self) -> None:
        harness = _BridgeHarness(_make_env(secrets={"app": {"token": "resolved-1949"}}))
        res = _pkg_resource(
            "kubernetes/example-app",
            ["package.admin_token"],
            {"admin_token": "secret://env_secrets/app/missing"},
        )
        with pytest.raises(KeyError) as exc:
            harness.build_terraform_env_vars("test", {}, resources=[res])
        assert "package.admin_token" in str(exc.value.args[0])
        assert "resolved-1949" not in str(exc.value.args[0])

    def test_validator_errors_for_an_unconfigured_backend(self) -> None:
        report = ValidationReport()
        res = _pkg_resource(
            "kubernetes/example-app",
            ["package.admin_token"],
            {"admin_token": "secret://nosuchbackend/item/field"},
        )
        validate_terraform_secrets_references("test", [res], _make_env(secrets={}), report)
        assert [r.passed for r in report.results] == [False]
        message = report.results[0].message
        assert "package.admin_token" in message
        assert "nosuchbackend" in message

    def test_validator_passes_a_configured_backend_uri(self) -> None:
        report = ValidationReport()
        res = _pkg_resource(
            "kubernetes/example-app",
            ["package.admin_token"],
            {"admin_token": "secret://env_secrets/app/token"},
        )
        env = _make_env(secrets={"app": {"token": "x"}})
        validate_terraform_secrets_references("test", [res], env, report)
        assert [r.passed for r in report.results] == [True]
