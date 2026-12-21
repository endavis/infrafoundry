"""Unit tests: the ESXi OVF deployment gets its connection settings from the environment.

The settings are not in ``triggers_replace``. Each provisioner, destroy included, reads
``TF_VAR_esxi_{hostname,username,password}_<alias>`` from the environment of the terraform
process, which ``local-exec`` inherits.
"""

import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.esxi import EsxiProvider

PASSWORD = "p@ss w/rd'1"  # fake, with characters that need quoting

_CONNECTION_ENV = {
    "TF_VAR_esxi_hostname_esxi_01": "esxi.example.com",
    "TF_VAR_esxi_username_esxi_01": "admin",
    "TF_VAR_esxi_password_esxi_01": PASSWORD,
}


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


def _render(provider: EsxiProvider, **overrides: Any) -> str:
    """Render one deployment with a MAC map, so that all four provisioners exist."""
    config: dict[str, Any] = {
        "host": "esxi-01",
        "ovf_source": "/path/to/vsim.ovf",
        "disk_store": "datastore1",
        "vm_name": "ontap-node-01",
        "network_map": {"nat": "PG-Management"},
        "mac_map": {"ethernet0": "02:00:00:0A:01:01"},
        **overrides,
    }
    deployment = ResourceConfig(
        name="ontap-node-01", type="ovf_deployment", provider="esxi", config=config
    )
    return provider.render_template(
        "esxi/ovf_deployment.tf.j2",
        {"ovf_deployments": [deployment], "host_alias": EsxiProvider._host_alias},
    )


def _commands(content: str) -> list[str]:
    """Return the command of each provisioner in order, with the source path filled in."""
    found = re.findall(r"<<-EOT\n(.*?)\n    EOT", content, flags=re.DOTALL)
    return [c.replace("${self.triggers_replace.ovf_source}", "/path/to/vsim.ovf") for c in found]


class TestRenderedTemplate:
    """What the rendered Terraform holds."""

    def test_triggers_replace_keys(self, provider: EsxiProvider) -> None:
        """Only what describes the deployment is in triggers_replace."""
        content = _render(provider)
        block = content.split("triggers_replace = {")[1].split("}")[0]
        keys = re.findall(r"^\s*(\w+)\s*=", block, flags=re.MULTILINE)
        assert keys == ["vm_name", "ovf_source", "host", "mac_ethernet0"]

    def test_no_connection_setting_in_terraform_expressions(self, provider: EsxiProvider) -> None:
        """No provisioner reads a variable or a stored connection setting from Terraform."""
        content = _render(provider)
        assert "var." not in content
        assert "triggers_replace.esxi_" not in content
        assert content.count("ESXI_HOST = self.triggers_replace.host") == 4

    def test_password_is_not_on_a_command_line(self, provider: EsxiProvider) -> None:
        """ssh gets the password through SSHPASS, set for that one command only."""
        content = _render(provider)
        assert "sshpass -p" not in content
        assert content.count('SSHPASS="$esxi_password" sshpass -e ssh') == 3
        assert "export SSHPASS" not in content

    def test_every_provisioner_checks_before_it_contacts_anything(
        self, provider: EsxiProvider
    ) -> None:
        """The missing-setting check comes before ovftool, ssh and sshpass."""
        commands = _commands(_render(provider))
        assert len(commands) == 4
        for command in commands:
            check = command.index("missing environment variable")
            for tool in ("ovftool ", "ssh $SSH_OPTS", "sshpass -e"):
                if tool in command:
                    assert check < command.index(tool)


@pytest.mark.skipif(sys.platform == "win32", reason="runs POSIX shell scripts and stand-in tools")
class TestRenderedProvisionersRun:
    """Run each rendered provisioner with stand-in tools and check argv and environment."""

    @pytest.fixture
    def bin_dir(self, tmp_path: Path) -> Path:
        """Create stand-ins that log their argv and whether SSHPASS is set."""
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        log = tmp_path / "log"
        for tool in ("ovftool", "sshpass"):
            body = f'{{ echo "TOOL {tool}"; echo "SSHPASS=${{SSHPASS-unset}}"; '
            body += f'printf "ARG %s\\n" "$@"; }} >> {log}\n'
            if tool == "sshpass":
                body += 'shift; exec "$@"\n'
            (bin_dir / tool).write_text("#!/bin/sh\n" + body)
        # The key based try (BatchMode) fails, so the password try runs too.
        (bin_dir / "ssh").write_text(
            "#!/bin/sh\ncat > /dev/null\n"
            f'{{ echo "TOOL ssh"; echo "SSHPASS=${{SSHPASS-unset}}"; '
            f'printf "ARG %s\\n" "$1" "$2" "$3" "$4" "$5"; }} >> {log}\n'
            'case "$*" in *BatchMode*) exit 255;; esac\nexit 0\n'
        )
        for f in bin_dir.iterdir():
            f.chmod(0o755)
        return bin_dir

    @staticmethod
    def _run(
        provider: EsxiProvider, bin_dir: Path, index: int, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        run_env = {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "VM_NAME": "ontap-node-01",
            "ESXI_HOST": "esxi-01",
            **_CONNECTION_ENV,
        }
        run_env.update(env or {})
        return subprocess.run(
            ["/bin/sh", "-c", _commands(_render(provider))[index]],
            env=run_env,
            capture_output=True,
            text=True,
            check=False,
        )

    @staticmethod
    def _log(tmp_path: Path) -> str:
        log = tmp_path / "log"
        return log.read_text() if log.exists() else ""

    @pytest.mark.parametrize("index", [1, 2, 3])
    def test_ssh_steps_use_sshpass_e(
        self, provider: EsxiProvider, tmp_path: Path, bin_dir: Path, index: int
    ) -> None:
        """MAC, power-on and destroy: user and host from the environment, password off argv."""
        result = self._run(provider, bin_dir, index)
        assert result.returncode == 0, result.stderr
        log = self._log(tmp_path)
        assert "ARG admin@esxi.example.com" in log
        assert "ARG -e" in log
        assert "ARG -p" not in log
        # The key based try has no SSHPASS; sshpass and the ssh it starts have it.
        blocks = log.split("TOOL ")[1:]
        assert blocks[0].startswith("ssh") and "SSHPASS=unset" in blocks[0]
        assert blocks[1].startswith("sshpass") and f"SSHPASS={PASSWORD}" in blocks[1]
        # The password is only ever in an SSHPASS line, never in an argument or in output.
        assert PASSWORD not in re.sub(r"SSHPASS=.*", "", log)
        assert PASSWORD not in result.stdout + result.stderr

    def test_create_step_builds_the_target_from_the_environment(
        self, provider: EsxiProvider, tmp_path: Path, bin_dir: Path
    ) -> None:
        """ovftool gets the encoded login in its target; SSHPASS is not set for it."""
        result = self._run(provider, bin_dir, 0)
        assert result.returncode == 0, result.stderr
        log = self._log(tmp_path)
        assert "ARG vi://admin:p%40ss%20w%2Frd%271@esxi.example.com" in log
        assert "ARG --name=ontap-node-01" in log
        assert "SSHPASS=unset" in log
        assert PASSWORD not in log
        assert PASSWORD not in result.stdout + result.stderr

    @pytest.mark.parametrize("index", [0, 1, 2, 3])
    @pytest.mark.parametrize("setting", ["hostname", "username", "password"])
    def test_missing_setting_stops_before_anything_is_contacted(
        self, provider: EsxiProvider, tmp_path: Path, bin_dir: Path, index: int, setting: str
    ) -> None:
        """The message names the variable and no tool runs."""
        name = f"TF_VAR_esxi_{setting}_esxi_01"
        result = self._run(provider, bin_dir, index, {name: ""})
        assert result.returncode == 1
        assert f"missing environment variable {name}" in result.stderr
        assert self._log(tmp_path) == ""

    def test_variable_not_in_the_environment_stops_too(
        self, provider: EsxiProvider, tmp_path: Path, bin_dir: Path
    ) -> None:
        """A variable absent from the environment is reported the same way."""
        result = subprocess.run(
            ["/bin/sh", "-c", _commands(_render(provider))[3]],
            env={"PATH": f"{bin_dir}:/usr/bin:/bin", "VM_NAME": "x", "ESXI_HOST": "esxi-01"},
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 1
        assert "missing environment variable TF_VAR_esxi_hostname_esxi_01" in result.stderr
        assert self._log(tmp_path) == ""

    def test_host_name_that_is_not_an_alias_is_refused(
        self, provider: EsxiProvider, tmp_path: Path, bin_dir: Path
    ) -> None:
        """A host name with shell characters never reaches a variable name or eval."""
        result = self._run(provider, bin_dir, 3, {"ESXI_HOST": "a b; echo hi"})
        assert result.returncode == 1
        assert "invalid ESXi host name" in result.stderr
        assert "hi" not in result.stdout
        assert self._log(tmp_path) == ""

    def test_dotted_host_name_maps_to_its_alias(
        self, provider: EsxiProvider, tmp_path: Path, bin_dir: Path
    ) -> None:
        """Dots and hyphens become underscores, as in the variable declarations."""
        env = {
            "ESXI_HOST": "esx-1.example.com",
            "TF_VAR_esxi_hostname_esx_1_example_com": "192.0.2.77",
            "TF_VAR_esxi_username_esx_1_example_com": "ops",
            "TF_VAR_esxi_password_esx_1_example_com": "pw2",
        }
        result = self._run(provider, bin_dir, 2, env)
        assert result.returncode == 0, result.stderr
        assert "ARG ops@192.0.2.77" in self._log(tmp_path)
