"""Tests for ``aiqum-install-remote.sh`` (downloads are checked before use).

The script runs on the AIQUM VM. Here it runs with stand-in ``sudo``, ``yum``, ``systemctl``
and ``firewall-cmd`` commands in a scratch directory. ``curl`` is the real one talking to a
local HTTP server on the loopback address for the AIQUM files; a stand-in ``curl`` answers
the two https repository URLs. Nothing real is installed and nothing leaves the machine.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from functools import partial
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="runs a bash script with POSIX stand-in commands"
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "blueprints" / "aiqum" / "scripts" / "aiqum-install-remote.sh"
POST_SCRIPT = REPO_ROOT / "blueprints" / "aiqum" / "scripts" / "aiqum-post-terraform.sh"
RPM = "netapp-um-9.18-el9.x86_64.rpm"

SUDO_STUB = """#!/bin/bash
echo "sudo $*" >> "$STUB_LOG"
if [ "$1" = bash ]; then exec "$@"; fi
exit 0
"""
NOOP_STUB = """#!/bin/bash
echo "$(basename "$0") $*" >> "$STUB_LOG"
exit 0
"""
# Answers only the https repository URLs; anything else goes to the real curl.
CURL_STUB = """#!/bin/bash
echo "curl $*" >> "$STUB_LOG"
out=""
url=""
while [ $# -gt 0 ]; do
    case "$1" in
        -o) out="$2"; shift 2 ;;
        -*) shift ;;
        *) url="$1"; shift ;;
    esac
done
case "$url" in
    https://dl.fedoraproject.org/*|https://repo.mysql.com/*)
        if [ -n "${STUB_REPO_FAIL:-}" ]; then exit 22; fi
        echo "stand-in package" > "$out"
        exit 0
        ;;
    https://*) echo "unexpected https url $url" >&2; exit 99 ;;
esac
exec "$REAL_CURL" -4 -fsS -o "$out" "$url"
"""


class _Handler(BaseHTTPRequestHandler):
    """Serves files from ``directory`` and can cut a body short (``cut`` set on the server)."""

    def __init__(self, *args: object, directory: Path, **kwargs: object) -> None:
        self._dir = directory
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]

    def do_GET(self) -> None:
        name = self.path.lstrip("/")
        path = self._dir / name
        hits = self.server.hits  # type: ignore[attr-defined]
        hits.append(name)
        if not path.is_file():
            self.send_error(404)
            return
        data = path.read_bytes()
        queue: list[bytes] = self.server.first_bodies.get(name, [])  # type: ignore[attr-defined]
        if queue:
            data = queue.pop(0)
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:
        return


@dataclass
class Env:
    root: Path
    work: Path
    log: Path
    url: str
    server: HTTPServer
    files: dict[str, bytes]

    def sha(self, name: str) -> str:
        return hashlib.sha256(self.files[name]).hexdigest()

    def run(self, **overrides: str) -> subprocess.CompletedProcess[str]:
        bindir = self.root / "bin"
        env = {
            "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.root / "home"),
            "STUB_LOG": str(self.log),
            "REAL_CURL": str(shutil.which("curl")),
            "AIQUM_WORK_DIR": str(self.work),
            "AIQUM_URL_BASE": self.url,
            "AIQUM_RPM_SHA256": self.sha(RPM),
            "AIQUM_PRE_INSTALL_CHECK_SHA256": self.sha("pre_install_check.sh"),
            "AIQUM_INSTALL7ZIP_SHA256": self.sha("install7zip.sh"),
            **overrides,
        }
        return subprocess.run(
            ["bash", str(SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []


@pytest.fixture
def env(tmp_path: Path) -> Iterator[Env]:
    if shutil.which("curl") is None or shutil.which("sha256sum") is None:
        pytest.skip("curl and sha256sum are needed")
    served = tmp_path / "served"
    served.mkdir()
    files = {
        RPM: b"stand-in rpm payload\n" * 50,
        "pre_install_check.sh": b"#!/bin/bash\necho prerequisites ok\n",
        "install7zip.sh": b"#!/bin/bash\necho 7zip stand-in\n",
    }
    for name, data in files.items():
        (served / name).write_bytes(data)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (tmp_path / "home").mkdir()
    for name, body in {
        "sudo": SUDO_STUB,
        "yum": NOOP_STUB,
        "systemctl": NOOP_STUB,
        "firewall-cmd": NOOP_STUB,
        "curl": CURL_STUB,
    }.items():
        stub = bindir / name
        stub.write_text(body)
        stub.chmod(0o755)
    server = HTTPServer(("127.0.0.1", 0), partial(_Handler, directory=served))
    server.hits = []  # type: ignore[attr-defined]
    server.first_bodies = {}  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield Env(
            root=tmp_path,
            work=tmp_path / "work",
            log=tmp_path / "calls.log",
            url=f"http://127.0.0.1:{server.server_address[1]}",
            server=server,
            files=files,
        )
    finally:
        server.shutdown()
        server.server_close()


def test_matching_files_are_installed(env: Env) -> None:
    result = env.run()

    assert result.returncode == 0, result.stderr
    assert "AIQUM_INSTALL_COMPLETE" in result.stdout
    assert f"sudo yum install -y ./{RPM}" in env.calls()
    assert (env.work / RPM).read_bytes() == env.files[RPM]
    assert list(env.work.glob("*.part")) == []


def test_repository_packages_come_over_https(env: Env) -> None:
    env.run()

    words = [w for c in env.calls() if c.startswith("curl ") for w in c.split()]
    urls = [urlsplit(w) for w in words if "://" in w]
    remote = {(u.scheme, u.hostname) for u in urls if u.hostname != "127.0.0.1"}
    assert remote == {("https", "dl.fedoraproject.org"), ("https", "repo.mysql.com")}


def test_http_error_stops_before_install(env: Env) -> None:
    (env.work.parent / "served" / RPM).unlink()

    result = env.run()

    assert result.returncode == 1
    assert f"could not download {RPM}" in result.stderr
    assert not any(RPM in c and "yum" in c for c in env.calls())
    assert not (env.work / RPM).exists()
    assert list(env.work.glob("*.part")) == []


def test_mismatching_file_is_deleted_and_fetched_once_more(env: Env) -> None:
    env.server.first_bodies = {RPM: [b"wrong content"]}  # type: ignore[attr-defined]

    result = env.run()

    assert result.returncode == 0, result.stderr
    assert env.server.hits.count(RPM) == 2  # type: ignore[attr-defined]
    assert (env.work / RPM).read_bytes() == env.files[RPM]


def test_a_file_that_never_matches_fails_after_two_attempts(env: Env) -> None:
    result = env.run(AIQUM_RPM_SHA256="d" * 64)

    assert result.returncode == 1
    assert "SHA-256" in result.stderr
    assert env.server.hits.count(RPM) == 2  # type: ignore[attr-defined]
    assert not (env.work / RPM).exists()
    assert list(env.work.glob("*.part")) == []
    assert not any(RPM in c and "yum" in c for c in env.calls())


def test_a_partial_file_is_never_taken_as_complete(env: Env) -> None:
    env.server.first_bodies = {RPM: [env.files[RPM][:100]]}  # type: ignore[attr-defined]

    result = env.run()

    assert result.returncode == 0, result.stderr
    assert (env.work / RPM).read_bytes() == env.files[RPM]


def test_a_complete_rpm_from_an_earlier_run_is_used_again(env: Env) -> None:
    env.work.mkdir()
    (env.work / RPM).write_bytes(env.files[RPM])

    result = env.run()

    assert result.returncode == 0, result.stderr
    assert RPM not in env.server.hits  # type: ignore[attr-defined]
    assert "already downloaded and verified" in result.stdout


def test_a_stale_rpm_from_an_earlier_run_is_replaced(env: Env) -> None:
    env.work.mkdir()
    (env.work / RPM).write_bytes(b"cut off")

    result = env.run()

    assert result.returncode == 0, result.stderr
    assert (env.work / RPM).read_bytes() == env.files[RPM]


def test_a_mismatching_helper_script_is_never_run(env: Env) -> None:
    result = env.run(AIQUM_INSTALL7ZIP_SHA256="e" * 64)

    assert result.returncode == 1
    assert not any("bash install7zip.sh" in c for c in env.calls())
    assert "7zip stand-in" not in result.stdout
    assert not (env.work / "install7zip.sh").exists()


def test_a_repository_download_error_stops_the_install(env: Env) -> None:
    result = env.run(STUB_REPO_FAIL="1")

    assert result.returncode == 1
    assert "could not download https://dl.fedoraproject.org/" in result.stderr
    assert not any("epel-release" in c and "yum" in c for c in env.calls())


@pytest.mark.parametrize(
    "name",
    ["AIQUM_RPM_SHA256", "AIQUM_PRE_INSTALL_CHECK_SHA256", "AIQUM_INSTALL7ZIP_SHA256"],
)
@pytest.mark.parametrize("value", ["", "abc", "g" * 64, "a" * 63, "a" * 64 + "'; id #"])
def test_bad_checksum_variables_are_refused_before_anything_runs(
    env: Env, name: str, value: str
) -> None:
    result = env.run(**{name: value})

    assert result.returncode == 1
    assert env.calls() == []


def test_failed_pre_install_check_stops_by_default(env: Env) -> None:
    failing = b"#!/bin/bash\necho prerequisites missing\nexit 3\n"
    (env.work.parent / "served" / "pre_install_check.sh").write_bytes(failing)
    env.files["pre_install_check.sh"] = failing

    result = env.run()

    assert result.returncode == 1
    assert "aiqum_continue_on_pre_install_failure" in result.stderr
    assert not any(RPM in c and "yum" in c for c in env.calls())


def test_failed_pre_install_check_can_be_continued_on_purpose(env: Env) -> None:
    failing = b"#!/bin/bash\nexit 3\n"
    (env.work.parent / "served" / "pre_install_check.sh").write_bytes(failing)
    env.files["pre_install_check.sh"] = failing

    result = env.run(AIQUM_CONTINUE_ON_PRE_INSTALL_FAILURE="true")

    assert result.returncode == 0, result.stderr
    assert "WARNING: pre_install_check.sh failed" in result.stderr
    assert f"sudo yum install -y ./{RPM}" in env.calls()


def test_invalid_continue_value_is_refused(env: Env) -> None:
    result = env.run(AIQUM_CONTINUE_ON_PRE_INSTALL_FAILURE="maybe")

    assert result.returncode == 1
    assert env.calls() == []


def test_post_terraform_passes_the_new_values_to_the_remote_script() -> None:
    text = POST_SCRIPT.read_text()
    for token in (
        "AIQUM_RPM_SHA256='${aiqum_rpm_sha256}'",
        "AIQUM_PRE_INSTALL_CHECK_SHA256='${aiqum_pre_install_check_sha256}'",
        "AIQUM_INSTALL7ZIP_SHA256='${aiqum_install7zip_sha256}'",
        "AIQUM_CONTINUE_ON_PRE_INSTALL_FAILURE='${aiqum_continue_on_pre_install_failure:-false}'",
    ):
        assert token in text


def _post_env(**overrides: str) -> dict[str, str]:
    variables = {
        "vm_name": "vm-01",
        "ip_address": "192.0.2.10",
        "ssh_known_hosts": "vm-01,192.0.2.10 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExample0",
        "aiqum_url_base": "https://web.example.com/aiqum",
        "aiqum_rpm_sha256": "a" * 64,
        "aiqum_pre_install_check_sha256": "b" * 64,
        "aiqum_install7zip_sha256": "c" * 64,
        **overrides,
    }
    return {"INFRAFOUNDRY_PACKAGE_VARS": json.dumps(variables), "PATH": os.environ["PATH"]}


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"aiqum_rpm_sha256": "zz"}, "aiqum_rpm_sha256 must be a 64-character"),
        ({"aiqum_pre_install_check_sha256": ""}, "aiqum_pre_install_check_sha256 must be"),
        ({"aiqum_install7zip_sha256": "c" * 63}, "aiqum_install7zip_sha256 must be"),
        ({"aiqum_url_base": "https://x.example.com/a b"}, "aiqum_url_base must be"),
        ({"aiqum_url_base": "https://x.example.com/a'b"}, "aiqum_url_base must be"),
        ({"aiqum_continue_on_pre_install_failure": "x"}, "must be true or false"),
    ],
)
def test_post_terraform_validates_the_values_before_any_ssh(
    override: dict[str, str], message: str
) -> None:
    result = subprocess.run(
        ["bash", str(POST_SCRIPT)],
        env=_post_env(**override),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    assert result.returncode == 1
    assert message in result.stderr
