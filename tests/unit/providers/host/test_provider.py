"""Tests for HostProvider."""

from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import yaml

from infrafoundry.core.exceptions import SchemaValidationError
from infrafoundry.core.terraform_outputs import PLACEHOLDER
from infrafoundry.providers.host import HostProvider

from .conftest import AUTH_REF, SECRET_VALUE, host, local_host, make_env, tailscale_block


def test_types_terraform_map_and_dependencies(provider: HostProvider) -> None:
    assert provider.get_resource_types() == ["host"]
    assert provider.get_terraform_resource_types() == {"host": ["host"]}
    assert provider.get_dependencies() == {"host": []}
    assert provider.validate_config({"name": "x"})
    assert not provider.validate_config({})


def test_generate_terraform_writes_only_empty_terraform_block(provider: HostProvider) -> None:
    provider.generate_terraform([host()])
    files = sorted(p.name for p in provider.terraform_dir.iterdir())
    assert files == ["main.tf"]
    content = (provider.terraform_dir / "main.tf").read_text()
    assert "terraform {}" in content
    assert "resource" not in content


def test_generate_ansible_only_creates_directories(provider: HostProvider) -> None:
    provider.generate_ansible([host()])
    assert provider.ansible_dir.is_dir()
    assert list(provider.ansible_dir.iterdir()) == []


def _inventory(provider: HostProvider) -> dict[str, Any]:
    loaded = yaml.safe_load((provider.ansible_dir / "inventory.yml").read_text())
    assert isinstance(loaded, dict)
    return loaded


def test_inventory_addresses_groups_and_defaults(provider: HostProvider) -> None:
    provider.generate_host(
        [
            host("v4", address="192.0.2.10", groups=["web"], ssh_user="admin", ssh_port=2222),
            host("v6", address="2001:db8::10", groups=["web", "db"]),
            host("named", address="vps-01.example.com", ssh_private_key_file="keys/id"),
        ]
    )
    inv = _inventory(provider)["all"]
    assert inv["hosts"]["v4"] == {
        "ansible_host": "192.0.2.10",
        "ansible_port": 2222,
        "ansible_user": "admin",
    }
    assert inv["hosts"]["v6"]["ansible_host"] == "2001:db8::10"
    assert inv["hosts"]["v6"]["ansible_port"] == 22
    assert "ansible_user" not in inv["hosts"]["v6"]
    assert inv["hosts"]["named"]["ansible_ssh_private_key_file"] == "keys/id"
    assert set(inv["children"]) == {"web", "db"}
    assert set(inv["children"]["web"]["hosts"]) == {"v4", "v6"}


def test_ansible_cfg_has_roles_path(provider: HostProvider, repo: Path) -> None:
    provider.generate_host([host()])
    cfg = (provider.ansible_dir / "ansible.cfg").read_text()
    assert f"roles_path = {(repo / 'roles').resolve()}" in cfg


def test_tailscale_playbook_only_with_a_tailscale_block(provider: HostProvider) -> None:
    provider.generate_host([host()])
    assert not (provider.ansible_dir / "tailscale.yml").exists()
    assert not (provider.ansible_dir / "playbook.yml").exists()

    provider.generate_host([host(tailscale=tailscale_block())])
    playbook = (provider.ansible_dir / "tailscale.yml").read_text()
    assert "--auth-key=file:" in playbook
    assert yaml.safe_load(playbook)[0]["hosts"] == "all"

    provider.generate_host([host()])
    assert not (provider.ansible_dir / "tailscale.yml").exists()


def test_no_secret_value_or_reference_in_generated_files(provider: HostProvider) -> None:
    provider.generate_host([host(tailscale=tailscale_block())])
    for path in provider.ansible_dir.iterdir():
        text = path.read_text()
        assert AUTH_REF not in text
        assert SECRET_VALUE not in text
        assert "tailscale.oauth_client_id" not in text
    tailscale = _inventory(provider)["all"]["hosts"]["vps-01"]["infrafoundry_tailscale"]
    assert tailscale["hostname"] == "vps-01"
    assert tailscale["advertise_tags"] == ["tag:example"]
    assert tailscale["auth_mode"] == "oauth"


@pytest.mark.parametrize(
    ("resource", "fragment"),
    [
        (host(address=None), "address"),
        (host(address="-oProxyCommand=x"), "must not start with '-'"),
        (host(address="bad host"), "not an IP address or hostname"),
        (host(ssh_port=0), "ssh_port"),
        (host(ssh_port=70000), "ssh_port"),
        (host(ssh_port=True), "ssh_port"),
        (host(groups=["bad-group"]), "groups"),
        (host(ssh_user="-x"), "ssh_user"),
        (host(ansible={"playbooks": ["/etc/p.yml"]}), "relative path"),
        (host(ansible={"playbooks": ["../outside.yml"]}), "relative path"),
        (host(ansible={"playbooks": ["playbooks/missing.yml"]}), "does not exist"),
        (host(ansible={"playbooks": "base.yml"}), "list of paths"),
        (host(tailscale=tailscale_block(additional_parts=[{"content": "x"}])), "cloud-init only"),
        (host(tailscale=tailscale_block(advertise_exit_node=True)), "advertise_exit_node"),
        (host(tailscale={"advertise_tags": ["tag:example"]}), "auth"),
    ],
)
def test_invalid_hosts_are_rejected(provider: HostProvider, resource: Any, fragment: str) -> None:
    if "address" in resource.config and resource.config["address"] is None:
        del resource.config["address"]
    with pytest.raises(SchemaValidationError, match=fragment):
        provider.generate_host([resource])


def test_advertise_exit_node_false_is_allowed_on_a_host(provider: HostProvider) -> None:
    provider.generate_host([host(tailscale=tailscale_block(advertise_exit_node=False))])
    assert "vps-01" in _inventory(provider)["all"]["hosts"]


def test_advertise_routes_without_user_parts_is_allowed_on_a_host(provider: HostProvider) -> None:
    # The generated IP-forwarding part must not trip the "cloud-init only" check (#1765).
    provider.generate_host([host(tailscale=tailscale_block(advertise_routes=["192.0.2.0/24"]))])
    assert "vps-01" in _inventory(provider)["all"]["hosts"]


def test_escaping_symlink_playbook_is_rejected(provider: HostProvider, repo: Path) -> None:
    outside = repo.parent / "outside-playbook.yml"
    outside.write_text("---\n")
    (repo / "playbooks" / "link.yml").symlink_to(outside)
    with pytest.raises(SchemaValidationError, match="outside the config repo"):
        provider.generate_host([host(ansible={"playbooks": ["playbooks/link.yml"]})])


def test_unknown_key_is_only_a_warning(provider: HostProvider) -> None:
    provider.generate_host([host(colour="red")])
    assert (provider.ansible_dir / "inventory.yml").exists()


def test_get_host_runs_order_and_auth_ref(provider: HostProvider, repo: Path) -> None:
    provider.generate_host(
        [
            host("a", ansible={"playbooks": ["playbooks/base.yml"]}, tailscale=tailscale_block()),
            host("b"),
        ]
    )
    runs = provider.get_host_runs()
    assert [r.name for r in runs] == ["a", "b"]
    enrollment = str(provider.ansible_dir / "tailscale.yml")
    assert runs[0].playbooks == (enrollment, str((repo / "playbooks" / "base.yml").resolve()))
    assert runs[0].tailscale_auth_ref == AUTH_REF
    assert runs[0].enrollment_playbook == enrollment
    assert runs[1].playbooks == ()
    assert runs[1].tailscale_auth_ref is None
    assert [r.name for r in provider.get_host_runs(["b"])] == ["b"]


def test_resolve_tailscale_auth(provider: HostProvider) -> None:
    env = make_env({"tailscale": {"oauth_client_secret": SECRET_VALUE}})
    with patch.object(HostProvider, "_load_environment_config", return_value=env):
        assert provider.resolve_tailscale_auth(AUTH_REF) == SECRET_VALUE


def test_resolve_tailscale_auth_missing_names_only_the_reference(provider: HostProvider) -> None:
    env = make_env({"tailscale": {"other": SECRET_VALUE}})
    with (
        patch.object(HostProvider, "_load_environment_config", return_value=env),
        pytest.raises(ValueError, match=AUTH_REF) as info,
    ):
        provider.resolve_tailscale_auth(AUTH_REF)
    assert SECRET_VALUE not in str(info.value)


def test_resolve_tailscale_auth_without_environment(provider: HostProvider) -> None:
    with (
        patch.object(HostProvider, "_load_environment_config", return_value=None),
        pytest.raises(ValueError, match=AUTH_REF),
    ):
        provider.resolve_tailscale_auth(AUTH_REF)


def test_name_key_is_known_and_raises_no_warning(provider: HostProvider) -> None:
    """The loader leaves ``name`` in the config dict; it must not read as unknown (#1411)."""
    from infrafoundry.providers.host.schema import check_host

    resource = host("vps-01")
    resource.config["name"] = "vps-01"
    assert check_host(resource, None) == []


_VARS = {
    "db_password": "outputs.storage.db_password",
    "api_token": "secret://example-vault/token",
    "port": 5432,
    "dup": "outputs.storage.db_password",
    "other": "outputs.network.gateway",
}
_PATCH_OUTPUTS = "infrafoundry.providers.host.resolve_output_values"


def test_get_host_runs_carries_ansible_vars(provider: HostProvider) -> None:
    provider.generate_host([host("a", ansible={"vars": _VARS}), host("b")])
    runs = provider.get_host_runs()
    assert dict(runs[0].ansible_vars) == _VARS
    assert runs[1].ansible_vars == ()


def test_output_refs_are_outputs_only_and_deduplicated(provider: HostProvider) -> None:
    resources = [host("a", ansible={"vars": _VARS}), host("b", ansible={"vars": {"x": "y"}})]
    assert provider.get_terraform_output_refs(resources) == [
        "outputs.storage.db_password",
        "outputs.network.gateway",
    ]
    assert provider.get_terraform_output_refs([]) == []
    provider.generate_host(resources)
    assert len(provider.get_terraform_output_refs()) == 2


def test_output_refs_order_the_producer_first(provider: HostProvider) -> None:
    from infrafoundry.core.terraform_outputs import output_ref_dependencies

    resources = [host("a", ansible={"vars": _VARS})]
    deps = output_ref_dependencies({"host": provider}, {"host": resources})
    assert deps == {"host": {"storage", "network"}}


def _run_for(provider: HostProvider) -> Any:
    provider.generate_host([host("a", ansible={"vars": _VARS})])
    return provider.get_host_runs()[0]


def test_resolve_ansible_vars_strict(provider: HostProvider) -> None:
    run = _run_for(provider)
    env = make_env({})
    lookup = patch("infrafoundry.providers.host.SecretRefLookup")
    with (
        patch.object(HostProvider, "_load_environment_config", return_value=env),
        patch.object(HostProvider, "_iac_binary", return_value="tf"),
        patch(
            _PATCH_OUTPUTS,
            return_value={"outputs.storage.db_password": "pw", "outputs.network.gateway": "gw"},
        ) as outputs,
        lookup as lookup_cls,
    ):
        lookup_cls.return_value.__enter__.return_value.lookup.return_value = SECRET_VALUE
        values = provider.resolve_ansible_vars(run, strict=True)
    assert values == {
        "db_password": "pw",
        "api_token": SECRET_VALUE,
        "port": 5432,
        "dup": "pw",
        "other": "gw",
    }
    assert outputs.call_args.kwargs["strict"] is True
    assert outputs.call_args.kwargs["terraform_root"] == provider.terraform_dir.parent


def test_resolve_ansible_vars_missing_output_names_the_reference(provider: HostProvider) -> None:
    from infrafoundry.core.exceptions import OutputReferenceError

    run = _run_for(provider)
    err = OutputReferenceError("Cannot resolve 'outputs.storage.db_password': no output")
    with (
        patch.object(HostProvider, "_iac_binary", return_value="tf"),
        patch(_PATCH_OUTPUTS, side_effect=err),
        pytest.raises(ValueError, match=r"Host 'a'.*outputs\.storage\.db_password"),
    ):
        provider.resolve_ansible_vars(run, strict=True)


def test_resolve_ansible_vars_missing_binary_names_the_reference(provider: HostProvider) -> None:
    run = _run_for(provider)
    with (
        patch.object(HostProvider, "_iac_binary", return_value="tf"),
        patch(_PATCH_OUTPUTS, side_effect=FileNotFoundError("tf")),
        pytest.raises(ValueError, match=r"outputs\.storage\.db_password"),
    ):
        provider.resolve_ansible_vars(run, strict=True)


def test_resolve_ansible_vars_unresolved_secret_strict_and_lenient(
    provider: HostProvider, caplog: pytest.LogCaptureFixture
) -> None:
    provider.generate_host([host("a", ansible={"vars": {"t": "secret://example-vault/token"}})])
    run = provider.get_host_runs()[0]
    with patch.object(HostProvider, "_load_environment_config", return_value=None):
        with pytest.raises(ValueError, match="secret://example-vault/token"):
            provider.resolve_ansible_vars(run, strict=True)
        with caplog.at_level("WARNING"):
            values = provider.resolve_ansible_vars(run, strict=False)
    assert values == {"t": PLACEHOLDER}
    assert "secret://example-vault/token" in caplog.text


def test_resolve_ansible_vars_lenient_passes_strict_false(provider: HostProvider) -> None:
    run = _run_for(provider)
    both = {"outputs.storage.db_password": PLACEHOLDER, "outputs.network.gateway": PLACEHOLDER}
    with (
        patch.object(HostProvider, "_load_environment_config", return_value=None),
        patch.object(HostProvider, "_iac_binary", return_value="tf"),
        patch(_PATCH_OUTPUTS, return_value=both) as outputs,
    ):
        values = provider.resolve_ansible_vars(run, strict=False)
    assert outputs.call_args.kwargs["strict"] is False
    assert values["db_password"] == PLACEHOLDER


def test_local_host_inventory_is_only_a_local_connection(provider: HostProvider) -> None:
    provider.generate_host([local_host(), host("remote", ssh_user="admin")])
    hosts = _inventory(provider)["all"]["hosts"]
    assert hosts["controller1"] == {"ansible_connection": "local"}
    assert hosts["remote"]["ansible_host"] == "vps-01.example.com"
    assert hosts["remote"]["ansible_user"] == "admin"


def test_local_host_keeps_routes_groups_and_tailscale(provider: HostProvider) -> None:
    env = make_env({"tailscale": {"oauth_client_secret": SECRET_VALUE}})
    route = {"destination": "192.0.2.0/24", "gateway": "198.51.100.1"}
    with patch.object(HostProvider, "_load_environment_config", return_value=env):
        provider.generate_host(
            [local_host(routes=[route], groups=["lan"], tailscale=tailscale_block())]
        )
    inventory = _inventory(provider)
    entry = inventory["all"]["hosts"]["controller1"]
    assert entry["ansible_connection"] == "local"
    assert "infrafoundry_routes" in entry
    assert "infrafoundry_tailscale" in entry
    assert "controller1" in inventory["all"]["children"]["lan"]["hosts"]
    assert (provider.ansible_dir / "routes.yml").exists()
    assert (provider.ansible_dir / "tailscale.yml").exists()


def test_explicit_ssh_connection_behaves_like_the_default(provider: HostProvider) -> None:
    provider.generate_host([host(connection="ssh")])
    entry = _inventory(provider)["all"]["hosts"]["vps-01"]
    assert entry["ansible_host"] == "vps-01.example.com"


def test_connection_is_a_known_key(provider: HostProvider) -> None:
    from infrafoundry.providers.host.schema import check_host

    assert check_host(local_host(), None) == []


@pytest.mark.parametrize(
    ("resource", "fragment"),
    [
        (local_host(connection="winrm"), "connection"),
        (host(connection="winrm"), "connection"),
        (local_host(connection=True), "connection"),
        (local_host(connection=""), "connection"),
        (local_host(address="192.0.2.10"), "takes no address"),
        (local_host(ssh_user="admin"), "SSH-only"),
        (local_host(ssh_port=22), "SSH-only"),
        (local_host(ssh_private_key_file="keys/id"), "SSH-only"),
    ],
)
def test_invalid_connection_settings_are_rejected(
    provider: HostProvider, resource: Any, fragment: str
) -> None:
    with pytest.raises(SchemaValidationError, match=fragment):
        provider.generate_host([resource])
