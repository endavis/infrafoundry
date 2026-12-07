"""Unit tests for OCI provider."""

from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.oci import OCIProvider


@pytest.fixture
def tmp_dirs(tmp_path: Path) -> Any:
    """Create temporary config and output directories."""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    return config_dir, output_dir


@pytest.fixture
def provider(tmp_dirs: Any) -> OCIProvider:
    """Create an OCIProvider instance."""
    config_dir, output_dir = tmp_dirs
    return OCIProvider(config_dir, output_dir)


def test_provider_init(provider: OCIProvider) -> None:
    """Test provider initializes with correct name."""
    assert provider.name == "oci"


def test_get_resource_types(provider: OCIProvider) -> None:
    """Test supported resource types."""
    types = provider.get_resource_types()
    assert "vcn" in types
    assert "subnet" in types
    assert "instance" in types


def test_get_dependencies(provider: OCIProvider) -> None:
    """Test resource dependency graph."""
    deps = provider.get_dependencies()
    assert deps["vcn"] == []
    assert deps["subnet"] == ["vcn"]
    assert "vcn" in deps["instance"]
    assert "subnet" in deps["instance"]


def test_validate_config_valid(provider: OCIProvider) -> None:
    """Test config validation with required fields."""
    assert provider.validate_config({"name": "test"}) is True


def test_validate_config_invalid(provider: OCIProvider) -> None:
    """Test config validation with missing fields."""
    assert provider.validate_config({}) is False


def test_generate_terraform_creates_files(provider: OCIProvider, tmp_dirs: Any) -> None:
    """Test that generate_terraform creates expected files."""
    _config_dir, output_dir = tmp_dirs
    provider.set_environment("test")

    resources = [
        ResourceConfig(
            name="test-vcn",
            type="vcn",
            provider="oci",
            config={
                "cidr_block": "192.0.2.0/24",
                "dns_label": "testvcn",
                "internet_gateway": True,
            },
        ),
        ResourceConfig(
            name="public-subnet",
            type="subnet",
            provider="oci",
            config={
                "vcn": "test-vcn",
                "cidr_block": "192.0.2.0/25",
                "dns_label": "public",
                "public": True,
            },
        ),
        ResourceConfig(
            name="test-instance",
            type="instance",
            provider="oci",
            config={
                "shape": "VM.Standard.A1.Flex",
                "shape_config": {"ocpus": 1, "memory_in_gbs": 6},
                "subnet": "public-subnet",
                "image": "ocid1.image.oc1.iad.example",
                "ssh_authorized_keys": ["ssh-rsa AAAA..."],
            },
        ),
    ]

    provider.generate_terraform(resources)

    terraform_dir = output_dir / "test" / "terraform" / "oci"
    assert (terraform_dir / "provider.tf").exists()
    assert (terraform_dir / "variables.tf").exists()
    assert (terraform_dir / "vcn.tf").exists()
    assert (terraform_dir / "instances.tf").exists()
    assert (terraform_dir / "outputs.tf").exists()


def test_generate_terraform_vcn_content(provider: OCIProvider, tmp_dirs: Any) -> None:
    """Test VCN terraform content."""
    _config_dir, output_dir = tmp_dirs
    provider.set_environment("test")

    resources = [
        ResourceConfig(
            name="my-vcn",
            type="vcn",
            provider="oci",
            config={
                "cidr_block": "192.0.2.0/24",
                "dns_label": "myvcn",
            },
        ),
    ]

    provider.generate_terraform(resources)

    terraform_dir = output_dir / "test" / "terraform" / "oci"
    vcn_content = (terraform_dir / "vcn.tf").read_text()
    assert "oci_core_vcn" in vcn_content
    assert "192.0.2.0/24" in vcn_content
    assert "myvcn" in vcn_content


def test_generate_terraform_instance_with_shape_config(
    provider: OCIProvider, tmp_dirs: Any
) -> None:
    """Test instance terraform with flex shape config."""
    _config_dir, output_dir = tmp_dirs
    provider.set_environment("test")

    resources = [
        ResourceConfig(
            name="public-subnet",
            type="subnet",
            provider="oci",
            config={
                "vcn": "test-vcn",
                "cidr_block": "192.0.2.0/25",
                "public": True,
            },
        ),
        ResourceConfig(
            name="flex-instance",
            type="instance",
            provider="oci",
            config={
                "shape": "VM.Standard.A1.Flex",
                "shape_config": {"ocpus": 2, "memory_in_gbs": 12},
                "subnet": "public-subnet",
                "image": "ocid1.image.oc1.iad.example",
            },
        ),
    ]

    provider.generate_terraform(resources)

    terraform_dir = output_dir / "test" / "terraform" / "oci"
    content = (terraform_dir / "instances.tf").read_text()
    assert "VM.Standard.A1.Flex" in content
    assert "ocpus" in content
    assert "memory_in_gbs" in content


def test_generate_ansible_creates_files(provider: OCIProvider, tmp_dirs: Any) -> None:
    """Test that generate_ansible creates playbook, inventory, and ansible.cfg."""
    _config_dir, output_dir = tmp_dirs
    provider.set_environment("test")

    resources = [
        ResourceConfig(
            name="test-instance",
            type="instance",
            provider="oci",
            config={
                "shape": "VM.Standard.A1.Flex",
                "subnet": "public-subnet",
                "image": "ocid1.image.oc1.iad.example",
                "ansible_roles": ["common", "docker"],
            },
        ),
    ]

    provider.generate_ansible(resources)

    ansible_dir = output_dir / "test" / "ansible" / "oci"
    assert (ansible_dir / "ansible.cfg").exists()
    assert (ansible_dir / "playbook.yml").exists()
    assert (ansible_dir / "inventory.yml").exists()


def test_generate_ansible_playbook_content(provider: OCIProvider, tmp_dirs: Any) -> None:
    """Test playbook creates per-role plays with correct host groups."""
    _config_dir, output_dir = tmp_dirs
    provider.set_environment("test")

    resources = [
        ResourceConfig(
            name="web-server",
            type="instance",
            provider="oci",
            config={
                "shape": "VM.Standard.A1.Flex",
                "subnet": "public-subnet",
                "image": "ocid1.image.oc1.iad.example",
                "ansible_roles": ["nginx"],
            },
        ),
    ]

    provider.generate_ansible(resources)

    ansible_dir = output_dir / "test" / "ansible" / "oci"
    content = (ansible_dir / "playbook.yml").read_text()
    assert "Apply nginx" in content
    assert "nginx_hosts" in content
    assert "- nginx" in content


def test_generate_ansible_inventory_content(provider: OCIProvider, tmp_dirs: Any) -> None:
    """Test inventory contains per-role groups with instance entries."""
    _config_dir, output_dir = tmp_dirs
    provider.set_environment("test")

    resources = [
        ResourceConfig(
            name="my-instance",
            type="instance",
            provider="oci",
            config={
                "shape": "VM.Standard.A1.Flex",
                "subnet": "public-subnet",
                "image": "ocid1.image.oc1.iad.example",
                "ssh_user": "opc",
                "ansible_roles": ["common"],
            },
        ),
    ]

    provider.generate_ansible(resources)

    ansible_dir = output_dir / "test" / "ansible" / "oci"
    content = (ansible_dir / "inventory.yml").read_text()
    assert "common_hosts" in content
    assert "my-instance" in content
    assert "opc" in content


def test_cloud_init_snippets_missing_file(provider: OCIProvider, tmp_dirs: Any) -> None:
    """Test cloud-init snippets with missing file does not raise."""
    _config_dir, _output_dir = tmp_dirs
    provider.set_environment("test")

    resources = [
        ResourceConfig(
            name="test-instance",
            type="instance",
            provider="oci",
            config={
                "shape": "VM.Standard.A1.Flex",
                "subnet": "public-subnet",
                "image": "ocid1.image.oc1.iad.example",
                "cloud_init_snippets": ["nonexistent"],
            },
        ),
    ]

    # Should not raise with fail_on_missing_snippets=False (default)
    provider.generate_terraform(resources)


def test_cloud_init_snippets_fail_on_missing(provider: OCIProvider, tmp_dirs: Any) -> None:
    """Test cloud-init snippets raises when configured to fail."""
    _config_dir, _output_dir = tmp_dirs
    provider.set_environment("test")
    provider.fail_on_missing_snippets = True

    resources = [
        ResourceConfig(
            name="test-instance",
            type="instance",
            provider="oci",
            config={
                "shape": "VM.Standard.A1.Flex",
                "subnet": "public-subnet",
                "image": "ocid1.image.oc1.iad.example",
                "cloud_init_snippets": ["nonexistent"],
            },
        ),
    ]

    with pytest.raises(FileNotFoundError):
        provider.generate_terraform(resources)


def test_cloud_init_snippets_merge(provider: OCIProvider, tmp_dirs: Any) -> None:
    """Test cloud-init snippets are merged into config."""
    config_dir, output_dir = tmp_dirs
    provider.set_environment("test")

    # Create snippet file
    snippets_dir = config_dir / "test" / "files" / "cloud-init-snippets"
    snippets_dir.mkdir(parents=True)
    (snippets_dir / "base.yaml").write_text(
        "packages:\n  - curl\n  - wget\nruncmd:\n  - echo hello\n"
    )

    resources = [
        ResourceConfig(
            name="test-instance",
            type="instance",
            provider="oci",
            config={
                "shape": "VM.Standard.A1.Flex",
                "subnet": "public-subnet",
                "image": "ocid1.image.oc1.iad.example",
                "cloud_init_snippets": ["base"],
            },
        ),
    ]

    provider.generate_terraform(resources)

    terraform_dir = output_dir / "test" / "terraform" / "oci"
    content = (terraform_dir / "instances.tf").read_text()
    assert "user_data" in content


def test_provider_terraform_provider_content(provider: OCIProvider, tmp_dirs: Any) -> None:
    """Test provider.tf content."""
    _config_dir, output_dir = tmp_dirs
    provider.set_environment("test")

    resources = [
        ResourceConfig(
            name="test-vcn",
            type="vcn",
            provider="oci",
            config={"cidr_block": "192.0.2.0/24"},
        ),
    ]

    provider.generate_terraform(resources)

    terraform_dir = output_dir / "test" / "terraform" / "oci"
    content = (terraform_dir / "provider.tf").read_text()
    assert "oracle/oci" in content
    assert "var.oci_tenancy_ocid" in content
    assert "var.oci_region" in content


def test_generate_terraform_only_instances(provider: OCIProvider, tmp_dirs: Any) -> None:
    """Test generating terraform with only instances."""
    _config_dir, output_dir = tmp_dirs
    provider.set_environment("test")

    resources = [
        ResourceConfig(
            name="standalone",
            type="instance",
            provider="oci",
            config={
                "shape": "VM.Standard.E4.Flex",
                "subnet": "existing-subnet",
                "image": "ocid1.image.oc1.iad.example",
            },
        ),
    ]

    provider.generate_terraform(resources)

    terraform_dir = output_dir / "test" / "terraform" / "oci"
    assert (terraform_dir / "instances.tf").exists()
    assert not (terraform_dir / "vcn.tf").exists()


def test_generate_terraform_with_nat_gateway(provider: OCIProvider, tmp_dirs: Any) -> None:
    """Test full terraform generation with NAT gateway produces correct vcn.tf."""
    _config_dir, output_dir = tmp_dirs
    provider.set_environment("test")

    resources = [
        ResourceConfig(
            name="k3s-vcn",
            type="vcn",
            provider="oci",
            config={
                "cidr_block": "192.0.2.0/24",
                "internet_gateway": True,
                "nat_gateway": True,
            },
        ),
        ResourceConfig(
            name="public-subnet",
            type="subnet",
            provider="oci",
            config={
                "vcn": "k3s-vcn",
                "cidr_block": "192.0.2.0/25",
                "public": True,
            },
        ),
        ResourceConfig(
            name="private-subnet",
            type="subnet",
            provider="oci",
            config={
                "vcn": "k3s-vcn",
                "cidr_block": "198.51.100.0/24",
                "public": False,
            },
        ),
    ]

    provider.generate_terraform(resources)

    terraform_dir = output_dir / "test" / "terraform" / "oci"
    vcn_content = (terraform_dir / "vcn.tf").read_text()

    # NAT gateway and private route table present
    assert "oci_core_nat_gateway" in vcn_content
    assert "k3s_vcn_private_rt" in vcn_content
    assert "k3s_vcn_nat" in vcn_content

    # Public subnet uses public_rt
    assert "oci_core_route_table.k3s_vcn_public_rt.id" in vcn_content

    # Private subnet uses private_rt
    assert "oci_core_route_table.k3s_vcn_private_rt.id" in vcn_content


def test_generate_ansible_with_ansible_host_override(provider: OCIProvider, tmp_dirs: Any) -> None:
    """Test ansible inventory uses ansible_host override when set."""
    _config_dir, output_dir = tmp_dirs
    provider.set_environment("test")

    custom_host = "custom-ansible-host-override"
    resources = [
        ResourceConfig(
            name="ts-node",
            type="instance",
            provider="oci",
            config={
                "shape": "VM.Standard.A1.Flex",
                "subnet": "public-subnet",
                "image": "ocid1.image.oc1.iad.example",
                "ansible_host": custom_host,
                "ansible_roles": ["common"],
            },
        ),
    ]

    provider.generate_ansible(resources)

    ansible_dir = output_dir / "test" / "ansible" / "oci"
    content = (ansible_dir / "inventory.yml").read_text()
    assert custom_host in content
    assert "oci_core_instance" not in content


def test_generate_ansible_filters_non_instances(provider: OCIProvider, tmp_dirs: Any) -> None:
    """Test that generate_ansible only includes instance resources."""
    _config_dir, output_dir = tmp_dirs
    provider.set_environment("test")

    resources = [
        ResourceConfig(
            name="my-vcn",
            type="vcn",
            provider="oci",
            config={"cidr_block": "192.0.2.0/24"},
        ),
        ResourceConfig(
            name="my-instance",
            type="instance",
            provider="oci",
            config={
                "shape": "VM.Standard.A1.Flex",
                "subnet": "public-subnet",
                "image": "ocid1.image.oc1.iad.example",
                "ansible_roles": ["common"],
            },
        ),
    ]

    provider.generate_ansible(resources)

    ansible_dir = output_dir / "test" / "ansible" / "oci"
    content = (ansible_dir / "inventory.yml").read_text()
    assert "my-instance" in content
    assert "my-vcn" not in content


def _generate_with_settings(provider: OCIProvider, tmp_dirs: Any, settings: str) -> Path:
    config_dir, output_dir = tmp_dirs
    env_dir = config_dir / "test"
    env_dir.mkdir()
    (env_dir / "settings.yaml").write_text(settings)
    provider.set_environment("test")
    provider.generate_terraform(
        [
            ResourceConfig(
                name="test-vcn",
                type="vcn",
                provider="oci",
                config={"cidr_block": "192.0.2.0/24"},
            )
        ]
    )
    return Path(output_dir / "test" / "terraform" / "oci")


_BASE_SETTINGS = """name: test
provider_settings:
  oci:
    tenancy_ocid: ocid1.tenancy.oc1..example
    user_ocid: ocid1.user.oc1..example
    fingerprint: "aa:bb:cc:dd:ee:ff:00:11"
    private_key_path: /keys/key.pem
    region: us-phoenix-1
"""


def test_pass_phrase_adds_sensitive_variable_and_env_var(
    provider: OCIProvider, tmp_dirs: Any
) -> None:
    """A configured pass_phrase reaches Terraform only via a sensitive TF_VAR."""
    placeholder = "placeholder-pass-phrase"
    tf_dir = _generate_with_settings(
        provider, tmp_dirs, _BASE_SETTINGS + f"    pass_phrase: {placeholder}\n"
    )
    provider_tf = (tf_dir / "provider.tf").read_text()
    variables_tf = (tf_dir / "variables.tf").read_text()
    assert "private_key_password = var.oci_private_key_password" in provider_tf
    assert 'variable "oci_private_key_password"' in variables_tf
    assert (
        "sensitive   = true"
        in variables_tf.split('variable "oci_private_key_password"')[1].split("}")[0]
    )
    for generated in tf_dir.iterdir():
        assert placeholder not in generated.read_text()
    assert provider.get_terraform_env_vars()["TF_VAR_oci_private_key_password"] == placeholder


def test_no_pass_phrase_leaves_generated_files_unchanged(
    provider: OCIProvider, tmp_dirs: Any
) -> None:
    """Without pass_phrase there is no password argument, variable or env var."""
    tf_dir = _generate_with_settings(provider, tmp_dirs, _BASE_SETTINGS)
    assert "private_key_password" not in (tf_dir / "provider.tf").read_text()
    assert "oci_private_key_password" not in (tf_dir / "variables.tf").read_text()
    assert "TF_VAR_oci_private_key_password" not in provider.get_terraform_env_vars()


def test_pass_phrase_uri_resolving_empty_declares_no_variable(
    provider: OCIProvider, tmp_dirs: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A secret://env pass_phrase whose variable is empty is treated as unset (#1828)."""
    monkeypatch.setenv("OCI_KEY_PASSPHRASE_TEST", "")
    tf_dir = _generate_with_settings(
        provider,
        tmp_dirs,
        _BASE_SETTINGS + "    pass_phrase: secret://env/OCI_KEY_PASSPHRASE_TEST\n",
    )
    assert "private_key_password" not in (tf_dir / "provider.tf").read_text()
    assert "oci_private_key_password" not in (tf_dir / "variables.tf").read_text()
    assert "TF_VAR_oci_private_key_password" not in provider.get_terraform_env_vars()


def test_pass_phrase_uri_resolving_set_declares_variable(
    provider: OCIProvider, tmp_dirs: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A secret://env pass_phrase with a value declares the variable and the env var."""
    monkeypatch.setenv("OCI_KEY_PASSPHRASE_TEST", "placeholder-pass-phrase")
    tf_dir = _generate_with_settings(
        provider,
        tmp_dirs,
        _BASE_SETTINGS + "    pass_phrase: secret://env/OCI_KEY_PASSPHRASE_TEST\n",
    )
    assert 'variable "oci_private_key_password"' in (tf_dir / "variables.tf").read_text()
    env_vars = provider.get_terraform_env_vars()
    assert env_vars["TF_VAR_oci_private_key_password"] == "placeholder-pass-phrase"
