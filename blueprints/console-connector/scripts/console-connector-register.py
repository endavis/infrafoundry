#!/usr/bin/env python3
"""Register a NetApp Console agent with the NetApp Console (idempotent).

Reads ``INFRAFOUNDRY_PACKAGE_VARS`` (a JSON object of package variables, secrets
included) from the environment. No secret is taken from argv or printed.

Registration runs only when ``console_client_id``, ``console_client_secret`` and
``console_admin_email`` are all set. With none of them set it logs a skip and
exits 0; with only some set it fails and names the missing ones.

With ``--remove`` the script instead deregisters the agent from the Console (used by
the blueprint's ``on_destroy`` event, #1629): it lists the Console's agents, picks every
one whose callback address host equals ``ip_address`` and deletes it; an agent still listed
as active is waited on, up to 15 minutes, until the Console reports it inactive (#1966), and
every agent is tried before the failures are reported together. When none matches and
the package was deployed at another address (``deployed_inputs.ip_address``, recorded at
deploy time, #1954), it deletes the agents at that address that are not active; an active
agent there is left alone. When nothing is removed it says which addresses it searched and
writes a warning to ``INFRAFOUNDRY_WARNINGS_FILE`` if the stale entry may remain. It makes
Console calls only, so it needs no ``--agent-cert``. The ``agents-mgmt`` endpoints are
undocumented; they are what the Console web UI uses.

With ``--fetch-installer <dir>`` the script instead prepares the Console agent installer
(#1948). When the installer mirror inputs are all set it prints ``mirror`` and makes no
request. Otherwise it uses the service account to list the active installer releases, picks
the highest version, downloads its signed bundle, checks the bundled SHA-256, pins the signing
certificate and verifies the signature with ``openssl``, then leaves only the verified
installer in ``<dir>`` and prints ``console <sha256> <installer name>``. The signed download
URL is a credential; its query string is never printed.

Every request to the agent is TLS-pinned to the agent's own certificate, passed as
a PEM file path with ``--agent-cert``, so neither the bearer token nor the setup
status is exchanged with any other server.

Stdlib only (see docs/development/blueprint-script-portability.md).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess  # nosec B404  # openssl is run with list args, never a shell
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

TOKEN_URL = "https://netapp-cloud-account.auth0.com/oauth/token"  # nosec B105  # OAuth endpoint URL, not a secret
TOKEN_AUDIENCE = "https://api.cloud.netapp.com"  # nosec B105  # OAuth endpoint URL, not a secret
ACCOUNTS_URL = "https://api.bluexp.netapp.com/tenancy/account"
CONNECTORS_URL = "https://api.bluexp.netapp.com/agents-mgmt/list-connectors"
AGENT_MGMT_URL = "https://api.bluexp.netapp.com/agents-mgmt/agent"
AGENT_URL_TEMPLATE = "https://{ip}/occm/api/occm"
RELEASES_URL = "https://api.bluexp.netapp.com/gradual/agent/releases"
RELEASE_FILTER = "(state eq 'ACTIVE') and (releaseType eq 'STANDARD_RESTRICTED_INSTALLER')"
SIGNED_URL_SCHEME = "https"
# Identity of the certificate that signs the installer, as the RDNs `openssl x509` prints.
SIGNER_SUBJECT = ("C=US", "ST=California", "L=Sunnyvale", "O=NetApp, Inc", "CN=NetApp, Inc")
SIGNER_ISSUER = ("C=US", "O=Entrust, Inc.", "CN=Entrust Code Signing CA - OVCS2")
MIRROR_KEYS = ("console_agent_url_base", "console_agent_installer", "console_agent_sha256")
SERVICE_ACCOUNT_KEYS = ("console_client_id", "console_client_secret", "console_admin_email")
INSTALLER_NAME_RE = re.compile(r"netapp-console-agent-[0-9][0-9A-Za-z._-]*")
SIDE_CAR_SUFFIXES = (".sha256", ".md5", ".sig")
SIGNING_CERT_NAME = "installer_signing.crt"
SMALL_MEMBER_LIMIT = 1024 * 1024
CHUNK = 1024 * 1024
TIMEOUT = 30
PORTAL_POLL_INTERVAL = 2.0
PORTAL_POLL_TIMEOUT = 60.0
AGENT_INACTIVE_POLL_INTERVAL = 15.0
AGENT_INACTIVE_TIMEOUT = 900.0

ADMIN_HINT = (
    "The service account needs an admin role (e.g. Organization admin) on the "
    "NetApp Console organization."
)
_ADMIN_ERROR = "not associated as admin"


class RegistrationError(Exception):
    """Raised for any failure that must stop registration."""


@dataclass(frozen=True)
class Config:
    """Resolved registration settings."""

    ip: str
    client_id: str
    client_secret: str
    admin_email: str
    account_id: str
    company: str
    site: str  # the Console shows this as the agent's name
    deployed_ip: str = ""


def load_config(package_vars: dict[str, Any]) -> Config | None:
    """Build a Config from package variables.

    Args:
        package_vars: Decoded INFRAFOUNDRY_PACKAGE_VARS.

    Returns:
        A Config, or None when no registration input is set (skip).

    Raises:
        RegistrationError: If only some of the required inputs are set.
    """

    def get(key: str) -> str:
        return str(package_vars.get(key) or "").strip()

    required = ("console_client_id", "console_client_secret", "console_admin_email")
    missing = [k for k in required if not get(k)]
    if len(missing) == len(required):
        return None
    if missing:
        raise RegistrationError(
            "registration is partly configured; also set: " + ", ".join(missing)
        )
    ip = get("ip_address")
    if not ip:
        raise RegistrationError("ip_address is not set")
    deployed = package_vars.get("deployed_inputs")
    deployed_ip = ""
    if isinstance(deployed, dict):
        deployed_ip = str(deployed.get("ip_address") or "").strip()
    return Config(
        ip=ip,
        deployed_ip=deployed_ip,
        client_id=get("console_client_id"),
        client_secret=get("console_client_secret"),
        admin_email=get("console_admin_email"),
        account_id=get("console_account_id"),
        company=get("console_company") or get("vm_name") or "infrafoundry",
        site=get("console_site") or get("vm_name") or "default",
    )


def parse_setup_status(payload: dict[str, Any]) -> tuple[bool, str]:
    """Extract (is_setup, account_id) from a support-services response."""
    is_setup = bool((payload.get("setupInfo") or {}).get("isSetup"))
    account = str((payload.get("tenancyServiceInformation") or {}).get("accountId") or "")
    return is_setup, account


def needs_portal_register(payload: dict[str, Any]) -> bool:
    """True when the agent has no Console login (auth0 client ID) yet."""
    portal = payload.get("portalService") or {}
    auth0 = portal.get("auth0Information") or {}
    return not str(auth0.get("clientId") or "").strip()


def choose_account(configured: str, accounts: list[dict[str, Any]]) -> str:
    """Pick the tenancy account ID.

    Raises:
        RegistrationError: If none is configured and the choice is not unique.
    """
    if configured:
        return configured
    if len(accounts) == 1:
        return str(accounts[0].get("accountPublicId") or "")
    choices = ", ".join(f"{a.get('accountName')} ({a.get('accountPublicId')})" for a in accounts)
    raise RegistrationError(
        "cannot pick the NetApp Console account; set console_account_id to one of: "
        + (choices or "(none returned)")
    )


def build_register_body(cfg: Config, account_id: str) -> dict[str, Any]:
    """Build the setup-portal/init request body.

    The Console shows ``site`` as the agent's name.
    """
    return {
        "adminUser": {"email": cfg.admin_email},
        "company": cfg.company,
        "site": cfg.site,
        "tenancyAccountId": account_id,
    }


def explain_error(message: str) -> str:
    """Add a hint to known registration error messages."""
    if _ADMIN_ERROR in message:
        return f"{message}. {ADMIN_HINT}"
    return message


def redact(text: str, secrets: list[str]) -> str:
    """Replace every non-empty secret in text with ***."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text


def pinned_context(pem: str) -> ssl.SSLContext:
    """TLS context that trusts exactly one (self-signed) certificate.

    Raises:
        RegistrationError: If pem is empty or not a certificate.
    """
    if "BEGIN CERTIFICATE" not in pem:
        raise RegistrationError("agent certificate pin is empty or not a PEM certificate")
    try:
        ctx = ssl.create_default_context(cadata=pem)
    except (ssl.SSLError, ValueError) as exc:
        raise RegistrationError(f"agent certificate pin is invalid: {exc}") from None
    ctx.verify_mode = ssl.CERT_REQUIRED
    # The trust anchor is the one self-signed cert itself; its name is not checked.
    ctx.check_hostname = False
    return ctx


def load_pin(path: str) -> str:
    """Read the pinned agent certificate PEM from path (fail closed)."""
    if not path:
        raise RegistrationError("--agent-cert <pem file> is required for registration")
    try:
        pem = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise RegistrationError(f"cannot read agent certificate pin {path}: {exc}") from None
    pinned_context(pem)
    return pem


def _request(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    token: str = "",
    pin: str = "",
    extra_headers: dict[str, str] | None = None,
) -> Any:
    """Send a JSON request and return the decoded JSON body.

    Raises:
        RegistrationError: On HTTP or network errors (message carries the API text).
    """
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    headers.update(extra_headers or {})
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    ctx = pinned_context(pin) if pin else None
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx) as resp:  # nosec B310  # https endpoint from constants/package variables
            raw = resp.read().decode() or "{}"
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        with contextlib.suppress(ValueError, AttributeError):
            detail = str(json.loads(detail).get("message") or detail)
        raise RegistrationError(f"HTTP {exc.code} from {method} {url}: {detail}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise RegistrationError(f"cannot reach {method} {url}: {exc}") from None
    try:
        return json.loads(raw)
    except ValueError:
        raise RegistrationError(f"non-JSON response from {method} {url}") from None


def get_support_services(cfg: Config, pin: str) -> dict[str, Any]:
    """Read the agent's support-services document, pinned to the agent certificate."""
    base = AGENT_URL_TEMPLATE.format(ip=cfg.ip)
    payload = _request(f"{base}/system/support-services", pin=pin)
    return payload if isinstance(payload, dict) else {}


def get_status(cfg: Config, pin: str) -> tuple[bool, str]:
    """Read the agent's setup status, trusting only the pinned agent certificate."""
    return parse_setup_status(get_support_services(cfg, pin))


def ensure_portal_registered(cfg: Config, pin: str, payload: dict[str, Any]) -> None:
    """Run the agent's own register step when it has no Console login yet.

    A fresh agent has no ``portalService.auth0Information.clientId`` and refuses
    ``setup-portal/init`` until it has one. HTTP 409 means the step already ran.

    Raises:
        RegistrationError: If the register call fails or the client ID never appears.
    """
    if not needs_portal_register(payload):
        return
    base = AGENT_URL_TEMPLATE.format(ip=cfg.ip)
    try:
        _request(f"{base}/setup-portal/register", method="POST", pin=pin)
    except RegistrationError as exc:
        if "HTTP 409" not in str(exc):
            raise
    deadline = time.monotonic() + PORTAL_POLL_TIMEOUT
    while True:
        if not needs_portal_register(get_support_services(cfg, pin)):
            return
        if time.monotonic() >= deadline:
            raise RegistrationError(
                "agent did not report a Console login (auth0 client ID) after its register step"
            )
        time.sleep(PORTAL_POLL_INTERVAL)


def fetch_token(cfg: Config) -> str:
    """Get an API token with the client-credentials grant."""
    resp = _request(
        TOKEN_URL,
        method="POST",
        body={
            "grant_type": "client_credentials",
            "client_id": cfg.client_id,
            "client_secret": cfg.client_secret,
            "audience": TOKEN_AUDIENCE,
        },
    )
    token = str(resp.get("access_token") or "") if isinstance(resp, dict) else ""
    if not token:
        raise RegistrationError("token response had no access_token")
    return token


def resolve_account(cfg: Config, token: str) -> str:
    """Return the configured account ID, or the only account the service account sees.

    Raises:
        RegistrationError: If none is configured and the choice is not unique.
    """
    if cfg.account_id:
        return cfg.account_id
    listed = _request(ACCOUNTS_URL, token=token)
    return choose_account("", listed if isinstance(listed, list) else [])


def register(cfg: Config, pin: str) -> str:
    """Run the registration flow.

    Args:
        cfg: Registration settings.
        pin: PEM of the agent certificate; trusted for the authenticated call.

    Returns:
        "already-registered" or "registered".

    Raises:
        RegistrationError: On any failure.
    """
    pinned_context(pin)  # fail closed before any request
    status = get_support_services(cfg, pin)
    is_setup, _ = parse_setup_status(status)
    if is_setup:
        return "already-registered"
    ensure_portal_registered(cfg, pin, status)
    token = fetch_token(cfg)
    account_id = resolve_account(cfg, token)
    base = AGENT_URL_TEMPLATE.format(ip=cfg.ip)
    try:
        _request(
            f"{base}/setup-portal/init",
            method="POST",
            body=build_register_body(cfg, account_id),
            token=token,
            pin=pin,
        )
    except RegistrationError as exc:
        raise RegistrationError(explain_error(str(exc))) from None
    is_setup, account = get_status(cfg, pin)
    if not is_setup or account != account_id:
        raise RegistrationError(
            f"agent did not report registration to account {account_id} after init"
        )
    return "registered"


def _occms(listing: Any) -> list[dict[str, Any]]:
    """Flatten a list-connectors response into occm dicts (tolerates three shapes)."""
    entries = listing if isinstance(listing, list) else [listing]
    occms: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        nested = entry.get("occms")
        if isinstance(nested, list):
            occms.extend(o for o in nested if isinstance(o, dict))
        else:
            occms.append(entry)
    return occms


def _callback_host(uri: str) -> str:
    """Return the lowercase host of a callback URI (scheme optional), or ''."""
    text = uri.strip()
    if not text:
        return ""
    try:
        return (urllib.parse.urlsplit(text if "//" in text else "//" + text).hostname or "").lower()
    except ValueError:
        return ""


def agents_at_address(listing: Any, address: str) -> list[tuple[str, str]]:
    """Return ``(agent_id, status)`` for every listed agent whose callback host is address.

    Entries with no agent ID are skipped. The host is compared exactly, not as a substring.
    The status is the agent's own (``agent.status``: active, inactive or pending); the outer
    ``status`` reads "active" for every agent, even one whose VM is gone, so it is only the
    fallback when the agent carries none.
    """
    wanted = address.strip().lower()
    found: list[tuple[str, str]] = []
    for occm in _occms(listing):
        agent = occm.get("agent") if isinstance(occm.get("agent"), dict) else {}
        agent_id = str(agent.get("agentId") or occm.get("agentId") or "")
        if not agent_id or not wanted:
            continue
        if _callback_host(str(occm.get("primaryCallbackUri") or "")) != wanted:
            continue
        status = str(agent.get("status") or occm.get("status") or "")
        found.append((agent_id, status))
    return found


def _warn(message: str) -> None:
    """Append a warning to ``INFRAFOUNDRY_WARNINGS_FILE`` when it is set; never raise."""
    path = os.environ.get("INFRAFOUNDRY_WARNINGS_FILE")
    if not path:
        return
    record = json.dumps({"source": "console-connector", "message": message}) + "\n"
    with contextlib.suppress(OSError), open(path, "a", encoding="utf-8") as handle:
        handle.write(record)


def _delete_agent(agent_id: str, token: str, account: str) -> None:
    """Delete one Console agent; a refusal names the agent ID.

    The DELETE needs the ``X-Tenancy-Account-Id`` header, else the Console answers 400 (#1963).
    """
    try:
        _request(
            f"{AGENT_MGMT_URL}/{urllib.parse.quote(agent_id, safe='')}",
            method="DELETE",
            token=token,
            extra_headers={"X-Tenancy-Account-Id": account},
        )
    except RegistrationError as exc:
        raise RegistrationError(
            f"{redact(str(exc), [token])}. Remove agent {agent_id} in the NetApp Console under "
            "Agents > Manage agents"
        ) from None


def _sleep(seconds: float) -> None:
    """Sleep; a seam the tests replace so the wait for an inactive agent runs instantly."""
    time.sleep(seconds)


def _monotonic() -> float:
    """Read the monotonic clock; a seam the tests replace together with ``_sleep``."""
    return time.monotonic()


def _wait_inactive(agent_id: str, address: str, token: str, account: str) -> bool:
    """Wait until the Console no longer lists an agent as active.

    The Console still reports an agent active for a while after its VM is gone, and refuses
    to delete it then (#1966). The connector list is re-read every
    ``AGENT_INACTIVE_POLL_INTERVAL`` seconds, for at most ``AGENT_INACTIVE_TIMEOUT``.

    Returns:
        True when the agent is still listed (now not active), False when it left the list.

    Raises:
        RegistrationError: If the agent is still active when the wait runs out.
    """
    url = f"{CONNECTORS_URL}/{urllib.parse.quote(account, safe='')}"
    deadline = _monotonic() + AGENT_INACTIVE_TIMEOUT
    while _monotonic() < deadline:
        _sleep(AGENT_INACTIVE_POLL_INTERVAL)
        current = dict(agents_at_address(_request(url, token=token), address))
        if agent_id not in current:
            return False
        if current[agent_id].strip().lower() != "active":
            return True
    raise RegistrationError(
        f"agent {agent_id} is still active after {AGENT_INACTIVE_TIMEOUT:.0f} s. Remove it in "
        "the NetApp Console under Agents > Manage agents"
    )


def deregister(cfg: Config) -> str:
    """Remove the Console agents registered for this package.

    Agents at ``cfg.ip`` are removed. When there are none and the package was deployed at
    another address (``cfg.deployed_ip``), the agents there that are not active are removed:
    the hook runs after the VM is gone, so an active agent at the old address belongs to
    something else and is left alone (#1954).

    An agent at ``cfg.ip`` that is still listed as active is waited on (the Console has not yet
    noticed its VM is gone) until it is inactive, then deleted; one that leaves the list while
    waiting counts as removed. Every agent is tried; failures are collected and raised together.

    Returns:
        A one-line result message.

    Raises:
        RegistrationError: On any failure; each failed agent is named with the hint to remove it
            under Agents > Manage agents.
    """
    token = fetch_token(cfg)
    account = resolve_account(cfg, token)
    listing = _request(f"{CONNECTORS_URL}/{urllib.parse.quote(account, safe='')}", token=token)
    matches = agents_at_address(listing, cfg.ip)
    removed: list[str] = []
    skipped: list[str] = []
    searched = [cfg.ip]
    to_wait: set[str] = set()
    if matches:
        to_delete = [agent_id for agent_id, _status in matches]
        to_wait = {a for a, status in matches if status.strip().lower() == "active"}
    else:
        to_delete = []
        if cfg.deployed_ip and cfg.deployed_ip != cfg.ip:
            searched.append(cfg.deployed_ip)
            for agent_id, status in agents_at_address(listing, cfg.deployed_ip):
                if status.strip().lower() == "active":
                    skipped.append(agent_id)
                else:
                    to_delete.append(agent_id)
    failures: list[str] = []
    vanished: list[str] = []
    for agent_id in to_delete:
        try:
            if agent_id in to_wait and not _wait_inactive(agent_id, cfg.ip, token, account):
                vanished.append(agent_id)
                continue
            _delete_agent(agent_id, token, account)
        except RegistrationError as exc:
            failures.append(redact(str(exc), [token]))
            continue
        removed.append(agent_id)
    done = removed + vanished
    summary = ""
    if done:
        summary = "removed Console agent(s): " + ", ".join(done)
        if vanished:
            summary += f" (already gone from the Console, nothing to delete: {', '.join(vanished)})"
    if failures:
        raise RegistrationError("; ".join(failures) + (f". {summary}" if summary else ""))
    if summary:
        return summary
    where = " or ".join(searched)
    message = f"no Console agent registered at {where}; nothing to do"
    if skipped:
        message += (
            f"; left active agent(s) at {cfg.deployed_ip}: {', '.join(skipped)} "
            "(an active agent is never removed by the deployed-address fallback)"
        )
    if cfg.deployed_ip and cfg.deployed_ip == cfg.ip:
        return message
    if not cfg.deployed_ip:
        message += "; no deployed address was recorded for this package"
    _warn(
        message + ". If the agent was registered at an earlier address, remove it in the "
        "NetApp Console under Agents > Manage agents."
    )
    return message


def installer_source(package_vars: dict[str, Any]) -> str:
    """Decide where the installer comes from: ``"mirror"`` or ``"console"``.

    A complete mirror wins. With no mirror input set the service account inputs are
    required.

    Raises:
        RegistrationError: If the mirror is partly set, or neither source is complete.
    """

    def get(key: str) -> str:
        return str(package_vars.get(key) or "").strip()

    mirror_set = [k for k in MIRROR_KEYS if get(k)]
    if len(mirror_set) == len(MIRROR_KEYS):
        return "mirror"
    if mirror_set:
        missing = [k for k in MIRROR_KEYS if not get(k)]
        raise RegistrationError(
            "installer mirror is partly configured; also set: " + ", ".join(missing)
        )
    missing = [k for k in SERVICE_ACCOUNT_KEYS if not get(k)]
    if missing:
        raise RegistrationError(
            "no installer source: set the mirror inputs (" + ", ".join(MIRROR_KEYS) + ") or "
            "the service account inputs; missing: " + ", ".join(missing)
        )
    return "console"


def _version_key(version: Any) -> tuple[int, ...] | None:
    """Numeric sort key of a dotted release version, or None when it is not one."""
    text = str(version or "").strip()
    if not re.fullmatch(r"\d+(\.\d+)*", text):
        return None
    return tuple(int(part) for part in text.split("."))


def pick_latest_release(listing: Any) -> dict[str, Any]:
    """Pick the active installer release with the highest version.

    The release ``checksum`` is never read: it is not the digest of the download.

    Raises:
        RegistrationError: If no active installer release is listed.
    """
    items = listing.get("items") if isinstance(listing, dict) else None
    best: tuple[tuple[int, ...], dict[str, Any]] | None = None
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        if (
            item.get("state") != "ACTIVE"
            or item.get("releaseType") != "STANDARD_RESTRICTED_INSTALLER"
        ):
            continue
        key = _version_key(item.get("releaseVersion"))
        if key is not None and (best is None or key > best[0]):
            best = (key, item)
    if best is None:
        raise RegistrationError("the NetApp Console lists no active agent installer release")
    return best[1]


def list_releases(token: str) -> Any:
    """List the active installer releases."""
    query = urllib.parse.urlencode({"filter": RELEASE_FILTER}, quote_via=urllib.parse.quote)
    return _request(f"{RELEASES_URL}?{query}", token=token)


def safe_url(url: str) -> str:
    """Return url without its query string and fragment (a signed URL's query is a credential)."""
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def sign_release_url(token: str, account_id: str, release_id: str) -> str:
    """Ask the Console for a signed download URL of a release.

    Raises:
        RegistrationError: If the response carries no https ``signedUrl``.
    """
    resp = _request(
        f"{RELEASES_URL}/{urllib.parse.quote(release_id, safe='')}",
        method="PATCH",
        body={"stateDesired": "SIGN_URL"},
        token=token,
        extra_headers={"x-organization-id": account_id},
    )
    url = str(resp.get("signedUrl") or "") if isinstance(resp, dict) else ""
    if not url:
        raise RegistrationError("the NetApp Console returned no signed download URL")
    if urllib.parse.urlsplit(url).scheme != SIGNED_URL_SCHEME:
        raise RegistrationError(
            f"the signed download URL is not {SIGNED_URL_SCHEME}: {safe_url(url)}"
        )
    return url


def download(url: str, dest: Path) -> None:
    """Download url to dest without credentials; errors never carry the query string.

    Raises:
        RegistrationError: On HTTP or network errors.
    """
    shown = safe_url(url)
    query = urllib.parse.urlsplit(url).query
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp, dest.open("wb") as out:  # nosec B310  # signed https URL checked by sign_release_url
            shutil.copyfileobj(resp, out, CHUNK)
    except urllib.error.HTTPError as exc:
        raise RegistrationError(f"HTTP {exc.code} downloading {shown}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise RegistrationError(redact(f"cannot download {shown}: {exc}", [url, query])) from None


def _safe_member_path(name: str) -> bool:
    """True for a relative path with no ``..`` component."""
    path = PurePosixPath(name)
    return not path.is_absolute() and ".." not in path.parts


def extract_bundle(bundle: Path, dest: Path) -> str:
    """Extract the installer, its digest, signature and signing certificate from bundle.

    Only those four regular files are written, by name, flat into dest; nothing else in
    the archive is extracted. The files may sit in a top-level directory (the Console's
    tar wraps them in one named like the installer); directory entries are skipped, while a
    symlink, hardlink or other non-regular member with a matching name is rejected.

    Returns:
        The installer file name.

    Raises:
        RegistrationError: If the bundle is not a safe archive or a member is missing.
    """
    try:
        with tarfile.open(bundle, "r:gz") as tar:
            members = tar.getmembers()
            for member in members:
                if not _safe_member_path(member.name):
                    raise RegistrationError(f"bundle member has an unsafe path: {member.name!r}")
            by_name: dict[str, tarfile.TarInfo] = {}
            for member in members:
                if member.isdir():
                    continue
                base = PurePosixPath(member.name).name
                sidecar = base.endswith(SIDE_CAR_SUFFIXES)
                if base != SIGNING_CERT_NAME and not (
                    INSTALLER_NAME_RE.fullmatch(base)
                    and (not sidecar or INSTALLER_NAME_RE.fullmatch(base.rsplit(".", 1)[0]))
                ):
                    continue
                if base.endswith(".md5"):
                    continue
                if not member.isreg():
                    raise RegistrationError(f"bundle member {base} is not a regular file")
                if base in by_name:
                    raise RegistrationError(f"bundle holds {base} twice")
                by_name[base] = member
            installers = [
                n for n in by_name if n != SIGNING_CERT_NAME and not n.endswith(SIDE_CAR_SUFFIXES)
            ]
            installer = installers[0] if len(installers) == 1 else ""
            if not installer:
                raise RegistrationError("bundle holds no single installer file")
            needed = [installer, installer + ".sha256", installer + ".sig", SIGNING_CERT_NAME]
            for name in needed:
                if name not in by_name:
                    raise RegistrationError(f"bundle lacks {name}")
                if name != installer and by_name[name].size > SMALL_MEMBER_LIMIT:
                    raise RegistrationError(f"bundle member {name} is implausibly large")
            for name in needed:
                src = tar.extractfile(by_name[name])
                if src is None:
                    raise RegistrationError(f"cannot read bundle member {name}")
                with src, (dest / name).open("wb") as out:
                    shutil.copyfileobj(src, out, CHUNK)
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise RegistrationError(f"cannot read the installer bundle: {exc}") from None
    return installer


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_sha256(installer: Path, digest_file: Path) -> str:
    """Check installer against the bundled ``.sha256`` file.

    Returns:
        The verified lowercase hex digest.

    Raises:
        RegistrationError: If the digest file is malformed or the digest differs.
    """
    text = digest_file.read_text(encoding="utf-8", errors="replace").split()
    expected = text[0].lower() if text else ""
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise RegistrationError(f"{digest_file.name} does not hold a SHA-256 digest")
    actual = _file_sha256(installer)
    if actual != expected:
        raise RegistrationError(f"{installer.name} does not match its bundled SHA-256")
    return actual


def _openssl(args: list[str], data: bytes | None = None) -> bytes:
    """Run openssl with list args and return stdout.

    Raises:
        RegistrationError: If openssl is missing or exits non-zero.
    """
    try:
        result = subprocess.run(  # fixed argv, no shell (B603 and B607 are skipped project-wide)
            ["openssl", *args], input=data, capture_output=True, check=False, timeout=120
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RegistrationError(
            f"cannot run openssl (needed to verify the installer): {exc}"
        ) from None
    if result.returncode != 0:
        detail = result.stderr.decode(errors="replace").strip().splitlines()
        raise RegistrationError(
            f"openssl {args[0]} failed: {detail[-1] if detail else 'no output'}"
        )
    return result.stdout


def _name_rdns(output: str, label: str) -> tuple[str, ...]:
    """Parse the RDNs of ``label=`` from ``openssl x509 -nameopt sep_multiline`` output."""
    rdns: list[str] = []
    active = False
    for line in output.splitlines():
        if line.startswith(("subject=", "issuer=")):
            active = line.startswith(label + "=")
            continue
        if active and line.strip():
            rdns.append(line.strip())
    return tuple(rdns)


def verify_signature(installer: Path, signature: Path, cert: Path, key_pin: str = "") -> str:
    """Pin the signing certificate and verify the installer signature.

    The certificate subject and issuer must equal ``SIGNER_SUBJECT`` and ``SIGNER_ISSUER``;
    when key_pin is set its public key's SHA-256 must match too.

    Returns:
        The SHA-256 of the signing certificate's DER public key (for the operator to pin).

    Raises:
        RegistrationError: If the identity pin or the signature check fails.
    """
    text = _openssl(
        ["x509", "-in", str(cert), "-noout", "-subject", "-issuer", "-nameopt", "sep_multiline"]
    ).decode(errors="replace")
    subject = _name_rdns(text, "subject")
    issuer = _name_rdns(text, "issuer")
    if subject != SIGNER_SUBJECT or issuer != SIGNER_ISSUER:
        raise RegistrationError(
            "the installer is not signed by the expected NetApp certificate "
            f"(subject {', '.join(subject)}; issuer {', '.join(issuer)})"
        )
    pem = _openssl(["x509", "-in", str(cert), "-noout", "-pubkey"])
    fingerprint = hashlib.sha256(_openssl(["pkey", "-pubin", "-outform", "DER"], pem)).hexdigest()
    if key_pin and fingerprint != key_pin.lower():
        raise RegistrationError(
            "the installer signing key does not match console_agent_signing_key_sha256; "
            "NetApp may have rotated its installer signing key. Verify the bundle, then set "
            f"console_agent_signing_key_sha256 to the new key fingerprint (key is {fingerprint})"
        )
    pubkey = cert.with_name("installer_signing.pub")
    pubkey.write_bytes(pem)
    try:
        _openssl(
            [
                "dgst",
                "-sha256",
                "-verify",
                str(pubkey),
                "-signature",
                str(signature),
                str(installer),
            ]
        )
    except RegistrationError:
        raise RegistrationError(f"the signature of {installer.name} does not verify") from None
    return fingerprint


def fetch_installer(cfg: Config, out_dir: Path, key_pin: str = "") -> tuple[str, str]:
    """Download, verify and keep the latest Console agent installer in out_dir.

    Returns:
        ``(sha256, installer file name)`` of the verified installer.

    Raises:
        RegistrationError: On any API, download or verification failure.
    """
    token = fetch_token(cfg)
    account_id = resolve_account(cfg, token)
    release = pick_latest_release(list_releases(token))
    url = sign_release_url(token, account_id, str(release["id"]))
    work = Path(tempfile.mkdtemp(prefix="fetch-", dir=out_dir))
    try:
        bundle = work / "bundle.tar.gz"
        download(url, bundle)
        name = extract_bundle(bundle, work)
        installer = work / name
        digest = check_sha256(installer, work / (name + ".sha256"))
        fingerprint = verify_signature(
            installer, work / (name + ".sig"), work / SIGNING_CERT_NAME, key_pin
        )
        print(f"  signing key SHA-256: {fingerprint}", file=sys.stderr)
        installer.replace(out_dir / name)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return digest, name


def _flag_value(argv: list[str], flag: str) -> str:
    """Return the value of ``flag <v>`` or ``flag=<v>`` from argv, or ''."""
    for i, arg in enumerate(argv):
        if arg == flag and i + 1 < len(argv):
            return argv[i + 1]
        if arg.startswith(flag + "="):
            return arg.split("=", 1)[1]
    return ""


def run_fetch_installer(package_vars: dict[str, Any], out_dir: str) -> int:
    """Handle ``--fetch-installer``; prints one result line on stdout."""
    try:
        source = installer_source(package_vars)
        if source == "mirror":
            print("mirror")
            return 0
        cfg = load_config(package_vars)
        if cfg is None or not out_dir or not Path(out_dir).is_dir():
            raise RegistrationError("--fetch-installer needs an existing directory")
        key_pin = str(package_vars.get("console_agent_signing_key_sha256") or "").strip()
        if key_pin and not re.fullmatch(r"[0-9a-fA-F]{64}", key_pin):
            raise RegistrationError("console_agent_signing_key_sha256 must be 64 hex characters")
        digest, name = fetch_installer(cfg, Path(out_dir), key_pin)
    except RegistrationError as exc:
        secrets = [
            str(package_vars.get(k) or "") for k in ("console_client_secret", "console_client_id")
        ]
        print(f"ERROR: Console agent installer: {redact(str(exc), secrets)}", file=sys.stderr)
        return 1
    print(f"console {digest} {name}")
    return 0


def _agent_cert_arg(argv: list[str]) -> str:
    """Return the value of --agent-cert from argv, or ''."""
    for i, arg in enumerate(argv):
        if arg == "--agent-cert" and i + 1 < len(argv):
            return argv[i + 1]
        if arg.startswith("--agent-cert="):
            return arg.split("=", 1)[1]
    return ""


def main(argv: list[str] | None = None) -> int:
    """Entry point; returns the process exit code."""
    args = sys.argv[1:] if argv is None else argv
    removing = "--remove" in args
    fetching = any(a == "--fetch-installer" or a.startswith("--fetch-installer=") for a in args)
    raw = os.environ.get("INFRAFOUNDRY_PACKAGE_VARS", "")
    if not raw:
        print("ERROR: INFRAFOUNDRY_PACKAGE_VARS is not set", file=sys.stderr)
        return 1
    if fetching:
        try:
            fetch_vars = json.loads(raw)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        return run_fetch_installer(fetch_vars, _flag_value(args, "--fetch-installer"))
    try:
        package_vars = json.loads(raw)
        cfg = load_config(package_vars)
    except (ValueError, RegistrationError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if cfg is None:
        action = "Deregistration" if removing else "Registration"
        print(f"  {action} skipped: console_client_id/secret/admin_email not set")
        return 0
    secrets = [cfg.client_secret, cfg.client_id]
    if removing:
        try:
            print(f"  {deregister(cfg)}")
        except RegistrationError as exc:
            print(
                f"ERROR: Console agent deregistration: {redact(str(exc), secrets)}", file=sys.stderr
            )
            return 1
        return 0
    try:
        pin = load_pin(_agent_cert_arg(args))
        result = register(cfg, pin)
    except RegistrationError as exc:
        print(f"ERROR: {redact(str(exc), secrets)}", file=sys.stderr)
        return 1
    print(f"  Console agent {result.replace('-', ' ')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
