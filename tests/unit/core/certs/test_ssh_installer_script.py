"""``SshCertificateInstaller.run_script``: one strict remote script, no stdin (#1687)."""

from __future__ import annotations

import subprocess

import pytest

from infrafoundry.core.certs.install import CertificateTarget, TargetEndpoint
from infrafoundry.core.certs.models import CertificateInstallError
from infrafoundry.core.certs.ssh_installer import SshCertificateInstaller

from .fakes import FakeRun

pytestmark = pytest.mark.unit


def target(**over: object) -> CertificateTarget:
    values: dict[str, object] = {
        "provider": "openwrt",
        "resource": "router-a",
        "key_path": "",
        "endpoint": TargetEndpoint(address="192.0.2.2", port=22, user="root"),
    }
    values.update(over)
    return CertificateTarget(**values)  # type: ignore[arg-type]


def test_the_script_runs_strictly_with_no_stdin() -> None:
    run = FakeRun()
    SshCertificateInstaller(run).run_script(target(), "echo hi", "checking")
    ((argv, kwargs),) = run.calls
    for option in ("BatchMode=yes", "StrictHostKeyChecking=yes", "ConnectTimeout=10"):
        assert option in argv
    assert "root@192.0.2.2" in argv
    assert argv[-1] == "sh -c 'echo hi'"
    assert kwargs["input"] is None


def test_a_failure_names_the_step_exit_code_and_last_stderr_line() -> None:
    run = FakeRun(returncode=20, stderr="first\nnot a GL.iNet firmware\n")
    with pytest.raises(CertificateInstallError) as raised:
        SshCertificateInstaller(run).run_script(target(), "x", "checking")
    assert str(raised.value) == ("checking on 'router-a' failed (exit 20): not a GL.iNet firmware")


def test_a_host_key_failure_carries_the_hint() -> None:
    run = FakeRun(returncode=255, stderr="Host key verification failed.\n")
    with pytest.raises(CertificateInstallError) as raised:
        SshCertificateInstaller(run).run_script(target(), "x", "checking")
    assert "192.0.2.2" in str(raised.value)


def test_a_timeout_and_a_missing_ssh_are_install_errors() -> None:
    run = FakeRun()
    run.raises = subprocess.TimeoutExpired("ssh", 90)
    with pytest.raises(CertificateInstallError, match="timed out"):
        SshCertificateInstaller(run).run_script(target(), "x", "checking")
    run.raises = FileNotFoundError(2, "No such file")
    with pytest.raises(CertificateInstallError, match="could not run ssh"):
        SshCertificateInstaller(run).run_script(target(), "x", "checking")


def test_a_target_without_an_endpoint_is_refused() -> None:
    with pytest.raises(CertificateInstallError, match="no SSH endpoint"):
        SshCertificateInstaller(FakeRun()).run_script(target(endpoint=None), "x", "checking")
