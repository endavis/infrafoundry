"""Unit tests for ESXi OVF deployment template rendering."""

import re
import subprocess
import sys
from pathlib import Path
from typing import Any, ClassVar

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.esxi import EsxiProvider
from infrafoundry.providers.esxi.vm_lookup import build_set_mac_script, build_vm_script, sq


@pytest.fixture
def provider(tmp_path: Path) -> EsxiProvider:
    """Create an EsxiProvider for template testing."""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    p = EsxiProvider(config_dir, output_dir)
    p.set_environment("test")
    return p


def _make_ovf_deployment(name: str = "ontap-node-01", **config_overrides: Any) -> ResourceConfig:
    """Helper to create an ovf_deployment ResourceConfig."""
    config: dict[str, Any] = {
        "host": "esxi-01",
        "ovf_source": "/path/to/vsim.ovf",
        "disk_store": "datastore1",
        "vm_name": "ontap-node-01",
        "network_map": {
            "hostonly": "PG-Cluster-esx-host01",
            "nat": "PG-Management-esx-host01",
        },
        **config_overrides,
    }
    return ResourceConfig(name=name, type="ovf_deployment", provider="esxi", config=config)


class TestOvfDeploymentTemplate:
    """Tests for ovf_deployment.tf.j2 template."""

    def test_basic_ovf_deployment(self, provider: EsxiProvider) -> None:
        """Basic OVF deployment should render terraform_data resource."""
        deployments = [_make_ovf_deployment()]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        assert 'resource "terraform_data" "ovf_ontap_node_01"' in content
        assert "ovftool" in content
        assert "triggers_replace" in content

    def test_network_map_renders_net_flags(self, provider: EsxiProvider) -> None:
        """Network map should render --net: flags for each OVF network."""
        deployments = [_make_ovf_deployment()]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        assert '--net:"hostonly"="PG-Cluster-esx-host01"' in content
        assert '--net:"nat"="PG-Management-esx-host01"' in content

    def test_host_alias_in_triggers(self, provider: EsxiProvider) -> None:
        """Host alias should be used in triggers_replace variable references."""
        deployments = [_make_ovf_deployment()]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        # Connection details stored in triggers_replace via var references
        assert "var.esxi_hostname_esxi_01" in content
        assert "var.esxi_username_esxi_01" in content
        assert "var.esxi_password_esxi_01" in content
        # Create provisioner uses self references
        assert "self.triggers_replace.esxi_username" in content
        assert "self.triggers_replace.esxi_hostname" in content

    def test_multiple_deployments(self, provider: EsxiProvider) -> None:
        """Multiple deployments should render multiple resources."""
        deployments = [
            _make_ovf_deployment("node-01", vm_name="ontap-01"),
            _make_ovf_deployment("node-02", vm_name="ontap-02", host="esxi-02"),
        ]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        assert 'resource "terraform_data" "ovf_node_01"' in content
        assert 'resource "terraform_data" "ovf_node_02"' in content
        assert "var.esxi_hostname_esxi_02" in content

    def test_name_normalization(self, provider: EsxiProvider) -> None:
        """Dashes in resource names should be converted to underscores."""
        deployments = [_make_ovf_deployment("my-ovf-vm")]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        assert '"ovf_my_ovf_vm"' in content

    def test_default_disk_mode_thin(self, provider: EsxiProvider) -> None:
        """Default disk mode should be thin."""
        deployments = [_make_ovf_deployment()]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        assert "-dm=thin" in content

    def test_custom_disk_mode(self, provider: EsxiProvider) -> None:
        """Custom disk mode should be rendered."""
        deployments = [_make_ovf_deployment(disk_mode="thick")]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        assert "-dm=thick" in content

    def test_power_on_default(self, provider: EsxiProvider) -> None:
        """Default power=on should render --powerOn flag."""
        deployments = [_make_ovf_deployment()]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        assert "--powerOn" in content

    def test_power_off(self, provider: EsxiProvider) -> None:
        """Power=off should not render --powerOn flag."""
        deployments = [_make_ovf_deployment(power="off")]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        assert "--powerOn" not in content

    def test_notes_rendered(self, provider: EsxiProvider) -> None:
        """Notes should be rendered as --annotation flag."""
        deployments = [_make_ovf_deployment(notes="ONTAP 9.17.1")]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        assert '--annotation="ONTAP 9.17.1"' in content

    def test_no_notes(self, provider: EsxiProvider) -> None:
        """Without notes, --annotation should not appear."""
        deployments = [_make_ovf_deployment()]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        assert "--annotation" not in content

    def test_destroy_provisioner(self, provider: EsxiProvider) -> None:
        """Destroy provisioner should use self references for SSH commands."""
        deployments = [_make_ovf_deployment(vm_name="ontap-node-01")]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        assert "when    = destroy" in content
        assert "vim-cmd vmsvc/power.off" in content
        assert "vim-cmd vmsvc/destroy" in content
        assert "self.triggers_replace.vm_name" in content
        assert "self.triggers_replace.esxi_hostname" in content
        assert "self.triggers_replace.esxi_password" in content
        assert "sshpass" in content

    def test_vm_name_defaults_to_resource_name(self, provider: EsxiProvider) -> None:
        """When vm_name is not set, resource name should be used in triggers."""
        deployment = _make_ovf_deployment("my-vm")
        del deployment.config["vm_name"]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": [deployment], "host_alias": EsxiProvider._host_alias},
        )
        assert "vm_name" in content
        assert '"my-vm"' in content

    def test_triggers_replace_block(self, provider: EsxiProvider) -> None:
        """Triggers replace block should contain config and connection details."""
        deployments = [_make_ovf_deployment()]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        assert "vm_name" in content
        assert '"ontap-node-01"' in content
        assert "ovf_source" in content
        assert '"/path/to/vsim.ovf"' in content
        assert '"esxi-01"' in content
        assert "esxi_hostname = var.esxi_hostname_esxi_01" in content
        assert "esxi_username = var.esxi_username_esxi_01" in content
        assert "esxi_password = var.esxi_password_esxi_01" in content

    def test_overwrite_flag(self, provider: EsxiProvider) -> None:
        """Overwrite=true should render --overwrite flag."""
        deployments = [_make_ovf_deployment(overwrite=True)]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        assert "--overwrite" in content

    def test_no_overwrite_by_default(self, provider: EsxiProvider) -> None:
        """By default --overwrite should not appear."""
        deployments = [_make_ovf_deployment()]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        assert "--overwrite" not in content

    def test_password_url_encoded_in_vi_url(self, provider: EsxiProvider) -> None:
        """Password should be URL-encoded in the vi:// URL to handle special chars."""
        deployments = [_make_ovf_deployment()]
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )
        assert "urllib.parse.quote" in content
        assert "self.triggers_replace.esxi_password" in content


class TestOvfDeploymentMacMap:
    """Tests for mac_map support in ovf_deployment template."""

    def _render_with_mac_map(self, provider: EsxiProvider, **config_overrides: Any) -> Any:
        """Helper to render template with mac_map config."""
        deployments = [_make_ovf_deployment(**config_overrides)]
        return provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {"ovf_deployments": deployments, "host_alias": EsxiProvider._host_alias},
        )

    def test_mac_map_suppresses_power_on(self, provider: EsxiProvider) -> None:
        """When mac_map is set, --powerOn should not appear in ovftool command."""
        content = self._render_with_mac_map(
            provider,
            mac_map={"ethernet0": "02:00:00:0A:01:01"},
        )
        assert "--powerOn" not in content

    def test_mac_map_set_mac_provisioner(self, provider: EsxiProvider) -> None:
        """mac_map should generate a provisioner that modifies VMX via SSH."""
        content = self._render_with_mac_map(
            provider,
            mac_map={"ethernet2": "02:00:00:0A:01:01"},
        )
        assert "vim-cmd vmsvc/getallvms" in content
        assert "02:00:00:0A:01:01" in content
        assert "ethernet2.addressType" in content
        assert "static" in content
        assert "ethernet2.generatedAddress" in content
        assert "FULL_PATH" in content

    def test_mac_map_power_on_provisioner(self, provider: EsxiProvider) -> None:
        """When mac_map is set and power=on, a power-on provisioner should exist."""
        content = self._render_with_mac_map(
            provider,
            mac_map={"ethernet0": "02:00:00:0A:01:01"},
            power="on",
        )
        assert "vim-cmd vmsvc/power.on" in content

    def test_mac_map_power_off_no_power_on(self, provider: EsxiProvider) -> None:
        """When mac_map is set and power=off, no power-on provisioner should exist."""
        content = self._render_with_mac_map(
            provider,
            mac_map={"ethernet0": "02:00:00:0A:01:01"},
            power="off",
        )
        assert "vim-cmd vmsvc/power.on" not in content
        assert "addressType" in content

    def test_mac_map_in_triggers_replace(self, provider: EsxiProvider) -> None:
        """MAC values should appear in triggers_replace for change detection."""
        content = self._render_with_mac_map(
            provider,
            mac_map={"ethernet0": "02:00:00:0A:01:01"},
        )
        assert "mac_ethernet0" in content
        assert '"02:00:00:0A:01:01"' in content

    def test_no_mac_map_unchanged(self, provider: EsxiProvider) -> None:
        """Without mac_map, template output should be unchanged (no MAC provisioners)."""
        content = self._render_with_mac_map(provider)
        assert "--powerOn" in content
        assert "addressType" not in content
        assert "FULL_PATH" not in content
        assert "vim-cmd vmsvc/power.on" not in content
        assert "mac_" not in content

    def test_mac_map_multiple_entries(self, provider: EsxiProvider) -> None:
        """Multiple mac_map entries should generate commands for each."""
        content = self._render_with_mac_map(
            provider,
            mac_map={
                "ethernet0": "02:00:00:0A:01:01",
                "ethernet1": "02:00:00:0A:01:02",
                "ethernet2": "02:00:00:0A:01:03",
                "ethernet3": "02:00:00:0A:01:04",
            },
        )
        assert "02:00:00:0A:01:01" in content
        assert "02:00:00:0A:01:02" in content
        assert "02:00:00:0A:01:03" in content
        assert "02:00:00:0A:01:04" in content
        assert "mac_ethernet0" in content
        assert "mac_ethernet1" in content
        assert "mac_ethernet2" in content
        assert "mac_ethernet3" in content
        assert "ethernet0.addressType" in content
        assert "ethernet3.addressType" in content

    def test_mac_map_ssh_auth_pattern(self, provider: EsxiProvider) -> None:
        """MAC provisioner should use the same SSH auth pattern (key then password)."""
        content = self._render_with_mac_map(
            provider,
            mac_map={"ethernet0": "02:00:00:0A:01:01"},
        )
        assert "BatchMode=yes" in content
        assert "sshpass" in content


GETALLVMS_HEADER = (
    "Vmid        Name                File                  Guest OS   Version   Annotation"
)


def _getallvms(*rows: str) -> str:
    """Build fake ``vim-cmd vmsvc/getallvms`` output from ready-made rows."""
    return "\n".join([GETALLVMS_HEADER, *rows]) + "\n"


def _write_fake_vim_cmd(
    tmp_path: Path, bin_dir: Path, vms: dict[str, tuple[str, str]], extra_rows: tuple[str, ...]
) -> None:
    """Write a fake ``vim-cmd`` that knows ``vms`` (id to name and .vmx path).

    It answers getallvms and get.summary, and appends every other call to a log.
    """
    rows = [f"{i}      {name}    {path}   otherGuest   vmx-19" for i, (name, path) in vms.items()]
    (tmp_path / "listing.txt").write_text(_getallvms(*rows, *extra_rows))
    for i, (name, path) in vms.items():
        quoted = name.replace('"', '\\"')
        (tmp_path / f"summary-{i}").write_text(
            "Listsummary:\n\n(vim.vm.Summary) {\n"
            f"   vm = 'vim.VirtualMachine:{i}', \n"
            "   guest = (vim.vm.Summary.GuestSummary) {\n"
            '      hostName = "guest.example.com", \n   }, \n'
            "   config = (vim.vm.Summary.ConfigSummary) {\n"
            f'      name = "{quoted}", \n      template = false, \n'
            f'      vmPathName = "{path}", \n'
            '      annotation = "free text\n      name = "web", \n", \n   }, \n}\n'
        )
    fake = bin_dir / "vim-cmd"
    fake.write_text(
        "#!/bin/sh\n"
        f'if [ "$1" = vmsvc/getallvms ]; then exec cat "{tmp_path}/listing.txt"; fi\n'
        f'if [ "$1" = vmsvc/get.summary ]; then exec cat "{tmp_path}/summary-$2"; fi\n'
        f'echo "$@" >> "{tmp_path}/calls.log"\n'
    )
    fake.chmod(0o755)


def _run_script(
    tmp_path: Path,
    script: str,
    name: str,
    vms: dict[str, tuple[str, str]],
    extra_rows: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    """Run a generated remote script against a fake ``vim-cmd``."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    _write_fake_vim_cmd(tmp_path, bin_dir, vms, extra_rows)
    return subprocess.run(
        ["/bin/sh", "-c", script],
        input=name + "\n",
        capture_output=True,
        text=True,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
        check=False,
    )


def _calls(tmp_path: Path) -> list[str]:
    log = tmp_path / "calls.log"
    return log.read_text().splitlines() if log.exists() else []


@pytest.mark.skipif(sys.platform == "win32", reason="runs a POSIX shell script with awk")
class TestExactVmNameSelection:
    """The generated remote script finds a VM only by its exact name."""

    VMS: ClassVar[dict[str, tuple[str, str]]] = {
        "1": ("web", "[ds1] web/web.vmx"),
        "2": ("web-2", "[ds1] web-2/web-2.vmx"),
        "3": ("my vm", "[ds 1] my vm/my vm.vmx"),
        "4": ("a.c", "[ds1] a.c/a.c.vmx"),
        "5": ("abc", "[ds1] abc/abc.vmx"),
        "6": ("web [x] y", "[ds1] web-x/web-x.vmx"),
        "7": ("dup", "[ds1] dup/dup.vmx"),
        "8": ("dup", "[ds2] dup/dup.vmx"),
        "9": ('say "hi"', "[ds1] hi/hi.vmx"),
        "10": ("a\\tb", "[ds1] tab/tab.vmx"),
    }

    def _power_on(self, tmp_path: Path, name: str) -> tuple[int, list[str]]:
        result = _run_script(tmp_path, build_vm_script("power_on"), name, self.VMS)
        return result.returncode, _calls(tmp_path)

    @pytest.mark.parametrize(
        ("name", "vm_id"),
        [
            ("web", "1"),
            ("my vm", "3"),
            ("a.c", "4"),
            ("web [x] y", "6"),
            ('say "hi"', "9"),
            ("a\\tb", "10"),
        ],
    )
    def test_only_the_exact_name_is_selected(self, tmp_path: Path, name: str, vm_id: str) -> None:
        """Spaces, brackets, quotes, backslashes and regex characters are plain text."""
        assert self._power_on(tmp_path, name) == (0, [f"vmsvc/power.on {vm_id}"])

    @pytest.mark.parametrize("name", [".*", "my", "web [x]", "WEB"])
    def test_other_names_select_nothing(self, tmp_path: Path, name: str) -> None:
        """A pattern, a first word or another case is not the name of a VM."""
        assert self._power_on(tmp_path, name) == (3, [])

    def test_name_that_looks_like_a_file_column(self, tmp_path: Path) -> None:
        """With 'web' gone, a VM called 'web [ds1] old' is not taken for it."""
        vms = {"6": ("web [ds1] old", "[ds1] old/old.vmx")}
        result = _run_script(tmp_path, build_vm_script("destroy"), "web", vms)
        assert result.returncode == 3
        assert "no VM named exactly" in result.stderr
        assert _calls(tmp_path) == []

    def test_annotation_line_that_looks_like_a_row(self, tmp_path: Path) -> None:
        """An annotation line with another VM's id does not redirect the action."""
        result = _run_script(
            tmp_path, build_vm_script("destroy"), "web", self.VMS, ("5  web  [ds1] abc/abc.vmx",)
        )
        assert result.returncode == 0, result.stderr
        assert _calls(tmp_path) == ["vmsvc/power.off 1", "vmsvc/destroy 1"]

    def test_unreadable_candidate_touches_nothing(self, tmp_path: Path) -> None:
        """A candidate that cannot be read stops the script: it could have the same name."""
        result = _run_script(
            tmp_path, build_vm_script("destroy"), "web", self.VMS, ("99  web  [ds1] w/w.vmx",)
        )
        assert result.returncode == 5
        assert _calls(tmp_path) == []

    def test_duplicate_name_touches_nothing(self, tmp_path: Path) -> None:
        """Two VMs with the exact name: nothing is powered off or destroyed."""
        result = _run_script(tmp_path, build_vm_script("destroy"), "dup", self.VMS)
        assert result.returncode == 4
        assert "more than one" in result.stderr
        assert _calls(tmp_path) == []

    def test_empty_name_touches_nothing(self, tmp_path: Path) -> None:
        """An empty name selects nothing."""
        result = _run_script(tmp_path, build_vm_script("destroy"), "", self.VMS)
        assert result.returncode == 2
        assert _calls(tmp_path) == []

    def test_unknown_action_rejected(self) -> None:
        """An unknown action is an error, not an empty script."""
        with pytest.raises(ValueError, match="unknown VM action"):
            build_vm_script("reboot")


@pytest.mark.skipif(sys.platform == "win32", reason="runs a POSIX shell script with awk")
class TestSetMacScript:
    """The generated remote script edits the .vmx file of the selected VM."""

    MACS: ClassVar[dict[str, str]] = {
        "ethernet0": "02:00:00:00:00:01",
        "ethernet1": "02:00:00:00:00:02",
    }

    def _run(self, tmp_path: Path, vmx_path: str) -> tuple[subprocess.CompletedProcess[str], Path]:
        """Run the script with the datastore root moved below ``tmp_path``."""
        datastore, _, rel = vmx_path.removeprefix("[").partition("] ")
        vmx = tmp_path / "volumes" / datastore / rel
        vmx.parent.mkdir(parents=True)
        vmx.write_text(
            'ethernet0.addressType = "generated"\n'
            'ethernet0.generatedAddress = "02:00:00:00:00:99"\n'
            'ethernet1.addressType = "static"\n'
            'ethernet1.address = "02:00:00:00:00:98"\n'
            'displayName = "web"\n'
        )
        script = build_set_mac_script(self.MACS)
        assert script.count("/vmfs/volumes") == 1
        script = script.replace("/vmfs/volumes", f"{tmp_path}/volumes")
        return _run_script(tmp_path, script, "web", {"1": ("web", vmx_path)}), vmx

    def test_sets_the_addresses(self, tmp_path: Path) -> None:
        """An address line is replaced or added, and the generated one is removed."""
        result, vmx = self._run(tmp_path, "[ds 1] my web/web.vmx")
        assert result.returncode == 0, result.stderr
        assert vmx.read_text().splitlines() == [
            'ethernet0.addressType = "static"',
            'ethernet1.addressType = "static"',
            'ethernet1.address = "02:00:00:00:00:02"',
            'displayName = "web"',
            'ethernet0.address = "02:00:00:00:00:01"',
        ]

    def test_path_is_never_read_as_shell_code(self, tmp_path: Path) -> None:
        """Quotes and command substitutions in the path are part of the file name."""
        result, vmx = self._run(tmp_path, "[ds1] a$(vim-cmd x)`vim-cmd y`'\"/web.vmx")
        assert result.returncode == 0, result.stderr
        assert "02:00:00:00:00:01" in vmx.read_text()
        assert _calls(tmp_path) == []

    @pytest.mark.parametrize(
        "mac_map",
        [{"ethernet0/d": "02:00:00:00:00:01"}, {"ethernet0": "02:00:00:00:00:01\n"}],
    )
    def test_malformed_entry_rejected(self, mac_map: dict[str, str]) -> None:
        """A card name or address with other characters does not reach the script."""
        with pytest.raises(ValueError, match="invalid mac_map entry"):
            build_set_mac_script(mac_map)


class TestOvfVmNameInTemplate:
    """How the template carries the VM name."""

    def _render(self, provider: EsxiProvider, **overrides: Any) -> str:
        return provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {
                "ovf_deployments": [_make_ovf_deployment(**overrides)],
                "host_alias": EsxiProvider._host_alias,
            },
        )

    def test_no_substring_grep_on_the_name(self, provider: EsxiProvider) -> None:
        """No provisioner greps the inventory for the name."""
        content = self._render(provider, mac_map={"ethernet0": "02:00:00:0A:01:01"})
        assert "getallvms | grep" not in content

    def test_every_provisioner_takes_the_name_from_self(self, provider: EsxiProvider) -> None:
        """Each provisioner, destroy included, reads the name through self only."""
        content = self._render(provider, mac_map={"ethernet0": "02:00:00:0A:01:01"})
        assert content.count("VM_NAME = self.triggers_replace.vm_name") == 4
        destroy = content.split("when    = destroy")[1]
        assert "var." not in destroy
        assert "deployment" not in destroy

    def test_terraform_expressions_only_read_connection_settings_from_self(
        self, provider: EsxiProvider
    ) -> None:
        """A shell ``${...}`` in a heredoc would be read by Terraform as an expression."""
        content = self._render(provider, mac_map={"ethernet0": "02:00:00:0A:01:01"})
        expressions = re.findall(r"(?<!\$)\$\{([^}]*)\}", content)
        assert expressions
        assert [e for e in expressions if "self.triggers_replace." not in e] == []
        assert "%{" not in content

    def test_name_with_hcl_and_shell_metacharacters_is_escaped(
        self, provider: EsxiProvider
    ) -> None:
        """A name with quotes, backslashes and template sequences stays one HCL string."""
        content = self._render(provider, vm_name='we"b ${x} %{y} \\z')
        assert 'vm_name       = "we\\"b $${x} %%{y} \\\\z"' in content
        assert '--name="$VM_NAME"' in content


@pytest.mark.skipif(sys.platform == "win32", reason="runs a POSIX shell script with awk")
class TestRenderedDestroyProvisioner:
    """Run the rendered destroy provisioner against a fake ssh and a fake vim-cmd."""

    def _run(
        self,
        provider: EsxiProvider,
        tmp_path: Path,
        vm_name: str,
        vms: dict[str, tuple[str, str]],
    ) -> list[str]:
        content = provider.render_template(
            "esxi/ovf_deployment.tf.j2",
            {
                "ovf_deployments": [_make_ovf_deployment(vm_name="placeholder")],
                "host_alias": EsxiProvider._host_alias,
            },
        )
        block = content.split("when    = destroy")[1]
        command = block.split("<<-EOT\n")[1].split("    EOT")[0]
        for attr, value in {
            "esxi_username": "admin",
            "esxi_hostname": "esxi.example.com",
            "esxi_password": "pw",
        }.items():
            command = command.replace("${self.triggers_replace." + attr + "}", value)
        assert "${" not in command
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        # The fake ssh runs the remote command locally, with the stdin it was given.
        (bin_dir / "ssh").write_text('#!/bin/sh\nfor last; do :; done\nexec /bin/sh -c "$last"\n')
        _write_fake_vim_cmd(tmp_path, bin_dir, vms, ())
        for f in bin_dir.iterdir():
            f.chmod(0o755)
        subprocess.run(
            ["/bin/sh", "-c", command],
            env={"PATH": f"{bin_dir}:/usr/bin:/bin", "VM_NAME": vm_name},
            capture_output=True,
            text=True,
            check=False,
        )
        return _calls(tmp_path)

    def test_destroy_targets_only_the_exact_name(
        self, provider: EsxiProvider, tmp_path: Path
    ) -> None:
        """With 'web' gone, only 'web-2' is left and nothing is destroyed."""
        vms = {"2": ("web-2", "[ds1] web-2/web-2.vmx")}
        assert self._run(provider, tmp_path, "web", vms) == []

    def test_destroy_with_quote_in_name_and_script(
        self, provider: EsxiProvider, tmp_path: Path
    ) -> None:
        """The single quotes of the awk program survive the quoting, and the VM is destroyed."""
        vms = {"1": ("web", "[ds1] web/web.vmx"), "2": ("it's", "[ds1] its/its.vmx")}
        assert self._run(provider, tmp_path, "it's", vms) == [
            "vmsvc/power.off 2",
            "vmsvc/destroy 2",
        ]

    def test_sq_round_trips(self) -> None:
        """Text with single quotes comes back unchanged through a single-quoted word."""
        script = build_vm_script("destroy")
        out = subprocess.run(
            ["/bin/sh", "-c", "printf %s '" + sq(script) + "'"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert out.stdout == script
