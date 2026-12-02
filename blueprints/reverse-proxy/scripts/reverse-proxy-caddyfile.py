#!/usr/bin/env python3
"""Render the reverse-proxy Caddyfile from the blueprint's routes.

Standard library only. Reads RP_ROUTES, RP_ALLOWED (both JSON), RP_DOMAIN and RP_CERT_DIR
from the environment and prints the Caddyfile on stdout. Every value that reaches the
Caddyfile is validated first; a bad one raises ValueError naming the route, and the
command exits non-zero with the message on stderr. Automatic HTTPS is off: the
certificate comes from the acme provider and is installed on the VM.

A route may carry ``trusted_ca`` (a PEM file kept with the package, relative to
INFRAFOUNDRY_PACKAGE_DIR) and ``tls_server_name``. ``--cas-dir DIR`` writes each route's
CA to ``DIR/<route-name>.pem`` for the handler to ship to the VM; nothing about the CAs is
printed.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$")
CERT_DIR_RE = re.compile(r"^/[A-Za-z0-9._/-]*$")
HOST_HEADER_RE = re.compile(r"^[A-Za-z0-9.:-]*$")
BACKEND_FORBIDDEN_RE = re.compile(r"[\s{}#\"'`\\$;|&<>]")
TRUSTED_CA_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
SERVER_NAME_RE = re.compile(r"^[A-Za-z0-9.:-]+$")
MAX_CA_BYTES = 64 * 1024
UPSTREAM = "upstream"


class Route:
    """One validated route."""

    def __init__(
        self,
        name: str,
        backend: str,
        insecure: bool,
        host_header: str,
        allow_from: list[str],
        *,
        trusted_ca_pem: str = "",
        tls_server_name: str = "",
    ) -> None:
        self.name = name
        self.backend = backend
        self.insecure = insecure
        self.host_header = host_header
        self.allow_from = allow_from
        self.trusted_ca_pem = trusted_ca_pem
        self.tls_server_name = tls_server_name


def _load_list(raw: str, what: str) -> list[Any]:
    try:
        value = json.loads(raw) if raw.strip() else []
    except ValueError as exc:
        raise ValueError(f"{what} is not valid JSON: {exc}") from exc
    if not isinstance(value, list):
        raise ValueError(f"{what} must be a list")
    return value


def _cidrs(raw: Any, where: str) -> list[str]:
    if not isinstance(raw, list):
        raise ValueError(f"{where} must be a list of CIDRs")
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise ValueError(f"{where} holds a non-string entry {item!r}")
        try:
            out.append(str(ipaddress.ip_network(item, strict=False)))
        except ValueError as exc:
            raise ValueError(f"{where} entry {item!r} is not a CIDR") from exc
    return out


def _check_backend(name: str, backend: Any) -> str:
    if not isinstance(backend, str) or not backend:
        raise ValueError(f"route '{name}': backend must be a non-empty string")
    if BACKEND_FORBIDDEN_RE.search(backend):
        raise ValueError(f"route '{name}': backend '{backend}' holds a forbidden character")
    parts = urlsplit(backend)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(f"route '{name}': backend must be http(s)://host[:port], got '{backend}'")
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ValueError(f"route '{name}': backend must not carry a path or query")
    return backend.rstrip("/")


def _check_trusted_ca(name: str, value: Any, backend: str, package_dir: Path | None) -> str:
    """Validate a trusted_ca path and return the PEM text."""
    if not isinstance(value, str) or not TRUSTED_CA_RE.match(value):
        raise ValueError(f"route '{name}': trusted_ca must be a path of [A-Za-z0-9._/-]")
    if value.startswith("/") or ".." in value.split("/"):
        raise ValueError(f"route '{name}': trusted_ca must be relative, without '..'")
    if not backend.startswith("https://"):
        raise ValueError(f"route '{name}': trusted_ca only applies to an https backend")
    if package_dir is None:
        raise ValueError(f"route '{name}': trusted_ca needs INFRAFOUNDRY_PACKAGE_DIR to be set")
    root = package_dir.resolve()
    path = (root / value).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"route '{name}': trusted_ca '{value}' resolves outside the package")
    if not path.is_file():
        raise ValueError(f"route '{name}': trusted_ca '{value}' is not a file in the package")
    if path.stat().st_size > MAX_CA_BYTES:
        raise ValueError(f"route '{name}': trusted_ca '{value}' is larger than 64 KiB")
    try:
        pem = path.read_bytes().decode("ascii")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"route '{name}': trusted_ca '{value}' is not readable ASCII") from exc
    if "PRIVATE KEY" in pem:
        raise ValueError(f"route '{name}': trusted_ca '{value}' holds a private key")
    if "-----BEGIN CERTIFICATE-----" not in pem or "-----END CERTIFICATE-----" not in pem:
        raise ValueError(f"route '{name}': trusted_ca '{value}' is not a PEM certificate")
    return pem


def parse_routes(raw_json: str, allowed_json: str, package_dir: Path | None = None) -> list[Route]:
    """Validate the routes and apply the allowed_networks fallback.

    Args:
        raw_json: JSON list of route mappings.
        allowed_json: JSON list of CIDRs used by routes without their own allow_from.
        package_dir: Directory a route's trusted_ca path is relative to.

    Returns:
        The routes sorted by name.

    Raises:
        ValueError: A value is invalid; the message names the route.
    """
    allowed = _cidrs(_load_list(allowed_json, "allowed_networks"), "allowed_networks")
    routes: list[Route] = []
    seen: set[str] = set()
    for index, entry in enumerate(_load_list(raw_json, "routes")):
        if not isinstance(entry, dict):
            raise ValueError(f"routes[{index}] must be a mapping")
        name = entry.get("name")
        if not isinstance(name, str) or not LABEL_RE.match(name):
            raise ValueError(f"routes[{index}]: name {name!r} is not a DNS label")
        if name in seen:
            raise ValueError(f"route '{name}': name is not unique")
        seen.add(name)
        backend = _check_backend(name, entry.get("backend"))
        insecure = entry.get("insecure", False)
        if not isinstance(insecure, bool):
            raise ValueError(f"route '{name}': insecure must be true or false")
        if insecure and not backend.startswith("https://"):
            raise ValueError(f"route '{name}': insecure only applies to an https backend")
        trusted_ca_pem = ""
        if entry.get("trusted_ca") not in (None, ""):
            if insecure:
                raise ValueError(f"route '{name}': insecure and trusted_ca are mutually exclusive")
            trusted_ca_pem = _check_trusted_ca(name, entry["trusted_ca"], backend, package_dir)
        server_name = entry.get("tls_server_name", "")
        if server_name != "":
            if (
                not isinstance(server_name, str)
                or len(server_name) > 253
                or not SERVER_NAME_RE.match(server_name)
            ):
                raise ValueError(f"route '{name}': tls_server_name {server_name!r} is not valid")
            if not backend.startswith("https://"):
                raise ValueError(
                    f"route '{name}': tls_server_name only applies to an https backend"
                )
        host_header = entry.get("host_header", "")
        if not isinstance(host_header, str) or not HOST_HEADER_RE.match(host_header):
            raise ValueError(f"route '{name}': host_header '{host_header}' is not valid")
        own = _cidrs(entry.get("allow_from", []), f"route '{name}': allow_from")
        routes.append(
            Route(
                name,
                backend,
                insecure,
                host_header,
                own or allowed,
                trusted_ca_pem=trusted_ca_pem,
                tls_server_name=server_name,
            )
        )
    return sorted(routes, key=lambda r: r.name)


def render_caddyfile(routes: list[Route], domain: str, cert_dir: str) -> str:
    """Render the Caddyfile for the routes.

    Args:
        routes: Validated routes from :func:`parse_routes`.
        domain: The domain the routes are served under.
        cert_dir: Absolute directory holding proxy.fullchain.pem and proxy.key.

    Returns:
        The Caddyfile text, deterministic for a given set of routes.

    Raises:
        ValueError: domain or cert_dir is invalid.
    """
    if not DOMAIN_RE.match(domain):
        raise ValueError(f"domain '{domain}' is not valid")
    if not CERT_DIR_RE.match(cert_dir) or ".." in cert_dir.split("/"):
        raise ValueError(f"cert_dir '{cert_dir}' must be an absolute path of [A-Za-z0-9._/-]")
    cert_dir = cert_dir.rstrip("/")
    lines = [
        "# Managed by InfraFoundry (reverse-proxy blueprint). Do not edit.",
        "{",
        "\tauto_https off",
        "}",
    ]
    for route in routes:
        lines += ["", f"https://{route.name}.{domain} {{"]
        lines.append(f"\ttls {cert_dir}/proxy.fullchain.pem {cert_dir}/proxy.key")
        if route.allow_from:
            lines.append(f"\t@blocked not remote_ip {' '.join(route.allow_from)}")
            lines.append("\tabort @blocked")
        lines.append(f"\treverse_proxy {route.backend} {{")
        transport: list[str] = []
        if route.insecure:
            transport.append("\t\t\ttls_insecure_skip_verify")
        elif route.trusted_ca_pem:
            transport.append(f"\t\t\ttls_trusted_ca_certs {cert_dir}/backend-ca-{route.name}.pem")
        if route.tls_server_name:
            transport.append(f"\t\t\ttls_server_name {route.tls_server_name}")
        if transport:
            lines += ["\t\ttransport http {", *transport, "\t\t}"]
        if route.host_header == UPSTREAM:
            lines.append("\t\theader_up Host {upstream_hostport}")
        elif route.host_header:
            lines.append(f"\t\theader_up Host {route.host_header}")
        lines += ["\t}", "}"]
    return "\n".join(lines) + "\n"


def write_cas(routes: list[Route], directory: Path) -> None:
    """Write each route's trusted CA to ``<directory>/<route-name>.pem`` (mode 0644).

    Args:
        routes: Validated routes from :func:`parse_routes`.
        directory: An existing directory.

    Raises:
        ValueError: If ``directory`` is not an existing directory.
    """
    if not directory.is_dir():
        raise ValueError(f"--cas-dir {directory} is not an existing directory")
    for route in routes:
        if not route.trusted_ca_pem:
            continue
        target = directory / f"{route.name}.pem"
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
        with os.fdopen(fd, "w", encoding="ascii") as handle:
            handle.write(route.trusted_ca_pem)
        target.chmod(0o644)


def main(argv: list[str] | None = None) -> int:
    """Print the Caddyfile (or, with ``--cas-dir``, write the CA files); return the exit code."""
    args = sys.argv[1:] if argv is None else argv
    package_dir = os.environ.get("INFRAFOUNDRY_PACKAGE_DIR", "")
    try:
        routes = parse_routes(
            os.environ.get("RP_ROUTES", "[]"),
            os.environ.get("RP_ALLOWED", "[]"),
            Path(package_dir) if package_dir else None,
        )
        if "--cas-dir" in args:
            index = args.index("--cas-dir")
            if index + 1 >= len(args):
                raise ValueError("--cas-dir needs a directory")
            write_cas(routes, Path(args[index + 1]))
            return 0
        text = render_caddyfile(
            routes,
            os.environ.get("RP_DOMAIN", ""),
            os.environ.get("RP_CERT_DIR", "/etc/ssl/infrafoundry"),
        )
    except (ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
