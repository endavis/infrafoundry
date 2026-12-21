#!/usr/bin/env python3
"""AIQUM First Experience Wizard (FEW) automation.

Automates the initial setup wizard that runs on first login to AIQUM.
Uses Basic auth and the management-server REST API.

This script is stdlib-only (no `requests`, no `PyYAML`) so it can run on
minimal jumphosts where only `python3` and the portable baseline are
guaranteed available. See docs/development/blueprint-script-portability.md.

Steps:
  1. Configure email/SMTP notification
  2. Accept AutoSupport
  3. Change admin password
  4. Enable API Gateway
  5. Add ONTAP cluster (after a pre-check that ONTAP's DNS resolves the AIQUM
     hostname; see #1168. The pre-check reads ONTAP only when its certificate
     matches the pinned ``ontap_cert_fingerprint``)
  6. Mark setup complete
  7. Create default alert policy (if aiqum_alert_email set)
  8. Send test alert email (if alert created)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import os
import random
import smtplib
import socket
import ssl
import struct
import sys
import urllib.parse
from email.mime.text import MIMEText
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HAL_JSON = "application/vnd.netapp.v1.hal+json"
DEFAULT_PASSWORD = "admin"  # nosec B105  # vendor's documented factory default, changed during setup
# Adding a cluster returns only after AIQUM has set up its agent link to the
# cluster: 12 s when it works, 86 s when the cluster cannot reach AIQUM (#1167).
CLUSTER_ADD_TIMEOUT = 180
# Timeouts for the ONTAP DNS pre-check (#1168), in seconds.
ONTAP_REST_TIMEOUT = 10
DNS_QUERY_TIMEOUT = 3

DEFAULT_ALERT_SEVERITIES = ["critical", "error", "warning"]

DEFAULT_ALERT_EVENT_TYPES = [
    "Cluster Monitoring Failed",
    "Some Unassigned Disks",
    "Cluster Lacks Spare Disks",
    "Some Failed Disks",
    "Cluster Not Reachable",
    "Protection Job Failed",
    "Space In Audit Volume Almost Full",
    "MetroCluster Spare Disks Left Behind",
    "Flash Disks - Spare Blocks Almost Consumed",
    "Flash Disks - No Spare Blocks",
    "Some Unsupported Disks",
    "MetroCluster Automatic Unplanned Switchover Disabled",
    "Critical EMS received",
    "Warning EMS received",
    "Error EMS received",
    "Informational EMS received",
    "Notice EMS received",
    "Debug EMS received",
    "Emergency EMS received",
    "Alert EMS received",
    "Cluster IOPS Critical Threshold Breached",
    "Cluster IOPS Warning Threshold Breached",
    "Cluster MB/s Critical Threshold Breached",
    "Cluster MB/s Warning Threshold Breached",
    "Cluster FabricPool License Capacity Limits Exceeded",
    "Object Maintenance Window Started",
    "Cluster Cloud Tier Planning",
    "FabricPool Space Nearly Full",
    "NVMe-oF Grace Period Started",
    "NVMe-oF Grace Period Active",
    "NVMe-oF Grace Period Expired",
    "Cluster Load Imbalance Threshold Breached",
    "NTP server count is low",
    "FIPS Mode Disabled",
    "Telnet Protocol Enabled",
    "Default local admin user enabled",
    "Log Forwarding Not Encrypted",
    "Login Banner Disabled",
    "SSH is using insecure ciphers",
    "Cluster Peer Communication Not Encrypted",
    "AutoSupport HTTPS transport disabled",
    "Cluster Capacity Imbalance Threshold Breached",
    "Cluster Login Banner Changed",
    "Cluster Log Forwarding Destinations Changed",
    "Cluster NTP Server Names Changed",
    "Remote Shell is Enabled on the cluster",
    "Cluster uses a self-signed certificate",
    "Passwords of some ONTAP user accounts use the less secure MD5 hash function",
    "Cluster Certificate Expired",
    "Cluster Certificate About to Expire",
    "Mutual TLS Certificate Expired",
    "Mutual TLS Certificate About to Expire",
    "Controller Susceptible To Bug 509721",
    "Controller Susceptible To Bug 677849",
    "Cluster HA Configuration Is Not Set",
    "ONTAP Version Mismatch",
    "Controller Has Only One Cluster LIF",
    "Unsupported HA Interconnect Cables",
    "Cluster Health Is Intact",
    "Advisory ID: NTAP-20170331-0002",
    "Advisory ID: NTAP-20160722-0001",
    "CN1610 FastPath OS Is In Limited Support",
]


def make_ssl_context() -> ssl.SSLContext:
    """Build a context that does not validate the peer certificate.

    Used only where the caller pins the certificate itself afterwards (the ONTAP DNS
    pre-check compares the presented certificate with ``ontap_cert_fingerprint`` before it
    sends anything). The AIQUM connection uses :func:`make_pinned_context` instead.

    Returns:
        An ``ssl.SSLContext`` that does not validate the peer certificate.
    """
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def make_pinned_context(pem_file: str) -> ssl.SSLContext:
    """Build a context that trusts exactly the certificate in ``pem_file``.

    The PEM is the certificate the AIQUM VM serves, read over the pinned SSH channel. The
    certificate is self-signed and carries the short host name while the script may connect
    by address, so the host name is not compared; the chain check against that single
    certificate stays on, so any other certificate fails the handshake.

    Args:
        pem_file: Path to a PEM file holding exactly one certificate.

    Returns:
        A verifying ``ssl.SSLContext`` (TLS 1.2 or newer) with that certificate as its only
        trust anchor.

    Raises:
        ValueError: If the file does not hold exactly one certificate.
        OSError: If the file cannot be read.
    """
    with open(pem_file, encoding="ascii") as fh:
        pem = fh.read()
    count = pem.count("-----BEGIN CERTIFICATE-----")
    if count != 1:
        raise ValueError(f"{pem_file} holds {count} certificates, expected exactly one")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_REQUIRED
    # Trust the certificate itself, also when it is not self-signed.
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    ctx.load_verify_locations(cadata=pem)
    return ctx


class AIQUMClient:
    """Minimal Basic-auth JSON client for the AIQUM management-server REST API.

    Wraps ``urllib.request`` to provide the subset of HTTP verbs needed by the
    FEW automation (GET/POST/PUT). Uses stdlib only so it runs on minimal
    jumphosts where ``requests`` is not installed.

    Attributes:
        base_url: AIQUM base URL (e.g. ``https://192.0.2.50``).
    """

    def __init__(
        self,
        base_url: str,
        user: str,
        password: str,
        ssl_context: ssl.SSLContext,
        timeout: int = 30,
    ) -> None:
        """Initialize the client.

        Args:
            base_url: AIQUM base URL, no trailing slash.
            user: Basic auth username.
            password: Basic auth password.
            ssl_context: SSL context (from :func:`make_pinned_context`).
            timeout: Per-request timeout in seconds.
        """
        self.base_url = base_url.rstrip("/")
        self._ssl_ctx = ssl_context
        self._timeout = timeout
        self._auth_header = self._encode_basic_auth(user, password)

    @staticmethod
    def _encode_basic_auth(user: str, password: str) -> str:
        """Build a ``Basic <b64>`` Authorization header value."""
        token = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
        return f"Basic {token}"

    def set_auth(self, user: str, password: str) -> None:
        """Replace the Basic auth credentials on an existing client.

        Used after Step 3 (password change) so subsequent requests use the
        new password without rebuilding the client.

        Args:
            user: New Basic auth username.
            password: New Basic auth password.
        """
        self._auth_header = self._encode_basic_auth(user, password)

    def _request(
        self,
        method: str,
        path: str,
        body: Any = None,
        params: dict[str, Any] | None = None,
        content_type: str = "application/json",
        timeout: int | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Dispatch a single HTTP request and parse the response.

        Args:
            method: HTTP verb (``GET``, ``POST``, ``PUT``).
            path: Path portion of the URL, starting with ``/``.
            body: Optional body object, serialized to JSON.
            params: Optional query-string parameters.
            content_type: ``Content-Type`` header for the request body.
            timeout: Timeout in seconds for this request; defaults to the
                client's per-request timeout.

        Returns:
            A tuple ``(status_code, parsed_body)``. ``parsed_body`` is a dict
            parsed from the JSON response, or ``{}`` if the response had no
            body, or ``{"_raw": "<text>"}`` if the body was not valid JSON.
            HTTPError responses are *not* re-raised — their status and body
            are returned so callers can branch on status.
        """
        url = f"{self.base_url}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"

        data: bytes | None = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")

        req = Request(url, data=data, method=method)
        req.add_header("Authorization", self._auth_header)
        if data is not None:
            req.add_header("Content-Type", content_type)

        try:
            with urlopen(  # nosec B310  # URL built from package variables
                req, context=self._ssl_ctx, timeout=timeout or self._timeout
            ) as resp:
                raw = resp.read()
                return resp.status, self._parse_body(raw)
        except HTTPError as exc:
            raw = exc.read() if exc.fp else b""
            return exc.code, self._parse_body(raw)

    @staticmethod
    def _parse_body(raw: bytes) -> dict[str, Any]:
        """Parse a response body as JSON, falling back to raw text."""
        if not raw:
            return {}
        try:
            decoded = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {"_raw": raw.decode("utf-8", errors="replace")}
        if isinstance(decoded, dict):
            return decoded
        return {"_raw": decoded}

    def get(self, path: str, params: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        """Issue a GET request."""
        return self._request("GET", path, params=params)

    def post(
        self,
        path: str,
        body: Any,
        content_type: str = "application/json",
        timeout: int | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Issue a POST request with a JSON body."""
        return self._request("POST", path, body=body, content_type=content_type, timeout=timeout)

    def put(
        self,
        path: str,
        body: Any,
        content_type: str = "application/json",
    ) -> tuple[int, dict[str, Any]]:
        """Issue a PUT request with a JSON body."""
        return self._request("PUT", path, body=body, content_type=content_type)


def load_config() -> dict[str, Any]:
    """Load package variables from the ``INFRAFOUNDRY_PACKAGE_VARS`` env var.

    The ScriptHandler sets this variable to the JSON-encoded package
    variables before invoking blueprint scripts. Direct invocation (not via
    ``foundry infra apply``) is no longer supported — the yaml-based
    fallback was removed in #644 as part of the stdlib-only rewrite.

    Returns:
        Parsed package variables dict.

    Raises:
        RuntimeError: If ``INFRAFOUNDRY_PACKAGE_VARS`` is unset or empty.
    """
    env_vars = os.environ.get("INFRAFOUNDRY_PACKAGE_VARS")
    if not env_vars:
        raise RuntimeError(
            "INFRAFOUNDRY_PACKAGE_VARS is not set -- run via 'foundry infra apply', "
            "not directly. The yaml-based fallback was removed in #644."
        )
    return json.loads(env_vars)


def save_option(client: AIQUMClient, name: str, value: str | int | bool) -> bool:
    """Save a single option via the management-server admin API.

    Args:
        client: Authenticated AIQUM client.
        name: Option name (e.g. ``autosupport.enabled``).
        value: Option value.

    Returns:
        True if AIQUM accepted the option (2xx status), False otherwise.
    """
    code, _ = client.post(
        "/api/management-server/admin/options",
        body={"options": [{"name": name, "value": value}]},
        content_type=HAL_JSON,
    )
    if code in (200, 201, 204):
        return True
    # Log only the HTTP status, not the option name. Names like
    # "mail.smtp.password" trip CodeQL's py/clear-text-logging-sensitive-data
    # because `name` flows from a dict whose values include credentials. The
    # option VALUE is never logged. The wizard's Step-N progress messages
    # tell the operator which step failed.
    print(f"    Failed to save option (HTTP {code})")
    return False


def create_alert(client: AIQUMClient, name: str, email: str) -> bool:
    """Create a default alert policy via the management-server API.

    Args:
        client: Authenticated AIQUM client.
        name: Display name for the alert policy.
        email: Recipient email address for notifications.

    Returns:
        True on success or if the alert already exists (409), False otherwise.
    """
    payload = {
        "name": name,
        "enabled": True,
        "action": {
            "notification": {
                "emails": [email],
                "send_snmp_trap": False,
            }
        },
        "resource": [{"type": "cluster", "include_all": True}],
        "event": {
            "severities": DEFAULT_ALERT_SEVERITIES,
            "types": DEFAULT_ALERT_EVENT_TYPES,
        },
    }
    code, _ = client.post("/api/management-server/alerts", body=payload)
    if code in (200, 201):
        return True
    if code == 409:
        print("    Alert already exists (OK)")
        return True
    print(f"    Failed to create alert: {code}")
    return False


def send_test_email(config: dict[str, Any], recipient: str) -> bool:
    """Send a test email via SMTP to verify the alert delivery path.

    Uses the same SMTP settings configured in Step 1 to send a short
    verification message to the alert recipient.

    Args:
        config: Package variables dict with smtp_server, smtp_port,
            smtp_user, smtp_password, and aiqum_admin_email.
        recipient: Email address to send the test to.

    Returns:
        True if the email was sent successfully, False otherwise.
    """
    msg = MIMEText(
        "This is a test email from the AIQUM initial setup wizard.\n\n"
        "If you received this message, alert email delivery is working.\n"
    )
    msg["Subject"] = f"[AIQUM] Test alert email from {config.get('ip_address', 'unknown')}"
    msg["From"] = config["aiqum_admin_email"]
    msg["To"] = recipient

    try:
        with smtplib.SMTP(config["smtp_server"], int(config["smtp_port"]), timeout=30) as srv:
            srv.starttls()
            srv.login(config["smtp_user"], config["smtp_password"])
            srv.send_message(msg)
        return True
    except Exception as exc:
        print(f"    SMTP error: {exc}")
        return False


def build_dns_query(name: str, query_id: int) -> bytes:
    """Build a DNS A-record query packet.

    Args:
        name: Hostname to look up.
        query_id: 16-bit transaction ID.

    Returns:
        The wire-format query (recursion desired, one question, type A, class IN).
    """
    header = struct.pack(">HHHHHH", query_id, 0x0100, 1, 0, 0, 0)
    qname = b"".join(
        bytes([len(label)]) + label.encode("ascii") for label in name.strip(".").split(".") if label
    )
    return header + qname + b"\x00" + struct.pack(">HH", 1, 1)


def _skip_dns_name(data: bytes, pos: int) -> int:
    """Return the offset just past the (possibly compressed) name at ``pos``."""
    while True:
        length = data[pos]
        if length == 0:
            return pos + 1
        if length & 0xC0 == 0xC0:
            return pos + 2
        pos += 1 + length


def parse_dns_a_records(data: bytes, query_id: int) -> list[str]:
    """Extract the IPv4 addresses from a DNS response.

    Args:
        data: Raw response packet.
        query_id: Transaction ID the query was sent with.

    Returns:
        Dotted-quad addresses of the A records in the answer section; empty if
        the response carries none (including error responses).

    Raises:
        ValueError: If the packet is truncated or its ID does not match.
    """
    try:
        rid, flags, qdcount, ancount = struct.unpack(">HHHH", data[:8])
        if rid != query_id:
            raise ValueError("DNS response ID mismatch")
        if flags & 0x000F:  # non-zero RCODE (NXDOMAIN, SERVFAIL, REFUSED, ...)
            return []
        pos = 12
        for _ in range(qdcount):
            pos = _skip_dns_name(data, pos) + 4
        addresses: list[str] = []
        for _ in range(ancount):
            pos = _skip_dns_name(data, pos)
            rtype, rclass, _ttl, rdlength = struct.unpack(">HHIH", data[pos : pos + 10])
            pos += 10
            if pos + rdlength > len(data):
                raise ValueError("truncated DNS response: rdata past end of packet")
            if rtype == 1 and rclass == 1 and rdlength == 4:
                addresses.append(socket.inet_ntoa(data[pos : pos + 4]))
            pos += rdlength
        return addresses
    except (struct.error, IndexError) as exc:
        raise ValueError(f"truncated DNS response: {exc}") from exc


def query_dns_a(server: str, name: str, timeout: float = DNS_QUERY_TIMEOUT) -> list[str]:
    """Ask one DNS server for the A records of ``name`` over UDP.

    Args:
        server: DNS server address.
        name: Hostname to look up.
        timeout: Seconds to wait for the answer.

    Returns:
        The A-record addresses (possibly empty).

    Raises:
        OSError: If the server cannot be reached or does not answer in time
            (``TimeoutError`` is an ``OSError``), or the answer is malformed.
    """
    query_id = random.randint(0, 0xFFFF)  # nosec B311  # transaction ID, not a secret
    family = socket.AF_INET6 if ":" in server else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(build_dns_query(name, query_id), (server, 53))
        data, _ = sock.recvfrom(4096)
    try:
        return parse_dns_a_records(data, query_id)
    except ValueError as exc:
        raise OSError(str(exc)) from exc


def normalize_fingerprint(value: str) -> str:
    """Normalize a SHA-256 certificate fingerprint to 64 lowercase hex digits.

    Accepts the forms ``openssl x509 -fingerprint -sha256`` prints: with or
    without colons, in either case, with or without the ``... Fingerprint=``
    prefix.

    Args:
        value: The fingerprint as configured.

    Returns:
        The fingerprint as 64 lowercase hex characters.

    Raises:
        ValueError: If the value is not a SHA-256 fingerprint.
    """
    text = value.strip()
    if "=" in text:
        text = text.split("=", 1)[1]
    text = "".join(text.replace(":", "").split()).lower()
    if len(text) != 64 or any(c not in "0123456789abcdef" for c in text):
        raise ValueError("ontap_cert_fingerprint must be a SHA-256 fingerprint (64 hex digits)")
    return text


def _format_fingerprint(hex_digest: str) -> str:
    """Format a hex digest like openssl prints it (uppercase, colon separated)."""
    upper = hex_digest.upper()
    return ":".join(upper[i : i + 2] for i in range(0, len(upper), 2))


class OntapCertificateMismatchError(OSError):
    """ONTAP presented a certificate other than the pinned one."""


def _ontap_get_json(host: str, path: str, auth_token: str, fingerprint: str) -> Any:
    """GET a JSON document from ONTAP, sending credentials only to the pinned certificate.

    The TLS connection is opened first and the peer certificate's SHA-256 digest
    compared with ``fingerprint``; the request, with its ``Authorization``
    header, is written only on a match.

    Args:
        host: ``host`` or ``host:port`` of the ONTAP management interface.
        path: Request path with query string.
        auth_token: Base64 ``user:password`` for Basic auth.
        fingerprint: Normalized SHA-256 fingerprint (64 lowercase hex digits).

    Returns:
        The decoded JSON body.

    Raises:
        OntapCertificateMismatchError: If the presented certificate does not match.
        OSError: On connection failures or an HTTP error status.
        ValueError: If the body is not JSON.
    """
    conn = http.client.HTTPSConnection(  # nosec B309  # pinned below, before any request
        host, timeout=ONTAP_REST_TIMEOUT, context=make_ssl_context()
    )
    try:
        conn.connect()
        der = conn.sock.getpeercert(binary_form=True) if conn.sock is not None else None  # type: ignore[attr-defined]
        presented = hashlib.sha256(der).hexdigest() if der else ""
        if not presented or not hmac.compare_digest(presented, fingerprint):
            shown = _format_fingerprint(presented) if presented else "none"
            raise OntapCertificateMismatchError(
                "ONTAP presented a different certificate than ontap_cert_fingerprint: "
                f"expected {_format_fingerprint(fingerprint)}, presented {shown}"
            )
        conn.request(
            "GET",
            path,
            headers={"Authorization": f"Basic {auth_token}", "Accept": "application/json"},
        )
        resp = conn.getresponse()
        if resp.status >= 400:
            raise OSError(f"ONTAP REST returned HTTP {resp.status}")
        return json.loads(resp.read())
    except http.client.HTTPException as exc:
        raise OSError(f"ONTAP REST request failed ({exc})") from exc
    finally:
        conn.close()


def fetch_ontap_dns(config: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Read the DNS servers and search domains configured on the ONTAP cluster.

    Args:
        config: Package variables with ``ontap_cluster_ip``, ``ontap_admin_user``,
            ``ontap_admin_password`` and ``ontap_cert_fingerprint``.

    Returns:
        ``(servers, domains)`` collected from every DNS record.

    Raises:
        OntapCertificateMismatchError: If ONTAP presents a certificate other than the
            pinned one (no credentials are sent).
        OSError: If ONTAP cannot be reached or answers with an HTTP error.
        ValueError: If the fingerprint is missing or invalid, or the response is
            not the expected JSON.
    """
    raw_fingerprint = config.get("ontap_cert_fingerprint")
    if not raw_fingerprint:
        raise ValueError("ontap_cert_fingerprint is not set")
    fingerprint = normalize_fingerprint(str(raw_fingerprint))
    token = base64.b64encode(
        f"{config['ontap_admin_user']}:{config['ontap_admin_password']}".encode()
    ).decode("ascii")
    payload = _ontap_get_json(
        config["ontap_cluster_ip"],
        "/api/name-services/dns?fields=servers,domains",
        token,
        fingerprint,
    )
    records = payload.get("records") if isinstance(payload, dict) else None
    if not isinstance(records, list):
        raise ValueError("unexpected ONTAP DNS response")
    servers: list[str] = []
    domains: list[str] = []
    for record in records:
        if not isinstance(record, dict):
            continue
        for key, bucket in (("servers", servers), ("domains", domains)):
            for value in record.get(key) or []:
                if isinstance(value, str) and value not in bucket:
                    bucket.append(value)
    return servers, domains


def check_ontap_resolves_aiqum(config: dict[str, Any]) -> tuple[bool | None, str]:
    """Check that ONTAP's DNS servers resolve the AIQUM hostname to its IP.

    AIQUM tells ONTAP to connect back to ``wss://<vm_name>:56443``; if ONTAP
    cannot resolve that name, adding the cluster fails with a misleading
    HTTP 500 (#1168).

    Args:
        config: Package variables dict.

    Returns:
        ``(True, detail)`` if a DNS server returned ``ip_address`` for the
        hostname, ``(False, message)`` if the servers answered but never with
        that address, ``(None, reason)`` if the check was inconclusive (no
        ``vm_name``, no pinned ``ontap_cert_fingerprint`` so ONTAP is never
        contacted, a certificate mismatch, ONTAP REST or every DNS server
        unreachable).
    """
    vm_name = config.get("vm_name")
    if not vm_name:
        return None, ""
    if not config.get("ontap_cert_fingerprint"):
        return None, (
            "ONTAP's certificate is not pinned, so its DNS configuration was not read; "
            "set ontap_cert_fingerprint (SHA-256 of the ONTAP management certificate) "
            "to enable this check"
        )
    expected = config["ip_address"]

    try:
        servers, domains = fetch_ontap_dns(config)
    except (OSError, ValueError) as exc:
        return None, f"could not read ONTAP's DNS configuration ({exc})"
    if not servers:
        return None, "ONTAP has no DNS servers configured"

    candidates = [vm_name]
    for domain in domains:
        name = f"{vm_name}.{domain.strip('.')}"
        if name not in candidates:
            candidates.append(name)

    reached = False
    for server in servers:
        for name in candidates:
            try:
                addresses = query_dns_a(server, name)
            except OSError:
                continue
            reached = True
            if expected in addresses:
                return True, f"{name} -> {expected} via {server}"

    if not reached:
        return None, f"none of ONTAP's DNS servers ({', '.join(servers)}) answered"
    return False, (
        f"ONTAP's DNS servers ({', '.join(servers)}) do not resolve the AIQUM hostname "
        f"'{vm_name}' to {expected} (tried: {', '.join(candidates)})."
    )


def add_cluster(client: AIQUMClient, config: dict[str, Any]) -> None:
    """Add the ONTAP cluster to AIQUM (Step 5); every failure is non-fatal."""
    try:
        code, body = client.post(
            "/api/admin/datasources/clusters",
            body={
                "address": config["ontap_cluster_ip"],
                "username": config["ontap_admin_user"],
                "password": config["ontap_admin_password"],
                "port": 443,
                "protocol": "https",
            },
            timeout=CLUSTER_ADD_TIMEOUT,
        )
    except OSError as exc:
        # TimeoutError and URLError are both OSError. AIQUM may still finish
        # the add on its side, so report it and carry on like any other failure.
        print(f"  Cluster: no response ({exc}) (non-fatal)")
        return
    if code in (200, 201):
        print("  Cluster: OK")
    elif code == 409:
        print("  Cluster: Already exists (OK)")
    else:
        print(f"  Cluster: {code} (non-fatal)")
        # Best-effort detail extraction; mirrors the old behavior of the .text fallback
        message = ""
        if isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict):
                message = str(error.get("message", ""))
            if not message:
                message = str(body.get("_raw", ""))[:200]
        print(f"    {message}")


def main() -> int:
    """Run the First Experience Wizard against a freshly deployed AIQUM VM.

    Returns:
        0 on success, 1 on any fatal step failure.
    """
    config = load_config()
    base_url = f"https://{config['ip_address']}"
    new_password = config["aiqum_admin_password"]
    user = config["aiqum_admin_user"]

    print("=== AIQUM Initial Setup (First Experience Wizard) ===")
    print(f"  Target: {base_url}")

    pem_file = os.environ.get("AIQUM_CA_PEM_FILE", "")
    if not pem_file:
        print(
            "  ERROR: AIQUM_CA_PEM_FILE is not set: the setup needs the certificate read from "
            "the VM, and does not connect without verifying it"
        )
        return 1
    try:
        ssl_context = make_pinned_context(pem_file)
    except (OSError, ValueError, ssl.SSLError) as exc:
        print(f"  ERROR: cannot use the AIQUM certificate from {pem_file}: {exc}")
        return 1

    client = AIQUMClient(base_url, user, DEFAULT_PASSWORD, ssl_context)

    # Determine current password
    code, _ = client.get(
        "/api/management-server/admin/options",
        params={"option": "autosupport.enabled"},
    )
    if code == 401:
        client.set_auth(user, new_password)
        code, _ = client.get(
            "/api/management-server/admin/options",
            params={"option": "autosupport.enabled"},
        )
        if code == 401:
            print("  ERROR: Cannot authenticate with default or configured password")
            return 1
        print("  Authenticated with configured password (setup may be partial)")
        password_already_changed = True
    else:
        print("  Authenticated with default password")
        password_already_changed = False

    # Step 1: Email/SMTP
    print("\nStep 1: Configuring email and SMTP...")
    smtp_options: dict[str, str | int | bool] = {
        "email.fromAddress": config["aiqum_admin_email"],
        "mail.smtp.host": config["smtp_server"],
        "mail.smtp.port": config["smtp_port"],
        "mail.smtp.starttls": "true",
        "mail.smtp.username": config["smtp_user"],
        "mail.smtp.password": config["smtp_password"],
    }
    all_ok = True
    for name, value in smtp_options.items():
        if not save_option(client, name, value):
            all_ok = False
    print(f"  Email/SMTP: {'OK' if all_ok else 'PARTIAL (check above)'}")

    # Step 2: AutoSupport
    print("\nStep 2: Enabling AutoSupport...")
    if save_option(client, "autosupport.enabled", "true"):
        print("  AutoSupport: OK")
    else:
        print("  AutoSupport: FAILED")
        return 1

    # Step 3: Change password
    print("\nStep 3: Changing admin password...")
    if password_already_changed:
        print("  Skipped (already using configured password)")
    else:
        code, body = client.put(
            "/api/management-server/admin/users/current/password",
            body={
                "currentPassword": DEFAULT_PASSWORD,
                "newPassword": new_password,
                "confirmPassword": new_password,
            },
            content_type=HAL_JSON,
        )
        if code in (200, 201, 204):
            print("  Password: OK")
            client.set_auth(user, new_password)
        else:
            # Avoid logging full response body; _raw field is a best-effort snippet
            snippet = str(body.get("_raw", ""))[:200] if body else ""
            print(f"  Password: FAILED ({code}) {snippet}")
            return 1

    # Step 4: API Gateway
    print("\nStep 4: Enabling API Gateway...")
    if save_option(client, "api.gateway.enabled", "true"):
        print("  API Gateway: OK")
    else:
        print("  API Gateway: FAILED")
        return 1

    # Step 5: Add ONTAP cluster
    print(f"\nStep 5: Adding ONTAP cluster ({config['ontap_cluster_ip']})...")
    verdict, detail = check_ontap_resolves_aiqum(config)
    if verdict is False:
        print(f"  ERROR: {detail}")
        print(
            "    AIQUM gives ONTAP a wss://<hostname>:56443 address to connect back to. Without\n"
            "    DNS for it, AIQUM's cluster-add error (HTTP 500, mentioning clock skew or the\n"
            "    EMS destination limit) is misleading. Publish a DNS record for the hostname on\n"
            "    ONTAP's DNS server (e.g. publish_dns/dns_domain on the aiqum package) and make\n"
            "    sure ONTAP's DNS search domain covers it."
        )
        print("  Cluster: skipped, hostname not resolvable from ONTAP (non-fatal)")
    else:
        if verdict is True:
            print(f"  DNS pre-check: OK ({detail})")
        elif detail:
            print(f"  WARNING: DNS pre-check inconclusive: {detail}; adding the cluster anyway")
        add_cluster(client, config)

    # Step 6: Mark setup complete
    print("\nStep 6: Marking initial setup complete...")
    if save_option(client, "initialSetupComplete", True):
        print("  Setup complete: OK")
    else:
        print("  Setup complete: FAILED")
        return 1

    # Step 7: Create default alert policy
    alert_email = config.get("aiqum_alert_email", "")
    if alert_email:
        alert_name = f"Alerts to {alert_email}"
        print("\nStep 7: Creating default alert policy...")
        if create_alert(client, alert_name, alert_email):
            print(f"  Alert: OK ({alert_name})")
            # Step 8: Send test email
            print("\nStep 8: Sending test alert email...")
            if send_test_email(config, alert_email):
                print(f"  Test email: OK (sent to {alert_email})")
            else:
                print("  Test email: FAILED (non-fatal)")
        else:
            print("  Alert: FAILED (non-fatal)")
    else:
        print("\nStep 7: Skipping alert setup (aiqum_alert_email not set)")

    print("\n=== AIQUM Initial Setup Complete ===")
    print(f"  URL: {base_url}/")
    print(f"  User: {user}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
