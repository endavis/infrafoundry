"""Integration test for the aiqum blueprint conversion.

Loads the real example-config aiqum package via PackageLoader and asserts that
the merged configuration (blueprint defaults + package overrides) produces the
expected proxmox VM and opnsense DHCP resources, plus the inherited on_create
event handler. This is the regression guard for issue #502 and follows the
pattern established by ``test_rocky9_blueprint.py`` (see #503, #511).

The test depends only on files checked into this repository:
  - blueprints/aiqum/                          (the blueprint)
  - example-config/envs/dev/proxmox/aiqum/     (the example consumer)

It does NOT depend on the private infra-config/ config repo.
"""

import textwrap
from pathlib import Path

import pytest

from infrafoundry.core.config.blueprint_resolver import BlueprintResolver
from infrafoundry.core.config.package_loader import PackageLoader
from infrafoundry.core.exceptions import InvalidConfigurationError
from infrafoundry.core.provider import ResourceConfig

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_ENVS = REPO_ROOT / "example-config" / "envs"
PACKAGE_DIR = EXAMPLE_ENVS / "dev" / "proxmox" / "aiqum"


@pytest.fixture
def loader() -> PackageLoader:
    """PackageLoader pointed at the real example-config envs/ directory."""
    resolver = BlueprintResolver(EXAMPLE_ENVS)
    return PackageLoader(EXAMPLE_ENVS, blueprint_resolver=resolver)


def test_aiqum_example_package_loads_blueprint(loader: PackageLoader) -> None:
    """The aiqum example package loads via the blueprint resolver and merges
    blueprint defaults with per-instance overrides."""
    _resources, _events, variables = loader.load_package(
        PACKAGE_DIR, provider="proxmox", env_name="dev"
    )

    # --- Per-instance overrides come from the package manifest ---
    assert variables["vm_name"] == "aiqum"
    assert variables["vmid"] == 222
    assert variables["target_node"] == "node1"
    assert variables["disk_storage"] == "local-lvm"
    assert variables["ip_address"] == "198.51.100.50"
    assert variables["dhcp_subnet"] == "my-subnet"

    # --- Blueprint defaults flow through unchanged ---
    assert variables["template_vmid"] == 901
    assert variables["cores"] == 4
    assert variables["memory"] == 12288
    assert variables["disk_size"] == 150
    assert variables["bridge"] == "vmbr0"
    assert variables["vlan_tag"] == 10
    assert variables["aiqum_admin_user"] == "umadmin"
    assert variables["smtp_port"] == 587
    assert variables["ontap_admin_user"] == "admin"
    assert variables["ontap_cert_fingerprint"] == ""


def test_aiqum_example_renders_vm_and_dhcp_resources(loader: PackageLoader) -> None:
    """The merged config produces exactly two resources: a proxmox VM and an
    opnsense kea_reservation, both named after vm_name."""
    resources, _events, _variables = loader.load_package(
        PACKAGE_DIR, provider="proxmox", env_name="dev"
    )

    assert len(resources) == 2

    by_provider = {r.provider: r for r in resources}
    assert set(by_provider) == {"proxmox", "opnsense"}

    vm = by_provider["proxmox"]
    assert vm.type == "vm"
    assert vm.name == "aiqum"

    dhcp = by_provider["opnsense"]
    assert dhcp.type == "kea.dhcp4.reservations"
    assert dhcp.name == "aiqum"


def test_aiqum_example_vm_config_uses_merged_values(loader: PackageLoader) -> None:
    """Rendered VM config combines blueprint defaults with package overrides."""
    resources, _events, _variables = loader.load_package(
        PACKAGE_DIR, provider="proxmox", env_name="dev"
    )

    vm = next(r for r in resources if r.provider == "proxmox" and r.type == "vm")
    config = vm.config

    # Per-instance overrides
    assert config["name"] == "aiqum"
    assert config["vmid"] == 222
    assert config["target_node"] == "node1"
    assert config["disk"]["storage"] == "local-lvm"

    # Blueprint defaults
    assert config["clone"] == {"vm_id": 901, "node_name": "node1"}
    assert config["cores"] == 4
    assert config["memory"] == 12288
    assert config["disk"]["size"] == 150
    assert config["agent"] is True
    assert config["onboot"] is True
    assert config["tags"] == ["ontap", "aiqum"]

    # Network: single NIC with bridge + vlan tag from blueprint defaults
    assert len(config["network"]) == 1
    assert config["network"][0]["bridge"] == "vmbr0"
    assert config["network"][0]["tag"] == 10
    # mac_address default is empty, so no macaddr key on the NIC
    assert "macaddr" not in config["network"][0]

    # Cloud-init snippets are recipe-level metadata baked into the blueprint
    assert config["cloud_init_snippets"] == [
        "users/ansible",
        "network/dhcp",
        "packages/qemu-agent",
        "system/hostname",
    ]


def test_aiqum_example_dhcp_config_uses_merged_values(loader: PackageLoader) -> None:
    """Rendered kea_reservation config uses per-instance values."""
    resources, _events, _variables = loader.load_package(
        PACKAGE_DIR, provider="proxmox", env_name="dev"
    )

    dhcp = next(
        r for r in resources if r.provider == "opnsense" and r.type == "kea.dhcp4.reservations"
    )
    config = dhcp.config

    assert config["subnet_ref"] == "my-subnet"
    assert config["ip_address"] == "198.51.100.50"
    assert config["hostname"] == "aiqum"
    assert config["description"] == "NetApp Active IQ Unified Manager"


def test_aiqum_blueprint_inherits_events(loader: PackageLoader) -> None:
    """The on_create event handler is inherited from the blueprint and its
    requires field is rendered with the per-instance vm_name."""
    _resources, events, _variables = loader.load_package(
        PACKAGE_DIR, provider="proxmox", env_name="dev"
    )

    assert "on_create" in events
    handlers = events["on_create"]
    assert len(handlers) == 1

    handler = handlers[0]
    assert handler["type"] == "script"
    assert handler["name"] == "aiqum-setup"
    assert handler["script"].endswith("scripts/aiqum-post-terraform.sh")
    assert handler["timeout"] == 5400
    assert handler["continue_on_error"] is False
    # Templated requires field rendered with per-instance vm_name
    assert handler["requires"] == ["aiqum"]


def test_aiqum_blueprint_supports_multiple_instances(tmp_path: Path) -> None:
    """Two packages instantiating the aiqum blueprint must produce distinct
    resources without colliding on the framework resource identifier.

    Regression guard against #511-style bugs: the outer ``name`` of every
    blueprint resource must be templated so multi-instance use is safe.
    """
    envs = tmp_path / "envs"
    pkg_a = envs / "test" / "proxmox" / "aiqum-a"
    pkg_b = envs / "test" / "proxmox" / "aiqum-b"
    pkg_a.mkdir(parents=True)
    pkg_b.mkdir(parents=True)

    (pkg_a / "infrafoundry.yml").write_text(
        textwrap.dedent(
            """\
            name: aiqum-a
            description: "AIQUM instance A"
            blueprint: aiqum
            variables:
              vm_name: aiqum-a
              vmid: 230
              target_node: node1
              disk_storage: local-lvm
              ip_address: "198.51.100.51"
              dhcp_subnet: subnet-a
              aiqum_admin_password: "pw-a"
              aiqum_admin_email: "a@example.com"
              aiqum_url_base: "http://web/aiqum"
              aiqum_rpm_sha256: "sha-placeholder"
              aiqum_pre_install_check_sha256: "sha-placeholder"
              aiqum_install7zip_sha256: "sha-placeholder"
              jumphost: "ansible@host"
              smtp_server: "smtp.example.com"
              smtp_user: "aiqum"
              smtp_password: "pw"
              ontap_cluster_ip: "192.0.2.220"
              ontap_admin_password: "pw"
            """
        )
    )
    (pkg_b / "infrafoundry.yml").write_text(
        textwrap.dedent(
            """\
            name: aiqum-b
            description: "AIQUM instance B"
            blueprint: aiqum
            variables:
              vm_name: aiqum-b
              vmid: 231
              target_node: node2
              disk_storage: local-lvm
              ip_address: "198.51.100.52"
              dhcp_subnet: subnet-b
              aiqum_admin_password: "pw-b"
              aiqum_admin_email: "b@example.com"
              aiqum_url_base: "http://web/aiqum"
              aiqum_rpm_sha256: "sha-placeholder"
              aiqum_pre_install_check_sha256: "sha-placeholder"
              aiqum_install7zip_sha256: "sha-placeholder"
              jumphost: "ansible@host"
              smtp_server: "smtp.example.com"
              smtp_user: "aiqum"
              smtp_password: "pw"
              ontap_cluster_ip: "192.0.2.221"
              ontap_admin_password: "pw"
            """
        )
    )

    resolver = BlueprintResolver(envs)
    loader = PackageLoader(envs, blueprint_resolver=resolver)

    resources_a, events_a, _ = loader.load_package(pkg_a, provider="proxmox", env_name="test")
    resources_b, events_b, _ = loader.load_package(pkg_b, provider="proxmox", env_name="test")

    assert len(resources_a) == 2
    assert len(resources_b) == 2

    # VM resources have distinct templated identifiers
    vm_a = next(r for r in resources_a if r.type == "vm")
    vm_b = next(r for r in resources_b if r.type == "vm")
    assert vm_a.name == "aiqum-a"
    assert vm_b.name == "aiqum-b"
    assert vm_a.config["vmid"] == 230
    assert vm_b.config["vmid"] == 231
    assert vm_a.config["target_node"] == "node1"
    assert vm_b.config["target_node"] == "node2"

    # DHCP reservations also distinct
    dhcp_a = next(r for r in resources_a if r.type == "kea.dhcp4.reservations")
    dhcp_b = next(r for r in resources_b if r.type == "kea.dhcp4.reservations")
    assert dhcp_a.name == "aiqum-a"
    assert dhcp_b.name == "aiqum-b"
    assert dhcp_a.config["ip_address"] == "198.51.100.51"
    assert dhcp_b.config["ip_address"] == "198.51.100.52"
    assert dhcp_a.config["subnet_ref"] == "subnet-a"
    assert dhcp_b.config["subnet_ref"] == "subnet-b"

    # Events are per-instance: requires field references the correct vm_name
    assert events_a["on_create"][0]["requires"] == ["aiqum-a"]
    assert events_b["on_create"][0]["requires"] == ["aiqum-b"]


def test_aiqum_empty_vlan_tag_attaches_untagged(tmp_path: Path) -> None:
    """An empty vlan_tag leaves the NIC untagged, so AIQUM can sit on an SDN vnet (#1138)."""
    envs = tmp_path / "envs"
    pkg = envs / "test" / "proxmox" / "aiqum-sdn"
    pkg.mkdir(parents=True)
    (pkg / "infrafoundry.yml").write_text(
        textwrap.dedent(
            """\
            name: aiqum-sdn
            description: "AIQUM on an SDN vnet"
            blueprint: aiqum
            variables:
              vm_name: aiqum-sdn
              vmid: 232
              target_node: node1
              disk_storage: local-lvm
              ip_address: "203.0.113.70"
              dhcp_subnet: demonet
              bridge: demolan
              vlan_tag: ""
              aiqum_admin_password: "pw"
              aiqum_admin_email: "a@example.com"
              aiqum_url_base: "http://web/aiqum"
              aiqum_rpm_sha256: "sha-placeholder"
              aiqum_pre_install_check_sha256: "sha-placeholder"
              aiqum_install7zip_sha256: "sha-placeholder"
              smtp_server: "smtp.example.com"
              smtp_user: "aiqum"
              smtp_password: "pw"
              ontap_cluster_ip: "203.0.113.80"
              ontap_admin_password: "pw"
            """
        )
    )
    loader = PackageLoader(envs, blueprint_resolver=BlueprintResolver(envs))

    resources, _events, _variables = loader.load_package(pkg, provider="proxmox", env_name="test")

    vm = next(r for r in resources if r.type == "vm")
    assert vm.config["network"][0]["bridge"] == "demolan"
    assert "tag" not in vm.config["network"][0]


@pytest.mark.parametrize(("balloon", "expected"), [(None, None), (0, None), (8192, 8192)])
def test_aiqum_balloon_is_rendered_only_when_set(
    tmp_path: Path, balloon: int | None, expected: int | None
) -> None:
    """A non-zero balloon input becomes the VM's balloon minimum (#1185)."""
    envs = tmp_path / "envs"
    pkg = envs / "test" / "proxmox" / "aiqum-balloon"
    pkg.mkdir(parents=True)
    extra = "" if balloon is None else f"\n              balloon: {balloon}"
    (pkg / "infrafoundry.yml").write_text(
        textwrap.dedent(
            f"""\
            name: aiqum-balloon
            description: "AIQUM with ballooning"
            blueprint: aiqum
            variables:
              vm_name: aiqum-balloon
              vmid: 233
              target_node: node1
              disk_storage: local-lvm
              ip_address: "203.0.113.72"
              dhcp_subnet: demonet
              aiqum_admin_password: "pw"
              aiqum_admin_email: "a@example.com"
              aiqum_url_base: "http://web/aiqum"
              aiqum_rpm_sha256: "sha-placeholder"
              aiqum_pre_install_check_sha256: "sha-placeholder"
              aiqum_install7zip_sha256: "sha-placeholder"
              smtp_server: "smtp.example.com"
              smtp_user: "aiqum"
              smtp_password: "pw"
              ontap_cluster_ip: "203.0.113.80"
              ontap_admin_password: "pw"{extra}
            """
        )
    )
    loader = PackageLoader(envs, blueprint_resolver=BlueprintResolver(envs))

    resources, _events, _variables = loader.load_package(pkg, provider="proxmox", env_name="test")

    vm = next(r for r in resources if r.type == "vm")
    assert vm.config["memory"] == 12288
    assert vm.config.get("balloon") == expected


AIQUM_DNS_VARIABLES = """\
name: aiqum-dns
blueprint: aiqum
variables:
  vm_name: {vm_name}
  vmid: {vmid}
  target_node: node1
  disk_storage: local-lvm
  ip_address: "{ip}"
  dhcp_subnet: subnet-a
  aiqum_admin_password: "pw"
  aiqum_admin_email: "a@example.com"
  aiqum_url_base: "http://web/aiqum"
  aiqum_rpm_sha256: "sha-placeholder"
  aiqum_pre_install_check_sha256: "sha-placeholder"
  aiqum_install7zip_sha256: "sha-placeholder"
  jumphost: "ansible@host"
  smtp_server: "smtp.example.com"
  smtp_user: "aiqum"
  smtp_password: "pw"
  ontap_cluster_ip: "192.0.2.220"
  ontap_admin_password: "pw"
"""


def _load_dns(
    tmp_path: Path,
    extra: str = "",
    vm_name: str = "aiqum-a",
    vmid: int = 230,
    ip: str = "198.51.100.51",
) -> list[ResourceConfig]:
    envs = tmp_path / "envs"
    package = envs / "test" / "proxmox" / vm_name
    package.mkdir(parents=True)
    (package / "infrafoundry.yml").write_text(
        AIQUM_DNS_VARIABLES.format(vm_name=vm_name, vmid=vmid, ip=ip) + textwrap.indent(extra, "  ")
    )
    loader = PackageLoader(envs, blueprint_resolver=BlueprintResolver(envs))
    resources, _events, _variables = loader.load_package(
        package, provider="proxmox", env_name="test"
    )
    return list(resources)


@pytest.mark.parametrize(
    "extra",
    ["", 'dns_domain: "lab.test"\n', 'publish_dns: "false"\ndns_domain: "lab.test"\n'],
    ids=["default", "domain-only", "quoted-false"],
)
def test_aiqum_no_dns_override_unless_publish_dns_is_true(tmp_path: Path, extra: str) -> None:
    resources = _load_dns(tmp_path, extra)

    assert {(r.provider, r.type, r.name) for r in resources} == {
        ("proxmox", "vm", "aiqum-a"),
        ("opnsense", "kea.dhcp4.reservations", "aiqum-a"),
    }


def test_aiqum_publish_dns_emits_override_matching_reservation(tmp_path: Path) -> None:
    resources = _load_dns(tmp_path, 'publish_dns: true\ndns_domain: "lab.test"\n')

    override = next(r for r in resources if r.type == "unbound.host_overrides")
    reservation = next(r for r in resources if r.type == "kea.dhcp4.reservations")
    assert override.provider == "opnsense"
    assert override.name == "aiqum-a-dns"
    assert override.config["hostname"] == reservation.config["hostname"] == "aiqum-a"
    assert override.config["server"] == reservation.config["ip_address"] == "198.51.100.51"
    assert override.config["domain"] == "lab.test"


def test_aiqum_publish_dns_without_domain_fails(tmp_path: Path) -> None:
    with pytest.raises(InvalidConfigurationError, match="dns_domain must be set when publish_dns"):
        _load_dns(tmp_path, "publish_dns: true\n")


def test_aiqum_dns_override_names_are_distinct_per_instance(tmp_path: Path) -> None:
    extra = 'publish_dns: true\ndns_domain: "lab.test"\n'
    a = _load_dns(tmp_path / "a", extra)
    b = _load_dns(tmp_path / "b", extra, vm_name="aiqum-b", vmid=231, ip="198.51.100.52")

    name_a = next(r.name for r in a if r.type == "unbound.host_overrides")
    name_b = next(r.name for r in b if r.type == "unbound.host_overrides")
    assert {name_a, name_b} == {"aiqum-a-dns", "aiqum-b-dns"}


def test_aiqum_cert_export_defaults_empty_and_declares_outputs(loader: PackageLoader) -> None:
    """Unset ``aiqum_cert_export`` is empty and the setup handler declares an output (#1648)."""
    _resources, events, variables = loader.load_package(
        PACKAGE_DIR, provider="proxmox", env_name="dev"
    )

    assert variables["aiqum_cert_export"] == ""
    handler = events["on_create"][0]
    # The loader renders the entry; unset renders empty, which ScriptHandler skips silently.
    assert handler["outputs"] == [{"source": "", "dest": "", "create_parent": False}]


def test_aiqum_cert_export_renders_into_outputs(tmp_path: Path) -> None:
    """With ``aiqum_cert_export`` set, the handler's outputs render to that path (#1648)."""
    envs = tmp_path / "envs"
    pkg = envs / "test" / "proxmox" / "aiqum"
    pkg.mkdir(parents=True)
    (pkg / "infrafoundry.yml").write_text(
        textwrap.dedent(
            """\
            name: aiqum
            description: "AIQUM"
            blueprint: aiqum
            variables:
              vm_name: aiqum
              vmid: 230
              target_node: node1
              disk_storage: local-lvm
              ip_address: "198.51.100.51"
              dhcp_subnet: subnet-a
              aiqum_admin_password: "pw"
              aiqum_admin_email: "a@example.com"
              aiqum_url_base: "http://web/aiqum"
              aiqum_rpm_sha256: "sha-placeholder"
              aiqum_pre_install_check_sha256: "sha-placeholder"
              aiqum_install7zip_sha256: "sha-placeholder"
              jumphost: "ansible@host"
              smtp_server: "smtp.example.com"
              smtp_user: "aiqum"
              smtp_password: "pw"
              ontap_cluster_ip: "192.0.2.220"
              ontap_admin_password: "pw"
              aiqum_cert_export: "/srv/config/envs/test/aiqum/aiqum-https.pem"
            """
        )
    )
    loader = PackageLoader(envs, blueprint_resolver=BlueprintResolver(envs))

    _resources, events, variables = loader.load_package(pkg, provider="proxmox", env_name="test")

    assert variables["aiqum_cert_export"] == "/srv/config/envs/test/aiqum/aiqum-https.pem"
    (entry,) = events["on_create"][0]["outputs"]
    assert entry == {
        "source": variables["aiqum_cert_export"],
        "dest": variables["aiqum_cert_export"],
        "create_parent": False,
    }


def test_aiqum_vm_carries_the_reservation_address_for_ip_tags(loader: PackageLoader) -> None:
    """The VM lists the reserved address so it is tagged with it (#1699)."""
    resources, _events, _variables = loader.load_package(
        PACKAGE_DIR, provider="proxmox", env_name="dev"
    )

    vm = next(r for r in resources if r.provider == "proxmox" and r.type == "vm")
    assert vm.config["ip_addresses"] == ["198.51.100.50"]


def test_aiqum_setup_handler_declares_config_repo_paths(loader: PackageLoader) -> None:
    """The setup handler has the certificate export path checked against the repo (#1957)."""
    _resources, events, _variables = loader.load_package(
        PACKAGE_DIR, provider="proxmox", env_name="dev"
    )

    assert events["on_create"][0]["config_repo_paths"] == ["aiqum_cert_export"]
