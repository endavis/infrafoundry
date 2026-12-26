"""Tests for ``tailscale.ephemeral`` on cloud-init instances (issue #2126).

With ``auth.oauth`` the module's ``auth_key`` is the OAuth client secret, and Tailscale
registers a node created from it as ephemeral. ``ephemeral`` is therefore required with
OAuth: ``true`` keeps today's output, ``false`` appends ``?ephemeral=false&preauthorized=true``.
"""

from __future__ import annotations

import copy
import re
import shutil
import subprocess
import textwrap
from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.config.blueprint_resolver import BlueprintResolver
from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.config.package_loader import PackageLoader
from infrafoundry.core.exceptions import InvalidConfigurationError, SchemaValidationError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.tailscale import (
    TailscaleSchemaError,
    plan_tailnet_cleanup,
    process_tailscale_config,
)
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.aws import AWSProvider
from infrafoundry.providers.aws.validator import check_tailscale_blocks
from infrafoundry.providers.host.schema import check_host
from infrafoundry.providers.oci import OCIProvider
from infrafoundry.providers.oci.validator import OCIValidator
from infrafoundry.providers.proxmox import ProxmoxProvider
from infrafoundry.providers.proxmox.validator import ProxmoxValidator

REPO_ROOT = Path(__file__).resolve().parents[2]
OAUTH = {
    "client_id_secret": "tailscale.oauth_client_id",
    "client_secret_secret": "tailscale.oauth_client_secret",
}
OAUTH_VAR = "tailscale_oauth_client_secret"
FALSE_EXPR = (
    f'length(split("?", var.{OAUTH_VAR})) > 1 ? var.{OAUTH_VAR} : '
    f'"${{var.{OAUTH_VAR}}}?ephemeral=false&preauthorized=true"'
)


def _block(**extra: Any) -> dict[str, Any]:
    block: dict[str, Any] = {
        "advertise_tags": ["tag:example"],
        "auth": {"oauth": dict(OAUTH)},
    }
    block.update(extra)
    return block


def _resource(block: dict[str, Any], *, rtype: str = "instance") -> ResourceConfig:
    return ResourceConfig(name="node-a", type=rtype, provider="oci", config={"tailscale": block})


def _cfg(**extra: Any) -> dict[str, Any]:
    cfg = process_tailscale_config(_resource(_block(**extra)), base64_encode=True)
    assert cfg is not None
    return cfg


class TestCoreEphemeral:
    def test_missing_raises_naming_resource_and_both_values(self) -> None:
        with pytest.raises(TailscaleSchemaError) as exc:
            process_tailscale_config(_resource(_block()), base64_encode=True)
        text = str(exc.value)
        assert "'node-a'" in text
        assert "tailscale.ephemeral is required with auth.oauth" in text
        assert "`true`" in text
        assert "`false`" in text
        assert "replace or restart" in text
        assert "tailscale.oauth_client_secret" not in text

    def test_none_counts_as_missing(self) -> None:
        with pytest.raises(TailscaleSchemaError, match="ephemeral is required"):
            process_tailscale_config(_resource(_block(ephemeral=None)), base64_encode=True)

    @pytest.mark.parametrize("value", ["true", "false", 1, 0, []])
    def test_non_bool_raises(self, value: Any) -> None:
        with pytest.raises(TailscaleSchemaError, match="ephemeral must be a bool"):
            process_tailscale_config(_resource(_block(ephemeral=value)), base64_encode=True)

    def test_true_keeps_the_plain_variable(self) -> None:
        cfg = _cfg(ephemeral=True)
        assert cfg["ephemeral"] is True
        assert cfg["auth_key_var"] == OAUTH_VAR
        assert cfg["auth_key_expr"] == f"var.{OAUTH_VAR}"

    def test_false_appends_the_query_unless_the_secret_has_one(self) -> None:
        cfg = _cfg(ephemeral=False)
        assert cfg["ephemeral"] is False
        assert cfg["auth_key_expr"] == FALSE_EXPR

    def test_false_with_a_secret_uri_reference(self) -> None:
        block = _block(ephemeral=False)
        block["auth"]["oauth"]["client_secret_secret"] = "secret://vault/ts-oauth/client_secret"
        cfg = process_tailscale_config(_resource(block), base64_encode=True)
        assert cfg is not None
        var = cfg["auth_key_var"]
        assert cfg["auth_key_expr"].startswith(f'length(split("?", var.{var}))')
        assert cfg["auth_key_expr"].endswith(f'"${{var.{var}}}?ephemeral=false&preauthorized=true"')

    def test_static_key_without_ephemeral_is_unchanged(self) -> None:
        block = {"auth": {"auth_key_secret": "tailscale.auth_key"}}
        cfg = process_tailscale_config(_resource(block), base64_encode=True)
        assert cfg is not None
        assert cfg["ephemeral"] is None
        assert cfg["auth_key_expr"] == "var.tailscale_auth_key"

    @pytest.mark.parametrize("value", [True, False])
    def test_static_key_with_ephemeral_raises(self, value: bool) -> None:
        block = {"auth": {"auth_key_secret": "tailscale.auth_key"}, "ephemeral": value}
        with pytest.raises(TailscaleSchemaError, match=r"only valid with auth\.oauth"):
            process_tailscale_config(_resource(block), base64_encode=True)

    def test_require_ephemeral_false_accepts_a_missing_field(self) -> None:
        cfg = process_tailscale_config(
            _resource(_block()), base64_encode=False, require_ephemeral=False
        )
        assert cfg is not None
        assert cfg["ephemeral"] is None
        assert cfg["auth_key_expr"] == f"var.{OAUTH_VAR}"

    def test_cleanup_does_not_require_the_field(self) -> None:
        block = _block(cleanup_devices=[{"hostname": "app", "tags": ["tag:k8s"]}])
        targets, messages = plan_tailnet_cleanup([_resource(block)], include_cleanup_devices=True)
        assert messages == []
        assert {t.hostname for t in targets} == {"node-a", "app"}


def _instance(provider_name: str, block: dict[str, Any] | None, **extra: Any) -> ResourceConfig:
    config: dict[str, Any] = dict(extra)
    if block is not None:
        config["tailscale"] = copy.deepcopy(block)
    if provider_name == "aws":
        config.update({"ami": "ami-0123456789abcdef0", "instance_type": "t3.micro"})
        config["subnet_id"] = "subnet-0123456789abcdef0"
        return ResourceConfig(name="ts-control", type="instance", provider="aws", config=config)
    if provider_name == "oci":
        config.update(
            {"shape": "VM.Standard.A1.Flex", "subnet": "public", "image": "ocid1.image.example"}
        )
        return ResourceConfig(name="ts-control", type="instance", provider="oci", config=config)
    config.update({"name": "ts-control", "target_node": "node1", "vmid": 200, "ssh_user": "u"})
    return ResourceConfig(name="ts-control", type="vm", provider="proxmox", config=config)


def _make(provider_name: str, tmp_path: Path) -> tuple[Any, Path, str]:
    config_dir = tmp_path / "config"
    config_dir.mkdir(parents=True)
    out = tmp_path / "output"
    out.mkdir(parents=True)
    classes: dict[str, Any] = {"aws": AWSProvider, "oci": OCIProvider, "proxmox": ProxmoxProvider}
    provider = classes[provider_name](config_dir, out)
    provider.set_environment("test")
    fname = "vms.tf" if provider_name == "proxmox" else "instances.tf"
    return provider, out / "test" / "terraform" / provider_name, fname


def _auth_key_line(text: str) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip().startswith("auth_key =")]
    assert len(lines) == 1
    return lines[0].strip()


@pytest.mark.parametrize("provider_name", ["aws", "oci", "proxmox"])
class TestProviderRendering:
    def test_true_and_static_key_render_the_plain_variable(
        self, provider_name: str, tmp_path: Path
    ) -> None:
        provider, tf_dir, fname = _make(provider_name, tmp_path)
        provider.generate_terraform([_instance(provider_name, _block(ephemeral=True))])
        assert _auth_key_line((tf_dir / fname).read_text()) == f"auth_key = var.{OAUTH_VAR}"

        provider, tf_dir, fname = _make(provider_name, tmp_path / "static")
        static = {"auth": {"auth_key_secret": "tailscale.auth_key"}}
        provider.generate_terraform([_instance(provider_name, static)])
        assert _auth_key_line((tf_dir / fname).read_text()) == "auth_key = var.tailscale_auth_key"

    def test_false_differs_from_true_only_in_the_auth_key_line(
        self, provider_name: str, tmp_path: Path
    ) -> None:
        texts: dict[bool, str] = {}
        for value in (True, False):
            provider, tf_dir, fname = _make(provider_name, tmp_path / str(value))
            provider.generate_terraform([_instance(provider_name, _block(ephemeral=value))])
            texts[value] = (tf_dir / fname).read_text()
        assert _auth_key_line(texts[False]) == f"auth_key = {FALSE_EXPR}"
        stripped = {
            k: re.sub(r"^\s*auth_key = .*$", "", v, flags=re.MULTILINE) for k, v in texts.items()
        }
        assert stripped[True] == stripped[False]

    def test_missing_field_raises_and_writes_no_instance_file(
        self, provider_name: str, tmp_path: Path
    ) -> None:
        provider, tf_dir, fname = _make(provider_name, tmp_path)
        expected = (TailscaleSchemaError, SchemaValidationError)
        with pytest.raises(expected, match="ephemeral is required"):
            provider.generate_terraform([_instance(provider_name, _block())])
        assert not (tf_dir / fname).exists()

    def test_validator_reports_a_missing_field_as_an_error(self, provider_name: str) -> None:
        report = ValidationReport()
        env = EnvironmentConfig(name="test")
        resource = _instance(provider_name, _block())
        if provider_name == "aws":
            check_tailscale_blocks([resource], report)
        elif provider_name == "oci":
            OCIValidator(env, report).validate_offline([resource])
        else:
            ProxmoxValidator(env, report).validate_offline([resource])
        failed = [r for r in report.results if not r.passed and "tailscale" in r.check_name]
        assert len(failed) == 1
        assert failed[0].level == ValidationLevel.ERROR
        assert "ephemeral is required" in failed[0].message


class TestHostProvider:
    def _messages(self, **extra: Any) -> list[str]:
        block = _block(**extra)
        host = ResourceConfig(
            name="web-01",
            type="host",
            provider="host",
            config={"connection": "local", "tailscale": block},
        )
        return [f.message for f in check_host(host, None)]

    def test_missing_and_false_are_accepted(self) -> None:
        assert self._messages() == []
        assert self._messages(ephemeral=False) == []

    def test_true_is_an_error(self) -> None:
        messages = self._messages(ephemeral=True)
        assert len(messages) == 1
        assert "ephemeral: true is not supported" in messages[0]

    def test_inventory_module_ignores_the_field(self) -> None:
        resource = ResourceConfig(
            name="web-01",
            type="host",
            provider="host",
            config={"connection": "local", "tailscale": _block(ephemeral=False)},
        )
        cfg = process_tailscale_config(resource, base64_encode=False, require_ephemeral=False)
        assert cfg is not None
        assert cfg["auth_mode"] == "oauth"


def _load_k3s(tmp_path: Path, extra: str) -> list[ResourceConfig]:
    envs = tmp_path / "envs"
    pkg = envs / "test" / "k3s-eph"
    pkg.mkdir(parents=True)
    body = textwrap.dedent(
        """\
        name: k3s-eph
        description: "k3s ephemeral input"
        blueprint: k3s-cluster
        provider: oci
        variables:
          cluster_name: k3s-eph
          control_name: k3s-eph-control
          image: "ocid1.image.oc1.iad.example"
          ssh_public_key: "ssh-rsa AAAA"
          ts_tags: ["tag:example"]
          workers:
            - name: k3s-eph-worker-0
              ocpus: 1
              memory_gb: 8
        """
    )
    (pkg / "infrafoundry.yml").write_text(body + extra)
    loader = PackageLoader(envs, blueprint_resolver=BlueprintResolver(envs))
    resources, _events, _vars = loader.load_package(pkg, provider="oci", env_name="test")
    return [r for r in resources if r.type == "instance"]


class TestK3sBlueprint:
    def test_missing_input_fails_and_names_it(self, tmp_path: Path) -> None:
        with pytest.raises(InvalidConfigurationError, match="ts_ephemeral"):
            _load_k3s(tmp_path, "")

    @pytest.mark.parametrize("value", [True, False])
    def test_value_reaches_every_node_as_a_bool(self, tmp_path: Path, value: bool) -> None:
        instances = _load_k3s(tmp_path, f"  ts_ephemeral: {str(value).lower()}\n")
        assert len(instances) == 2
        for inst in instances:
            assert inst.config["tailscale"]["ephemeral"] is value

    def test_quoted_string_is_rejected_by_the_schema(self, tmp_path: Path) -> None:
        instances = _load_k3s(tmp_path, '  ts_ephemeral: "true"\n')
        with pytest.raises(TailscaleSchemaError, match="ephemeral must be a bool"):
            process_tailscale_config(copy.deepcopy(instances[0]), base64_encode=True)


@pytest.mark.skipif(shutil.which("terraform") is None, reason="needs a terraform binary")
@pytest.mark.parametrize(
    ("secret", "expected"),
    [
        ("dummy-secret", "dummy-secret?ephemeral=false&preauthorized=true"),
        ("dummy-secret?ephemeral=false", "dummy-secret?ephemeral=false"),
    ],
)
def test_key_expression_in_terraform_console(tmp_path: Path, secret: str, expected: str) -> None:
    (tmp_path / "main.tf").write_text(f'variable "{OAUTH_VAR}" {{\n  type = string\n}}\n')
    result = subprocess.run(
        ["terraform", "console", "-var", f"{OAUTH_VAR}={secret}"],
        input=FALSE_EXPR,
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f'"{expected}"'
