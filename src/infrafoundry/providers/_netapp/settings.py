"""Product-neutral checks of ``provider_settings.<product>`` mappings (ADR-0042).

The NetApp providers share one shape of connection settings: ``host``, ``secret://``
``username`` and ``password``, one way to trust the server (``tls_fingerprint``,
``ca_bundle``, ``verify_ssl``), ``timeout`` and ``api_spec_dir``. The checks live here so
each sibling reports the same messages. Messages name keys, never values.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from infrafoundry.core.tls_pin import FINGERPRINT_HEX_LENGTH, normalize_fingerprint
from infrafoundry.secrets.resolver import is_secret_uri

DEFAULT_TIMEOUT = 30
MIN_TIMEOUT = 1
MAX_TIMEOUT = 600
DEFAULT_SPEC_DIR = "~/.infrafoundry/netapp/apis"
SPEC_FILE = "all.json"
REQUIRED_KEYS = ("host", "username", "password")
COMMON_KEYS = (
    *REQUIRED_KEYS,
    "tls_fingerprint",
    "ca_bundle",
    "verify_ssl",
    "timeout",
    "api_spec_dir",
)


def resolve_path(value: str, config_dir: Path | None) -> Path:
    """Expand ``~`` and anchor a relative path at the configuration directory."""
    path = Path(value).expanduser()
    if not path.is_absolute() and config_dir is not None:
        path = config_dir / path
    return path


def tls_problems(raw: dict[str, Any], where: str, *, subject: str = "cluster") -> list[str]:
    """Check the trust keys: one way to trust the server, and no contradictions.

    Args:
        raw: The raw settings mapping.
        where: Prefix of every message.
        subject: What the pin identifies in messages (``cluster``, ``server``).
    """
    problems: list[str] = []
    verify = raw.get("verify_ssl")
    if verify is not None and not isinstance(verify, bool):
        problems.append(f"{where}.verify_ssl must be true or false")
    bundle = raw.get("ca_bundle")
    if bundle is not None and (not isinstance(bundle, str) or not bundle.strip()):
        problems.append(f"{where}.ca_bundle must be a non-empty path")
        bundle = None
    pin = raw.get("tls_fingerprint")
    has_pin = pin not in (None, "")
    if has_pin and normalize_fingerprint(pin) is None:
        problems.append(
            f"{where}.tls_fingerprint must be a SHA-256 fingerprint "
            f"({FINGERPRINT_HEX_LENGTH} hex characters, ':' separators allowed)"
        )
    if bundle and verify is False:
        problems.append(f"{where}.ca_bundle cannot be combined with verify_ssl: false")
    if has_pin and (bundle or verify is True):
        problems.append(
            f"{where}.tls_fingerprint cannot be combined with ca_bundle or verify_ssl: true; "
            "choose the pin or chain validation"
        )
    if not has_pin and not bundle and verify is None:
        problems.append(
            f"{where} needs tls_fingerprint (the {subject}'s SHA-256 certificate pin), "
            "ca_bundle or verify_ssl: true, or, unsafely, verify_ssl: false"
        )
    return problems


def settings_problems(
    raw: dict[str, Any],
    *,
    where: str,
    require_secret_refs: bool = True,
    subject: str = "cluster",
    known: Sequence[str] = COMMON_KEYS,
) -> list[str]:
    """Return what is wrong with a raw settings mapping (empty when valid).

    The check is offline and looks at the unresolved mapping.

    Args:
        raw: The ``provider_settings.<product>`` mapping.
        where: Prefix of every message.
        require_secret_refs: Require ``username`` and ``password`` to be ``secret://``
            references (False for a mapping whose secrets are already resolved).
        subject: What the pin identifies in messages.
        known: Every key the mapping may hold.
    """
    problems: list[str] = []
    missing = [key for key in REQUIRED_KEYS if not raw.get(key)]
    if missing:
        problems.append(f"{where} is missing: " + ", ".join(missing))
    unknown = sorted(set(raw) - set(known))
    if unknown:
        problems.append(f"{where} has unknown key(s): " + ", ".join(unknown))
    host = raw.get("host")
    if host and (not isinstance(host, str) or "/" in host or " " in host.strip()):
        problems.append(f"{where}.host must be a host name or address, without a scheme or path")
    for key in ("username", "password"):
        value = raw.get(key)
        if require_secret_refs and value and not (isinstance(value, str) and is_secret_uri(value)):
            problems.append(f"{where}.{key} must be a secret:// reference")
    problems.extend(tls_problems(raw, where, subject=subject))
    if "timeout" in raw:
        value = raw["timeout"]
        if isinstance(value, bool) or not isinstance(value, int):
            problems.append(f"{where}.timeout must be an integer number of seconds")
        elif not MIN_TIMEOUT <= value <= MAX_TIMEOUT:
            problems.append(f"{where}.timeout must be within {MIN_TIMEOUT}-{MAX_TIMEOUT} seconds")
    spec_dir = raw.get("api_spec_dir")
    if spec_dir is not None and (not isinstance(spec_dir, str) or not spec_dir.strip()):
        problems.append(f"{where}.api_spec_dir must be a non-empty path")
    return problems
