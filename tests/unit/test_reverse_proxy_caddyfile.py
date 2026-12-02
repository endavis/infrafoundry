"""Tests for blueprints/reverse-proxy/scripts/reverse-proxy-caddyfile.py (#1689)."""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "blueprints" / "reverse-proxy" / "scripts" / "reverse-proxy-caddyfile.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("reverse_proxy_caddyfile", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["reverse_proxy_caddyfile"] = mod
    spec.loader.exec_module(mod)
    return mod


rp: Any = _load()

CERT_DIR = "/etc/ssl/infrafoundry"


def _render(routes: list[dict[str, Any]], allowed: list[str] | None = None) -> str:
    parsed = rp.parse_routes(json.dumps(routes), json.dumps(allowed or []))
    return str(rp.render_caddyfile(parsed, "example.com", CERT_DIR))


def test_global_block_turns_automatic_https_off() -> None:
    text = _render([{"name": "nas", "backend": "https://192.0.2.20"}])

    assert text.startswith("# Managed by InfraFoundry")
    assert "{\n\tauto_https off\n}" in text


def test_site_block_uses_the_installed_certificate() -> None:
    text = _render([{"name": "nas", "backend": "http://192.0.2.20:8080"}])

    assert "https://nas.example.com {" in text
    assert f"tls {CERT_DIR}/proxy.fullchain.pem {CERT_DIR}/proxy.key" in text
    assert "reverse_proxy http://192.0.2.20:8080 {" in text


def test_insecure_only_on_insecure_routes() -> None:
    text = _render(
        [
            {"name": "a", "backend": "https://192.0.2.20", "insecure": True},
            {"name": "b", "backend": "https://192.0.2.21"},
        ]
    )

    assert text.count("tls_insecure_skip_verify") == 1
    assert text.index("tls_insecure_skip_verify") < text.index("https://b.example.com")


def test_host_header_upstream_and_literal() -> None:
    text = _render(
        [
            {"name": "a", "backend": "https://192.0.2.20", "host_header": "upstream"},
            {"name": "b", "backend": "https://192.0.2.21", "host_header": "ui.example.net"},
            {"name": "c", "backend": "https://192.0.2.22"},
        ]
    )

    assert "header_up Host {upstream_hostport}" in text
    assert "header_up Host ui.example.net" in text
    assert text.count("header_up") == 2


def test_allow_from_and_the_allowed_networks_fallback() -> None:
    text = _render(
        [
            {"name": "a", "backend": "https://192.0.2.20", "allow_from": ["198.51.100.0/24"]},
            {"name": "b", "backend": "https://192.0.2.21"},
        ],
        allowed=["192.0.2.0/24"],
    )

    assert "@blocked not remote_ip 198.51.100.0/24" in text
    assert "@blocked not remote_ip 192.0.2.0/24" in text
    assert text.count("abort @blocked") == 2


def test_no_restriction_when_both_lists_are_empty() -> None:
    text = _render([{"name": "a", "backend": "https://192.0.2.20"}])

    assert "remote_ip" not in text
    assert "abort" not in text


def test_output_is_deterministic_regardless_of_order() -> None:
    a = {"name": "a", "backend": "https://192.0.2.20"}
    b = {"name": "b", "backend": "https://192.0.2.21"}

    assert _render([a, b]) == _render([b, a])


def test_no_routes_render_only_the_global_block() -> None:
    assert "https://" not in _render([])


@pytest.mark.parametrize(
    ("route", "message"),
    [
        ({"name": "Bad_Name", "backend": "https://192.0.2.20"}, "DNS label"),
        ({"name": "-a", "backend": "https://192.0.2.20"}, "DNS label"),
        ({"name": "a", "backend": "ftp://192.0.2.20"}, "http"),
        ({"name": "a", "backend": "https://192.0.2.20 {"}, "forbidden"),
        ({"name": "a", "backend": "https://192.0.2.20}"}, "forbidden"),
        ({"name": "a", "backend": "https://192.0.2.20\nrespond"}, "forbidden"),
        ({"name": "a", "backend": "https://192.0.2.20/path"}, "path"),
        ({"name": "a", "backend": "http://192.0.2.20", "insecure": True}, "https backend"),
        ({"name": "a", "backend": "https://192.0.2.20", "insecure": "yes"}, "true or false"),
        ({"name": "a", "backend": "https://192.0.2.20", "allow_from": ["nope"]}, "not a CIDR"),
        ({"name": "a", "backend": "https://192.0.2.20", "host_header": "a b"}, "host_header"),
        ({"name": "a", "backend": "https://192.0.2.20", "host_header": "x{y}"}, "host_header"),
    ],
)
def test_bad_routes_are_rejected_with_the_route_named(route: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message) as err:
        _render([route])

    assert str(route["name"]) in str(err.value)


def test_duplicate_names_are_rejected() -> None:
    route = {"name": "a", "backend": "https://192.0.2.20"}

    with pytest.raises(ValueError, match="not unique"):
        _render([route, route])


@pytest.mark.parametrize("cert_dir", ["relative/dir", "/etc/ssl/a b", "/etc/../x", "/x;id"])
def test_bad_cert_dir_is_rejected(cert_dir: str) -> None:
    with pytest.raises(ValueError, match="cert_dir"):
        rp.render_caddyfile([], "example.com", cert_dir)


def test_bad_domain_is_rejected() -> None:
    with pytest.raises(ValueError, match="domain"):
        rp.render_caddyfile([], "example.com\nrespond", CERT_DIR)


def test_main_exits_non_zero_with_the_message_on_stderr() -> None:
    env = {
        **os.environ,
        "RP_ROUTES": json.dumps([{"name": "a", "backend": "ftp://x"}]),
        "RP_DOMAIN": "example.com",
    }
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT)], env=env, capture_output=True, text=True, check=False
    )

    assert result.returncode == 1
    assert "route 'a'" in result.stderr
    assert result.stdout == ""


@pytest.mark.skipif(shutil.which("caddy") is None, reason="caddy is not installed")
def test_caddy_validates_the_rendered_output(tmp_path: Path) -> None:
    cert = tmp_path / "proxy.fullchain.pem"
    key = tmp_path / "proxy.key"
    subprocess.run(
        [
            *("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes"),
            *("-subj", "/CN=nas.example.com"),
            *("-keyout", str(key), "-out", str(cert), "-days", "1"),
        ],
        check=True,
        capture_output=True,
    )
    parsed = rp.parse_routes(
        json.dumps(
            [
                {
                    "name": "nas",
                    "backend": "https://192.0.2.20",
                    "insecure": True,
                    "host_header": "upstream",
                    "allow_from": ["192.0.2.0/24"],
                }
            ]
        ),
        "[]",
    )
    caddyfile = tmp_path / "Caddyfile"
    caddyfile.write_text(rp.render_caddyfile(parsed, "example.com", str(tmp_path)))

    result = subprocess.run(
        ["caddy", "validate", "--adapter", "caddyfile", "--config", str(caddyfile)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


# --- trusted_ca and tls_server_name (#1698) -------------------------------------------

_PEM = "-----BEGIN CERTIFICATE-----\nMIIBexample\n-----END CERTIFICATE-----\n"


def _pkg(tmp_path: Path, name: str = "pve-root-ca.pem", content: str = _PEM) -> Path:
    package = tmp_path / "pkg"
    package.mkdir(exist_ok=True)
    (package / name).write_text(content)
    return package


def _parse(routes: list[dict[str, Any]], package: Path | None) -> Any:
    return rp.parse_routes(json.dumps(routes), "[]", package)


def _ca_route(**extra: Any) -> dict[str, Any]:
    route: dict[str, Any] = {
        "name": "pve",
        "backend": "https://192.0.2.20:8006",
        "trusted_ca": "pve-root-ca.pem",
    }
    route.update(extra)
    return route


def test_trusted_ca_renders_the_ca_file_and_no_skip_verify(tmp_path: Path) -> None:
    routes = _parse([_ca_route()], _pkg(tmp_path))
    text = rp.render_caddyfile(routes, "example.com", CERT_DIR)

    assert f"tls_trusted_ca_certs {CERT_DIR}/backend-ca-pve.pem" in text
    assert "tls_insecure_skip_verify" not in text
    assert text.count("transport http {") == 1


def test_tls_server_name_renders_with_or_without_the_ca(tmp_path: Path) -> None:
    ins = {
        "name": "ins",
        "backend": "https://192.0.2.21",
        "insecure": True,
        "tls_server_name": "ins.example.com",
    }
    routes = _parse([_ca_route(tls_server_name="pve.example.com"), ins], _pkg(tmp_path))
    text = rp.render_caddyfile(routes, "example.com", CERT_DIR)

    assert "tls_server_name pve.example.com" in text
    block = text[text.index("https://ins.example.com") :]
    assert block.index("tls_insecure_skip_verify") < block.index("tls_server_name ins.example.com")
    assert text.count("transport http {") == 2


def test_insecure_only_output_is_unchanged() -> None:
    text = _render([{"name": "nas", "backend": "https://192.0.2.20", "insecure": True}])

    assert "\t\ttransport http {\n\t\t\ttls_insecure_skip_verify\n\t\t}\n" in text
    assert "tls_trusted_ca_certs" not in text
    assert "tls_server_name" not in text


def test_insecure_and_trusted_ca_are_exclusive(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="mutually exclusive"):
        _parse([_ca_route(insecure=True)], _pkg(tmp_path))


def test_trusted_ca_and_server_name_need_an_https_backend(tmp_path: Path) -> None:
    package = _pkg(tmp_path)
    with pytest.raises(ValueError, match="https"):
        _parse([_ca_route(backend="http://192.0.2.20")], package)
    with pytest.raises(ValueError, match="tls_server_name"):
        _parse([{"name": "a", "backend": "http://x", "tls_server_name": "x.example.com"}], package)


@pytest.mark.parametrize("name", ["bad name", "x;y", "a" * 254, 5])
def test_bad_tls_server_names_are_rejected(name: Any) -> None:
    routes = [{"name": "a", "backend": "https://x", "tls_server_name": name}]
    with pytest.raises(ValueError, match="tls_server_name"):
        _parse(routes, None)


@pytest.mark.parametrize(
    ("value", "content", "message"),
    [
        ("missing.pem", None, "not a file"),
        ("sub", "dir", "not a file"),
        ("/etc/ca.pem", None, "relative"),
        ("../ca.pem", None, "relative"),
        ("a b.pem", None, "trusted_ca"),
        ("ca;x.pem", None, "trusted_ca"),
        (5, None, "trusted_ca"),
        ("ca.pem", "not a pem", "not a PEM"),
        ("ca.pem", _PEM + "-----BEGIN PRIVATE " + "KEY-----\nx\n", "private key"),
        ("ca.pem", _PEM + "#" * (64 * 1024), "64 KiB"),
        ("ca.pem", _PEM + "é", "ASCII"),
    ],
)
def test_bad_trusted_ca_files_are_rejected(
    value: Any, content: str | None, message: str, tmp_path: Path
) -> None:
    package = tmp_path / "pkg"
    package.mkdir()
    if content == "dir":
        (package / value).mkdir()
    elif content is not None:
        (package / "ca.pem").write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        _parse([_ca_route(trusted_ca=value)], package)


def test_trusted_ca_symlink_out_of_the_package_is_rejected(tmp_path: Path) -> None:
    outside = tmp_path / "outside.pem"
    outside.write_text(_PEM)
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "ca.pem").symlink_to(outside)

    with pytest.raises(ValueError, match="outside the package"):
        _parse([_ca_route(trusted_ca="ca.pem")], package)


def test_trusted_ca_without_a_package_dir_is_rejected() -> None:
    with pytest.raises(ValueError, match="INFRAFOUNDRY_PACKAGE_DIR"):
        _parse([_ca_route()], None)


def _run_main(env_extra: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "RP_DOMAIN": "example.com", **env_extra}
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _run_cas_dir(
    tmp_path: Path, routes: list[dict[str, Any]], out: Path | None = None
) -> tuple[subprocess.CompletedProcess[str], Path]:
    target = out if out is not None else tmp_path / "cas"
    if out is None:
        target.mkdir()
    result = _run_main(
        {"RP_ROUTES": json.dumps(routes), "INFRAFOUNDRY_PACKAGE_DIR": str(_pkg(tmp_path))},
        "--cas-dir",
        str(target),
    )
    return result, target


def test_main_cas_dir_writes_one_file_per_ca_route(tmp_path: Path) -> None:
    routes = [_ca_route(name="zz"), _ca_route(name="aa"), {"name": "mm", "backend": "http://x"}]
    result, out = _run_cas_dir(tmp_path, routes)

    assert result.returncode == 0, result.stderr
    assert sorted(p.name for p in out.iterdir()) == ["aa.pem", "zz.pem"]
    assert (out / "aa.pem").read_text() == _PEM
    assert (out / "zz.pem").read_text() == _PEM


@pytest.mark.skipif(sys.platform == "win32", reason="file mode bits are POSIX-only")
def test_main_cas_dir_files_are_mode_0644(tmp_path: Path) -> None:
    result, out = _run_cas_dir(tmp_path, [_ca_route()])

    assert result.returncode == 0, result.stderr
    assert (out / "pve.pem").stat().st_mode & 0o777 == 0o644


def test_main_cas_dir_prints_no_ca_content(tmp_path: Path) -> None:
    result, _out = _run_cas_dir(tmp_path, [_ca_route()])
    output = result.stdout + result.stderr

    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert "BEGIN" not in output
    assert base64.b64encode(_PEM.encode()).decode() not in output


def test_main_cas_dir_writes_nothing_without_trusted_ca(tmp_path: Path) -> None:
    result, out = _run_cas_dir(tmp_path, [{"name": "a", "backend": "http://x"}])

    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert list(out.iterdir()) == []


def test_main_cas_dir_rejects_a_missing_directory(tmp_path: Path) -> None:
    result, _out = _run_cas_dir(tmp_path, [_ca_route()], out=tmp_path / "missing")

    assert result.returncode == 1
    assert "not an existing directory" in result.stderr
    assert result.stdout == ""


def test_main_cas_dir_fails_on_a_bad_ca(tmp_path: Path) -> None:
    result, out = _run_cas_dir(tmp_path, [_ca_route(trusted_ca="nope.pem")])

    assert result.returncode == 1
    assert "route 'pve'" in result.stderr
    assert result.stdout == ""
    assert list(out.iterdir()) == []


@pytest.mark.skipif(shutil.which("caddy") is None, reason="caddy is not installed")
def test_caddy_validates_a_trusted_ca_route(tmp_path: Path) -> None:
    key = tmp_path / "proxy.key"
    cert = tmp_path / "proxy.fullchain.pem"
    subprocess.run(
        [
            *("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes"),
            *("-subj", "/CN=pve.example.com"),
            *("-keyout", str(key), "-out", str(cert), "-days", "1"),
        ],
        check=True,
        capture_output=True,
    )
    (tmp_path / "backend-ca-pve.pem").write_text(cert.read_text())
    routes = _parse([_ca_route(tls_server_name="pve.example.com")], _pkg(tmp_path))
    caddyfile = tmp_path / "Caddyfile"
    caddyfile.write_text(rp.render_caddyfile(routes, "example.com", str(tmp_path)))

    result = subprocess.run(
        ["caddy", "validate", "--adapter", "caddyfile", "--config", str(caddyfile)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
