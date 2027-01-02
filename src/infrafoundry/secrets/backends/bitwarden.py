"""Bitwarden / Vaultwarden secret backend, driven through the ``bw`` CLI.

Resolves ``secret://bitwarden/<item>/<field>`` read-only. ``<item>`` is an item ID (UUID) or an
exact item name (it may itself contain ``/``); ``<field>`` is ``username``, ``password``,
``notes``, ``uri``, ``totp``, ``private_key``, ``public_key``, ``fingerprint`` or the name of a
custom field. The split is on the last ``/``. The last three read an SSH Key item's ``sshKey``
object (``privateKey``, ``publicKey``, ``keyFingerprint``). On an item without ``sshKey`` they
fall back to a custom field of that name; on an SSH Key item a custom field of the same name is
an error, never a silent pick.

Design (ADR-0034):

* Each process keeps its own ``bw`` state in a private 0700 directory passed as
  ``BITWARDENCLI_APPDATA_DIR``. The operator's own ``bw`` login, server and ``BW_SESSION`` are
  never read, repointed or logged out. Inherited ``BW_*`` variables are stripped from every
  subprocess environment; each command receives only the variables it needs.
* One session per process (module-level registry). Backends built by different call sites share
  it; ``close_bitwarden_sessions()`` (also registered with ``atexit``) locks, logs out and removes
  the directory.
* The one piece of state that persists is the device identity (``global_applicationId_appId`` in
  ``data.json``), kept in a small ``0600`` file so the server sees one device across runs instead of
  a new-device email per run. It is seeded into each fresh ``data.json`` before ``login``. No token,
  key or API secret is persisted. See ``_seed_app_id``.
* Item lookups are cached per session, in memory only: each item is fetched once per process,
  a not-found answer is cached too, ``bw`` failures and ambiguous names are not, ``totp`` is
  fetched every time, and the cache is cleared at teardown. See ``_find_item``.
* Credentials reach ``bw`` only through the subprocess environment, never argv. They are
  ``secret://env/...`` or ``secret://sops/...`` URIs, so they cannot point into the vault.
* Exceptions carry at most the ``bw`` subcommand name, the item or field reference and a reason.
  Never stderr (a failed fetch makes ``bw`` print a stack trace), values or credentials.

``bw`` behaviour measured against an installed ``bw`` 2026.10.1 (offline):

* ``BITWARDENCLI_APPDATA_DIR=<dir>`` makes ``bw`` create and use ``<dir>/data.json``.
* ``bw status --nointeraction`` exits 0 and prints JSON, e.g.
  ``{"serverUrl":null,"lastSync":null,"status":"unauthenticated"}`` on a fresh directory.
* ``bw config server <url> --nointeraction`` exits 0; ``bw status`` then shows that ``serverUrl``.
* With an unreachable server every command prints a multi-line FetchError stack trace to stderr.
* ``bw list items --nointeraction`` while unauthenticated exits 1 (``You are not logged in.``).
* Flags that exist: ``unlock --passwordenv``, ``unlock --passwordfile``, ``unlock --raw``,
  ``login --apikey``, ``list --search``, ``--organizationid``, ``--collectionid``.
* ``bw list items`` with both ``--organizationid`` and ``--collectionid`` (with or without
  ``--search``) filters by organization only; ``--collectionid`` alone filters by collection.
  The backend therefore re-applies both scope filters to every listed item.
* The device identity is ``data.json`` key ``global_applicationId_appId``, written by the first
  command, and it survives ``bw logout``; the server keys its new-device notice on it.
* A live test against a self-hosted Vaultwarden confirmed ``login --apikey`` with
  ``BW_CLIENTID``/``BW_CLIENTSECRET``, ``unlock --passwordenv --raw``, ``sync``, the item JSON
  shape for logins and custom fields, ``list collections``, and exact-name filtering.

* A live test with ``bw`` 2025.12.1 against Vaultwarden returned an SSH Key item as ``type: 5``
  with an ``sshKey`` holding exactly ``privateKey``, ``publicKey`` and ``keyFingerprint``; the
  private key had no trailing newline.

Everything else relied on below is from bw documentation, unverified against an installed ``bw``
(the live test confirms or corrects it): ``login --apikey`` reading ``BW_CLIENTID`` and
``BW_CLIENTSECRET``; ``unlock --raw`` printing only the session key; ``bw sync``, ``bw lock``,
``bw logout``; ``--search`` being fuzzy (so names are re-filtered for an exact match); the item
JSON shape (``id``, ``name``, ``organizationId``, ``collectionIds``, ``login``, ``notes``,
``fields``); ``bw get totp <id>`` printing the current code; ``bw list organizations`` and
``bw list collections`` returning ``id``/``name`` arrays; ``Not found.`` on stderr for a missing
item.
"""

from __future__ import annotations

import atexit
import copy
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import subprocess  # nosec B404  # required for running the bitwarden CLI
import tempfile
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, NamedTuple

from infrafoundry.secrets.protocol import SecretBackendError, SecretNotFoundError

if TYPE_CHECKING:
    from infrafoundry.secrets.plugin_type import SecretBackendMetadata

logger = logging.getLogger(__name__)

_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_BW_TIMEOUT_SECONDS = 120
# Field names that read an SSH Key item's ``sshKey`` object, mapped to its keys.
_SSH_KEY_FIELDS = {
    "private_key": "privateKey",
    "public_key": "publicKey",
    "fingerprint": "keyFingerprint",
}
# Fields ``update_field`` refuses: structured (``totp``) or SSH-key material.
_UNSETTABLE_FIELDS = frozenset({"totp", *_SSH_KEY_FIELDS})
# Custom field types ``update_field`` may overwrite: text (0) and hidden (1). Linked and boolean
# fields are refused.
_SETTABLE_FIELD_TYPES = (0, 1)
# An unlock can exit 0 with no session key (#1609). A ``bw sync`` while still locked, then one
# more unlock, recovered it in a measured run, so an empty unlock is retried this many times.
_UNLOCK_RETRIES = 2
_UNLOCK_RETRY_DELAY = 2  # seconds
_KNOWN_VAULT_STATES = ("unauthenticated", "locked", "unlocked")
_sleep = time.sleep  # module-level so tests can replace it
_APP_ID_KEY = "global_applicationId_appId"
_APP_ID_MAX_BYTES = 128
_ALLOWED_CREDENTIAL_BACKENDS = ("env", "sops", "env_secrets")
_CREDENTIAL_SETTINGS = ("client_id", "client_secret", "master_password")
# Each setting defaults to the env var the bw CLI itself reads (BW_CLIENTID, ...).
_DEFAULT_CREDENTIAL_URIS = dict(
    zip(
        _CREDENTIAL_SETTINGS,
        (f"secret://env/bw_{name}" for name in ("clientid", "clientsecret", "password")),
        strict=True,
    )
)


class _BwError(Exception):
    """A ``bw`` call failed. Carries only the subcommand, exit code and a not-found flag."""

    def __init__(self, subcommand: str, code: int | None, not_found: bool) -> None:
        super().__init__(f"bw {subcommand} failed")
        self.subcommand = subcommand
        self.code = code
        self.not_found = not_found


def _clean_env() -> dict[str, str]:
    """Return ``os.environ`` without any inherited ``BW_*`` or app-data variables."""
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("BW_") and k != "BITWARDENCLI_APPDATA_DIR"
    }


def _default_device_id_file(server: str) -> str:
    """Return the per-server app-id file path under the InfraFoundry state home."""
    home = os.environ.get("INFRAFOUNDRY_STATE_HOME")
    base = Path(home) if home else Path.home() / ".infrafoundry"
    digest = hashlib.sha256(server.encode()).hexdigest()[:16]
    return str(base / "bw" / digest / "app-id")


def _ensure_private_dir(path: Path) -> None:
    """Create ``path`` as ``0700`` (umask-proof) and verify it."""
    os.makedirs(path, mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)
    if stat.S_IMODE(os.stat(path).st_mode) != 0o700:
        raise OSError("directory is not private (0700)")


def _read_stored_app_id(path: Path) -> tuple[str, str | None]:
    """Read the stored app id.

    Returns:
        ``("missing", None)`` when no file exists, ``("invalid", None)`` when it is a symlink,
        group/world-writable, owned by another user or not a UUID, else ``("ok", app_id)``.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return "missing", None
    except OSError:
        return "invalid", None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            return "invalid", None
        raw = os.read(fd, _APP_ID_MAX_BYTES + 1)
    finally:
        os.close(fd)
    if len(raw) > _APP_ID_MAX_BYTES:
        return "invalid", None
    value = raw.decode("utf-8").strip()  # UnicodeDecodeError is a ValueError, caught by callers
    return ("ok", value) if _UUID_RE.match(value) else ("invalid", None)


def _write_data_json(data_path: Path, data: dict[str, Any]) -> None:
    """Replace ``data.json`` atomically, keeping mode ``0600``."""
    fd, tmp_name = tempfile.mkstemp(prefix=".data-", dir=data_path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, data_path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _create_app_id_file(path: Path, app_id: str, *, private_parents: bool) -> bool:
    """Create the app-id file exclusively (``0600``). Returns False if it already exists."""
    if private_parents:
        _ensure_private_dir(path.parent.parent)
        _ensure_private_dir(path.parent)
    else:
        os.makedirs(path.parent, mode=0o700, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(app_id + "\n")
    return True


def _seed_app_id(app_dir: str, device_file: str | None, server: str) -> None:
    """Make ``bw`` present the same device identity on every run.

    Called after ``bw config server`` has created ``data.json`` and before ``login``. When the
    app-id file holds a valid id it is written into ``data.json``; when the file is missing, the id
    ``bw`` just generated is saved there (created exclusively, so a concurrent run's id wins). Any
    problem falls back to ``bw``'s own id with a fixed debug message. Never logs the id, the file
    contents or a path derived from settings.
    """
    private_parents = device_file is None
    path = Path(device_file if device_file is not None else _default_device_id_file(server))
    data_path = Path(app_dir) / "data.json"
    try:
        loaded = json.loads(data_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict) or _APP_ID_KEY not in loaded:
            logger.debug("bw data.json has no device id; using bw's own")
            return
        status, stored = _read_stored_app_id(path)
        if status == "invalid":
            logger.debug("stored bw device id is unusable; using bw's own")
            return
        if status == "missing":
            generated = loaded[_APP_ID_KEY]
            if not isinstance(generated, str) or not _UUID_RE.match(generated):
                logger.debug("bw generated no usable device id; not persisting one")
                return
            if _create_app_id_file(path, generated, private_parents=private_parents):
                return
            status, stored = _read_stored_app_id(path)
            if status != "ok":
                logger.debug("stored bw device id is unusable; using bw's own")
                return
        if stored is not None and loaded[_APP_ID_KEY] != stored:
            loaded[_APP_ID_KEY] = stored
            _write_data_json(data_path, loaded)
    # JSONDecodeError and UnicodeDecodeError are ValueError subclasses.
    except OSError, ValueError:
        logger.debug("could not persist or seed the bw device id; using bw's own")


class _BitwardenSession:
    """One logged-in, unlocked ``bw`` state in a private directory, shared per process."""

    def __init__(
        self,
        server: str,
        organization: str | None,
        collection: str | None,
        credentials: dict[str, str],
        device_id_file: str | None = None,
    ) -> None:
        self.server = server.rstrip("/")
        self._device_id_file = device_id_file
        self.organization = organization
        self.collection = collection
        self._credentials = credentials
        self.app_dir: str | None = None
        self.session_key: str | None = None
        self.ready = False
        self._organization_id: str | None = None
        self._collection_id: str | None = None
        # Item reference -> scope-filtered item dict, or the message of a cached not-found.
        self.item_cache: dict[str, dict[str, Any] | str] = {}
        self.lock = threading.RLock()

    # -- process plumbing -------------------------------------------------------------------

    def run(
        self,
        args: list[str],
        extra_env: dict[str, str] | None = None,
        *,
        stdin: str | None = None,
    ) -> str:
        """Run ``bw <args> --nointeraction`` against the private state, returning stdout.

        ``stdin`` carries item values to ``bw encode`` / ``create`` / ``edit``; it never reaches
        argv, logs or exception text.

        Raises:
            SecretBackendError: ``bw`` is missing, timed out, or could not be started.
            _BwError: ``bw`` exited non-zero.
        """
        bw_path = shutil.which("bw")
        if bw_path is None:
            raise SecretBackendError("Bitwarden CLI (bw) not found on PATH")
        subcommand = args[0] if args else ""
        env = _clean_env()
        if self.app_dir is not None:
            env["BITWARDENCLI_APPDATA_DIR"] = self.app_dir
        if self.session_key and "BW_SESSION" not in (extra_env or {}):
            env["BW_SESSION"] = self.session_key
        env.update(extra_env or {})
        try:
            result = subprocess.run(  # fixed bw argv, no shell
                [bw_path, *args, "--nointeraction"],
                capture_output=True,
                text=True,
                check=False,
                env=env,
                input=stdin,
                timeout=_BW_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            raise SecretBackendError(f"bw {subcommand} timed out") from exc
        except OSError as exc:
            raise SecretBackendError(f"bw {subcommand} could not be started") from exc
        if result.returncode != 0:
            stderr = result.stderr or ""
            # stderr is never logged: it can carry item values the backend cannot know to redact.
            logger.debug("bw %s exited %s", subcommand, result.returncode)
            lines = [ln.strip().lower().rstrip(".") for ln in stderr.splitlines()]
            raise _BwError(subcommand, result.returncode, "not found" in lines)
        return result.stdout

    def run_json(self, args: list[str]) -> Any:
        """Run ``bw`` and parse stdout as JSON."""
        out = self.run(args)
        try:
            return json.loads(out)
        except json.JSONDecodeError as exc:
            raise SecretBackendError(f"bw {args[0]} returned output that is not JSON") from exc

    # -- lifecycle --------------------------------------------------------------------------

    def ensure_ready(self) -> None:
        """Configure the server, log in, unlock and sync, once."""
        with self.lock:
            if self.ready:
                return
            try:
                self._setup()
            except _BwError as exc:
                self.teardown()
                raise SecretBackendError(f"bw {exc.subcommand} failed (exit {exc.code})") from None
            except Exception:
                self.teardown()
                raise
            self.ready = True

    def _setup(self) -> None:
        app_dir = tempfile.mkdtemp(prefix="infrafoundry-bw-")
        os.chmod(app_dir, 0o700)
        if stat.S_IMODE(os.stat(app_dir).st_mode) != 0o700:
            raise SecretBackendError("bw state directory is not private (0700)")
        self.app_dir = app_dir

        self.run(["config", "server", self.server])
        _seed_app_id(app_dir, self._device_id_file, self.server)
        status = self.run_json(["status"])
        if not isinstance(status, dict):
            raise SecretBackendError("bw status returned an unexpected shape")
        reported = str(status.get("serverUrl") or "").rstrip("/")
        if reported != self.server:
            raise SecretBackendError("bw did not apply the configured server URL")
        state = status.get("status")

        if state == "unauthenticated":
            self.run(
                ["login", "--apikey"],
                {
                    "BW_CLIENTID": self._credentials["client_id"],
                    "BW_CLIENTSECRET": self._credentials["client_secret"],
                },
            )
            state = "locked"
        if state != "unlocked":
            self.session_key = self._unlock()
        self.run(["sync"])

    def _unlock(self) -> str:
        """Unlock and return the session key, retrying an empty result after a sync.

        An empty ``bw unlock --raw`` (exit 0, no output) leaves the vault locked. Each retry
        pauses, runs ``bw sync`` (still without a session key) and unlocks again. Login is never
        repeated. Stderr content is never read.

        Raises:
            SecretBackendError: Every attempt was empty, or a retry sync timed out.
            _BwError: ``bw unlock`` exited non-zero.
        """
        attempts = 1 + _UNLOCK_RETRIES
        sync_codes: list[int] = []
        for attempt in range(attempts):
            key = self.run(
                ["unlock", "--passwordenv", "BW_PASSWORD", "--raw"],
                {"BW_PASSWORD": self._credentials["master_password"]},
            ).strip()
            if key:
                return key
            if attempt == attempts - 1:
                break
            _sleep(_UNLOCK_RETRY_DELAY)
            try:
                self.run(["sync"])
            except _BwError as exc:
                sync_codes.append(exc.code if exc.code is not None else -1)
        message = (
            f"bw unlock returned no session key after {attempts} attempts "
            f"(vault state: {self._vault_state()})"
        )
        if sync_codes:
            message += f"; retry sync exit codes: {', '.join(str(c) for c in sync_codes)}"
        raise SecretBackendError(message + "; check the master password if this persists")

    def _vault_state(self) -> str:
        """Return the vault state from ``bw status`` for an error message, else ``unknown``."""
        try:
            status = self.run_json(["status"])
        except _BwError, SecretBackendError:
            return "unknown"
        state = status.get("status") if isinstance(status, dict) else None
        return state if isinstance(state, str) and state in _KNOWN_VAULT_STATES else "unknown"

    def teardown(self) -> None:
        """Lock, log out and remove the private directory. Never raises."""
        with self.lock:
            self.item_cache.clear()
            if self.app_dir is None:
                return
            for sub in ("lock", "logout"):
                try:
                    self.run([sub])
                except (_BwError, SecretBackendError) as exc:
                    logger.debug("bw %s during teardown failed: %s", sub, type(exc).__name__)
            shutil.rmtree(self.app_dir, ignore_errors=True)
            self.app_dir = None
            self.session_key = None
            self.ready = False

    # -- scope ------------------------------------------------------------------------------

    def _resolve_named(self, label: str, value: str, args: list[str]) -> str:
        if _UUID_RE.match(value):
            return value
        try:
            rows = self.run_json(args)
        except _BwError as exc:
            raise SecretBackendError(f"bw {exc.subcommand} failed (exit {exc.code})") from None
        matches = [
            r["id"]
            for r in (rows if isinstance(rows, list) else [])
            if isinstance(r, dict) and r.get("name") == value and r.get("id")
        ]
        if len(matches) != 1:
            raise SecretBackendError(
                f"bitwarden {label} '{value}' matched {len(matches)} entries, expected exactly 1"
            )
        return str(matches[0])

    def scope_ids(self) -> tuple[str | None, str | None]:
        """Return the (organization id, collection id) the backend is scoped to."""
        if self.organization and self._organization_id is None:
            self._organization_id = self._resolve_named(
                "organization", self.organization, ["list", "organizations"]
            )
        if self.collection and self._collection_id is None:
            args = ["list", "collections"]
            if self._organization_id:
                args += ["--organizationid", self._organization_id]
            self._collection_id = self._resolve_named("collection", self.collection, args)
        return self._organization_id, self._collection_id


_SESSIONS: dict[tuple[str, str | None, str | None, str], _BitwardenSession] = {}
_REGISTRY_LOCK = threading.RLock()
_ATEXIT_REGISTERED = False


def close_bitwarden_sessions() -> None:
    """Lock, log out and clean up every ``bw`` session this process opened."""
    with _REGISTRY_LOCK:
        sessions = list(_SESSIONS.values())
        _SESSIONS.clear()
    for session in sessions:
        session.teardown()


def _get_session(
    key: tuple[str, str | None, str | None, str],
    credentials: dict[str, str],
    device_id_file: str | None = None,
) -> _BitwardenSession:
    global _ATEXIT_REGISTERED
    with _REGISTRY_LOCK:
        session = _SESSIONS.get(key)
        if session is None:
            session = _BitwardenSession(key[0], key[1], key[2], credentials, device_id_file)
            _SESSIONS[key] = session
        if not _ATEXIT_REGISTERED:
            atexit.register(close_bitwarden_sessions)
            _ATEXIT_REGISTERED = True
    try:
        session.ensure_ready()
    except Exception:
        with _REGISTRY_LOCK:
            if _SESSIONS.get(key) is session:
                del _SESSIONS[key]
        raise
    return session


class FieldState(NamedTuple):
    """Whether an item and one of its fields exist (never the value)."""

    item_exists: bool
    field_exists: bool


def _split_key(key: str) -> tuple[str, str]:
    """Split ``<item>/<field>`` on the last ``/``, with the same checks as ``get_secret``."""
    if "/" not in key:
        raise SecretBackendError(
            "bitwarden secret key must be <item>/<field> (e.g. secret://bitwarden/name/password)"
        )
    name, field = key.rsplit("/", 1)
    if not name or not field:
        raise SecretBackendError("bitwarden secret key must be <item>/<field>")
    return name, field


class BitwardenSecretBackend:
    """Secret backend over the ``bw`` CLI: ``secret://`` reads, plus item writes for stores.

    ``secret://`` resolution stays read-only (``register()`` reports ``read_only``); the write
    methods (``write_item``, ``set_secret``) serve the generated-secret store (ADR-0051).
    ``update_field`` and ``describe_field`` are the second writer, for ``secrets set``: they
    change one field of an item, and create a missing item (a login) only when asked to.

    Args:
        config: Keys ``server`` (https URL), optional ``organization`` and ``collection``
            (UUID or exact name), ``client_id`` / ``client_secret`` / ``master_password``
            (``secret://env/...`` or ``secret://sops/...`` URIs) and ``env_secrets``
            (the decrypted secrets dict backing ``secret://sops/...``), and optional
            ``device_id_file`` (absolute path of the persisted ``bw`` device id; ``~`` expands).

    Raises:
        SecretBackendError: On a bad config or an unresolvable credential.
    """

    supports_write: ClassVar[bool] = True
    supports_create: ClassVar[bool] = True

    def __init__(self, config: dict[str, Any]) -> None:
        """Validate the config and resolve the bootstrap credentials (no ``bw`` call)."""
        server = config.get("server")
        if not isinstance(server, str) or not server.startswith("https://"):
            raise SecretBackendError("bitwarden backend requires an https:// 'server'")
        self._server = server
        self._organization: str | None = config.get("organization") or None
        self._collection: str | None = config.get("collection") or None
        self._device_id_file = self._resolve_device_id_file(config.get("device_id_file"))
        self._credentials = self._resolve_credentials(config)
        self._key = (
            server.rstrip("/"),
            self._organization,
            self._collection,
            hashlib.sha256(self._credentials["client_id"].encode()).hexdigest(),
        )

    @staticmethod
    def _resolve_device_id_file(value: Any) -> str | None:
        if value is None or value == "":
            return None
        if not isinstance(value, str):
            raise SecretBackendError("bitwarden 'device_id_file' must be a path string")
        expanded = os.path.expanduser(value)
        if not os.path.isabs(expanded):
            raise SecretBackendError("bitwarden 'device_id_file' must be an absolute path")
        return expanded

    @staticmethod
    def _resolve_credentials(config: dict[str, Any]) -> dict[str, str]:
        from infrafoundry.secrets.resolver import SecretResolutionError, SecretResolver

        resolver = SecretResolver()
        resolver.configure_backend("env", {"prefix": ""})
        for name in ("sops", "env_secrets"):
            resolver.configure_backend(name, {"secrets": config.get("env_secrets") or {}})
        out: dict[str, str] = {}
        try:
            for setting in _CREDENTIAL_SETTINGS:
                uri = config.get(setting) or _DEFAULT_CREDENTIAL_URIS[setting]
                try:
                    backend_name, _ = resolver.parse_secret_uri(str(uri))
                except SecretResolutionError:
                    raise SecretBackendError(
                        f"bitwarden '{setting}' must be a secret:// URI"
                    ) from None
                if backend_name not in _ALLOWED_CREDENTIAL_BACKENDS:
                    raise SecretBackendError(
                        f"bitwarden '{setting}' must use the env or env_secrets backend "
                        "(secret://sops/ included)"
                    )
                try:
                    value = resolver.resolve(str(uri))
                except SecretResolutionError:
                    raise SecretBackendError(
                        f"bitwarden '{setting}' could not be resolved from {uri}"
                    ) from None
                if not value:
                    raise SecretBackendError(f"bitwarden '{setting}' resolved to an empty value")
                out[setting] = value
        finally:
            resolver.close()
        return out

    def _session(self) -> _BitwardenSession:
        return _get_session(self._key, self._credentials, self._device_id_file)

    # -- lookup -----------------------------------------------------------------------------

    def _find_item(self, session: _BitwardenSession, name: str) -> dict[str, Any]:
        """Return the item for ``name``, fetching it once per session.

        Found items and not-found answers are cached on the session; ambiguity and ``bw``
        failures are not, so the next lookup retries them.
        """
        with session.lock:
            cached = session.item_cache.get(name)
            if isinstance(cached, dict):
                return cached
            if isinstance(cached, str):
                raise SecretNotFoundError(cached)
            try:
                item = self._fetch_item(session, name)
            except SecretNotFoundError as exc:
                session.item_cache[name] = str(exc)
                raise
            session.item_cache[name] = item
            return item

    def _fetch_item(self, session: _BitwardenSession, name: str) -> dict[str, Any]:
        org_id, col_id = session.scope_ids()
        if _UUID_RE.match(name):
            try:
                item = session.run_json(["get", "item", name])
            except _BwError as exc:
                if exc.not_found:
                    raise SecretNotFoundError(f"Bitwarden item '{name}' not found") from None
                raise SecretBackendError(f"bw get failed (exit {exc.code})") from None
            if not isinstance(item, dict):
                raise SecretBackendError("bw get returned an unexpected shape")
            if org_id and item.get("organizationId") != org_id:
                raise SecretNotFoundError(f"Bitwarden item '{name}' not found in scope")
            if col_id and col_id not in (item.get("collectionIds") or []):
                raise SecretNotFoundError(f"Bitwarden item '{name}' not found in scope")
            return item
        items = self._list_items(session, name)
        matches = [i for i in items if i.get("name") == name]
        if not matches:
            raise SecretNotFoundError(f"Bitwarden item '{name}' not found")
        if len(matches) > 1:
            raise SecretBackendError(
                f"Bitwarden item '{name}' is ambiguous ({len(matches)} items share that name)"
            )
        return matches[0]

    @staticmethod
    def _list_items(session: _BitwardenSession, search: str | None) -> list[dict[str, Any]]:
        org_id, col_id = session.scope_ids()
        args = ["list", "items"]
        if search is not None:
            args += ["--search", search]
        if org_id:
            args += ["--organizationid", org_id]
        if col_id:
            args += ["--collectionid", col_id]
        try:
            rows = session.run_json(args)
        except _BwError as exc:
            raise SecretBackendError(f"bw list failed (exit {exc.code})") from None
        if not isinstance(rows, list):
            raise SecretBackendError("bw list returned an unexpected shape")
        # bw ignores --collectionid when --organizationid is also given, so the scope is
        # re-applied here rather than trusted to the flags.
        return [
            r
            for r in rows
            if isinstance(r, dict)
            and (not org_id or r.get("organizationId") == org_id)
            and (not col_id or col_id in (r.get("collectionIds") or []))
        ]

    def get_secret(self, key: str) -> str:
        """Return one field of one vault item.

        Args:
            key: ``<item>/<field>``; split on the last ``/``.

        Raises:
            SecretNotFoundError: Item, field or value is missing.
            SecretBackendError: Ambiguous name, bw failure, or a bad key.
        """
        if "/" not in key:
            raise SecretBackendError(
                "bitwarden secret key must be <item>/<field> (e.g. secret://bitwarden/name/password)"
            )
        name, field = key.rsplit("/", 1)
        if not name or not field:
            raise SecretBackendError("bitwarden secret key must be <item>/<field>")
        session = self._session()
        try:
            item = self._find_item(session, name)
            value = self._extract(session, item, name, field)
        except _BwError as exc:
            raise SecretBackendError(f"bw {exc.subcommand} failed (exit {exc.code})") from None
        if value is None or value == "":
            raise SecretNotFoundError(f"Bitwarden item '{name}' has no value for field '{field}'")
        return value

    @staticmethod
    def _extract(
        session: _BitwardenSession, item: dict[str, Any], name: str, field: str
    ) -> str | None:
        login = item.get("login") or {}
        if field == "username":
            return _as_str(login.get("username"))
        if field == "password":
            return _as_str(login.get("password"))
        if field == "notes":
            return _as_str(item.get("notes"))
        if field == "uri":
            uris = login.get("uris") or []
            return _as_str(uris[0].get("uri")) if uris and isinstance(uris[0], dict) else None
        if field == "totp":
            try:
                return session.run(["get", "totp", str(item.get("id"))]).strip()
            except _BwError as exc:
                raise SecretNotFoundError(
                    f"Bitwarden item '{name}' has no totp (bw get failed, exit {exc.code})"
                ) from None
        matches = [
            f for f in (item.get("fields") or []) if isinstance(f, dict) and f.get("name") == field
        ]
        ssh = item.get("sshKey")
        if field in _SSH_KEY_FIELDS and isinstance(ssh, dict):
            if matches:
                raise SecretBackendError(
                    f"Bitwarden item '{name}' is an SSH key item and also has a custom field "
                    f"named '{field}'"
                )
            return _as_str(ssh.get(_SSH_KEY_FIELDS[field]))
        if not matches and field in _SSH_KEY_FIELDS:
            raise SecretNotFoundError(
                f"Bitwarden item '{name}' is not an SSH key item and has no field '{field}'"
            )
        if not matches:
            raise SecretNotFoundError(f"Bitwarden item '{name}' has no field '{field}'")
        if len(matches) > 1:
            raise SecretBackendError(
                f"Bitwarden item '{name}' has {len(matches)} custom fields named '{field}'"
            )
        return _as_str(matches[0].get("value"))

    def read_items(self, prefix: str) -> dict[str, dict[str, str | None]]:
        """Return every in-scope item whose exact name starts with ``prefix``.

        Returns:
            Item name -> field name -> value. Custom fields only; a duplicated field keeps the
            last value.

        Raises:
            SecretBackendError: ``bw`` failed, or two items share a name.
        """
        session = self._session()
        with session.lock:
            rows = self._list_items(session, prefix)
        out: dict[str, dict[str, str | None]] = {}
        for row in rows:
            name = row.get("name")
            if not isinstance(name, str) or not name.startswith(prefix):
                continue
            if name in out:
                raise SecretBackendError(
                    f"Bitwarden item '{name}' is ambiguous (more than one item shares that name)"
                )
            out[name] = _custom_fields(row)
        return out

    def write_item(
        self,
        name: str,
        fields: dict[str, str],
        *,
        hidden: tuple[str, ...] = (),
        notes: str | None = None,
    ) -> None:
        """Create or replace the secure-note item ``name`` with exactly ``fields``.

        Values travel only on stdin (``bw encode`` then ``bw create item`` / ``bw edit item``).
        The item is re-read afterwards and compared field by field.

        Args:
            name: Exact item name.
            fields: Custom fields to store.
            hidden: Names of the fields stored as hidden (type 1).
            notes: Item notes; kept as-is on an existing item when ``None``.

        Raises:
            SecretBackendError: ``bw`` failed or the read-back differs (field names only).
        """
        session = self._session()
        with session.lock:
            try:
                self._write_item(session, name, fields, hidden, notes)
            except _BwError as exc:
                raise SecretBackendError(f"bw {exc.subcommand} failed (exit {exc.code})") from None
            session.item_cache.clear()
            try:
                stored = self._fetch_item(session, name)
            except SecretNotFoundError:
                raise SecretBackendError(
                    f"Bitwarden item '{name}' was not found after writing it"
                ) from None
            actual = _custom_fields(stored)
            bad = sorted(k for k in fields if (actual.get(k) or "") != fields[k])
            bad += sorted(k for k in actual if k not in fields)
            if bad:
                raise SecretBackendError(
                    f"Bitwarden item '{name}' differs after writing in fields: {', '.join(bad)}"
                )

    def _write_item(
        self,
        session: _BitwardenSession,
        name: str,
        fields: dict[str, str],
        hidden: tuple[str, ...],
        notes: str | None,
    ) -> None:
        org_id, col_id = session.scope_ids()
        session.item_cache.clear()
        try:
            existing: dict[str, Any] | None = self._fetch_item(session, name)
        except SecretNotFoundError:
            existing = None
        field_rows = [
            {"name": k, "value": v, "type": 1 if k in hidden else 0} for k, v in fields.items()
        ]
        if existing is not None:
            item_id = str(existing.get("id"))
            current = session.run_json(["get", "item", item_id])
            if not isinstance(current, dict):
                raise SecretBackendError("bw get returned an unexpected shape")
            current["fields"] = field_rows
            if notes is not None:
                current["notes"] = notes
            encoded = session.run(["encode"], stdin=json.dumps(current)).strip()
            session.run(["edit", "item", item_id], stdin=encoded)
            return
        payload: dict[str, Any] = {
            "organizationId": org_id,
            "collectionIds": [col_id] if col_id else None,
            "folderId": None,
            "type": 2,
            "name": name,
            "notes": notes,
            "favorite": False,
            "fields": field_rows,
            "secureNote": {"type": 0},
        }
        encoded = session.run(["encode"], stdin=json.dumps(payload)).strip()
        session.run(["create", "item"], stdin=encoded)

    def set_secret(self, key: str, value: str) -> None:
        """Set one hidden custom field, ``<item>/<field>``, merging into the item's fields.

        Raises:
            SecretBackendError: A bad key, or ``bw`` failed.
        """
        if "/" not in key:
            raise SecretBackendError("bitwarden secret key must be <item>/<field>")
        name, field = key.rsplit("/", 1)
        if not name or not field:
            raise SecretBackendError("bitwarden secret key must be <item>/<field>")
        session = self._session()
        with session.lock:
            session.item_cache.clear()
            try:
                existing = self._fetch_item(session, name)
            except SecretNotFoundError:
                existing = {}
        current = _custom_fields(existing)
        merged = {k: v for k, v in current.items() if v is not None}
        merged[field] = value
        hidden = {
            str(f["name"])
            for f in (existing.get("fields") or [])
            if isinstance(f, dict) and f.get("type") == 1 and f.get("name") is not None
        }
        self.write_item(name, merged, hidden=tuple(sorted(hidden | {field})))

    def update_field(self, key: str, value: str, *, create: bool = False) -> bool:
        """Set one field of an item, ``<item>/<field>``; create the item only when ``create``.

        ``username`` and ``password`` need a login; ``notes`` is the item notes; any other name is
        a custom field (kept as text or hidden if it exists, added hidden otherwise). ``uri``
        needs a login and replaces the first login URI (keeping its match setting), or adds one
        when there is none. ``totp`` and the SSH-key fields are refused. The value travels only
        on stdin.

        With ``create``, a missing item is created as a login holding just this field, in the
        configured organization and collection. An existing item is edited as without it.

        Returns:
            ``True`` when the item was created.

        Raises:
            SecretNotFoundError: The item does not exist and ``create`` is not set.
            SecretBackendError: A bad key, a refused field, an ambiguous item or field, an item
                that cannot be created, or ``bw`` failed.
        """
        name, field = _split_key(key)
        _refuse_unsettable(name, field)
        session = self._session()
        with session.lock:
            session.item_cache.clear()
            try:
                try:
                    found: dict[str, Any] | None = self._fetch_item(session, name)
                except SecretNotFoundError:
                    if not create:
                        raise
                    found = None
                if found is None:
                    self._refuse_uncreatable(name)
                    org_id, col_id = session.scope_ids()
                    payload = self._new_login(name, org_id, col_id)
                    self._apply_field(payload, name, field, value)
                    encoded = session.run(["encode"], stdin=json.dumps(payload)).strip()
                    session.run(["create", "item"], stdin=encoded)
                    return True
                item_id = str(found.get("id"))
                current = session.run_json(["get", "item", item_id])
                if not isinstance(current, dict):
                    raise SecretBackendError("bw get returned an unexpected shape")
                self._apply_field(current, name, field, value)
                encoded = session.run(["encode"], stdin=json.dumps(current)).strip()
                session.run(["edit", "item", item_id], stdin=encoded)
                return False
            except _BwError as exc:
                raise SecretBackendError(f"bw {exc.subcommand} failed (exit {exc.code})") from None
            finally:
                session.item_cache.clear()

    def _refuse_uncreatable(self, name: str) -> None:
        """Refuse a missing item that could not be read back after creating it."""
        if _UUID_RE.match(name):
            raise SecretBackendError(
                f"Bitwarden item '{name}' does not exist and is named by UUID; "
                "only an item named by its name can be created"
            )
        if self._organization and not self._collection:
            raise SecretBackendError(
                f"Bitwarden item '{name}' cannot be created: an 'organization' is configured, "
                "so a 'collection' is required"
            )
        if self._collection and not self._organization:
            raise SecretBackendError(
                f"Bitwarden item '{name}' cannot be created: a 'collection' belongs to an "
                "organization, so 'organization' is required"
            )

    @staticmethod
    def _new_login(name: str, org_id: str | None, col_id: str | None) -> dict[str, Any]:
        login: dict[str, Any] = dict.fromkeys(("username", "password", "totp"))
        login["uris"] = []
        return {
            "organizationId": org_id,
            "collectionIds": [col_id] if col_id else None,
            "folderId": None,
            "type": 1,
            "name": name,
            "notes": None,
            "favorite": False,
            "fields": [],
            "login": login,
        }

    @staticmethod
    def _apply_field(current: dict[str, Any], name: str, field: str, value: str) -> None:
        if field in ("username", "password", "uri"):
            login = current.get("login")
            if not isinstance(login, dict):
                raise SecretBackendError(
                    f"Bitwarden item '{name}' has no login; '{field}' cannot be set"
                )
            if field == "uri":
                uris = login.get("uris")
                if isinstance(uris, list) and uris and isinstance(uris[0], dict):
                    uris[0]["uri"] = value
                else:
                    login["uris"] = [
                        {"uri": value, "match": None},
                        *(uris[1:] if isinstance(uris, list) else []),
                    ]
            else:
                login[field] = value
            return
        if field == "notes":
            current["notes"] = value
            return
        fields = current.get("fields")
        rows = fields if isinstance(fields, list) else []
        matches = [f for f in rows if isinstance(f, dict) and f.get("name") == field]
        if len(matches) > 1:
            raise SecretBackendError(
                f"Bitwarden item '{name}' has {len(matches)} custom fields named '{field}'"
            )
        if matches:
            if matches[0].get("type", 0) not in _SETTABLE_FIELD_TYPES:
                raise SecretBackendError(
                    f"custom field '{field}' of Bitwarden item '{name}' is not a text or "
                    "hidden field and cannot be set"
                )
            matches[0]["value"] = value
            return
        current["fields"] = [*rows, {"name": field, "value": value, "type": 1}]

    def describe_field(self, key: str, *, create: bool = False) -> FieldState:
        """Report whether the item and the field exist, without reading any value.

        A missing item is reported, not raised. Any other case ``update_field`` would refuse (no
        login, an ambiguous or non-text custom field, or with ``create`` an item that cannot be
        created) raises here too.

        Raises:
            SecretBackendError: A bad key, a refused field, an ambiguous item, an item that cannot
                be created, or ``bw`` failed.
        """
        name, field = _split_key(key)
        _refuse_unsettable(name, field)
        session = self._session()
        with session.lock:
            session.item_cache.clear()
            try:
                item = self._fetch_item(session, name)
            except SecretNotFoundError:
                if create:
                    self._refuse_uncreatable(name)
                return FieldState(item_exists=False, field_exists=False)
            except _BwError as exc:
                raise SecretBackendError(f"bw {exc.subcommand} failed (exit {exc.code})") from None
        self._apply_field(copy.deepcopy(item), name, field, "")  # same refusals, nothing written
        if field in ("username", "password"):
            login = item.get("login")
            exists = isinstance(login, dict) and login.get(field) is not None
        elif field == "uri":
            login = item.get("login")
            uris = login.get("uris") if isinstance(login, dict) else None
            first = uris[0] if isinstance(uris, list) and uris else None
            exists = isinstance(first, dict) and first.get("uri") is not None
        elif field == "notes":
            exists = bool(item.get("notes"))
        else:
            exists = field in _custom_fields(item)
        return FieldState(item_exists=True, field_exists=exists)

    def list_secrets(self, prefix: str = "") -> list[str]:
        """List exact item names in scope (never values), optionally by name prefix."""
        session = self._session()
        names = sorted({str(i["name"]) for i in self._list_items(session, None) if i.get("name")})
        return [n for n in names if n.startswith(prefix)] if prefix else names

    def health_check(self) -> bool:
        """Return True when a session can be established."""
        try:
            self._session()
        except SecretBackendError:
            return False
        return True

    def close(self) -> None:
        """No-op: the session is shared per process and closed at exit."""


def bootstrap_credentials_problem(config: dict[str, Any]) -> str | None:
    """Tell why the bitwarden bootstrap credentials cannot be read, or ``None`` if they can.

    Resolves the three credential URIs from the environment and the decrypted secrets, and
    never calls ``bw``, so it contacts no vault and prompts for nothing.

    Args:
        config: The backend config from ``bitwarden_backend_config``.

    Returns:
        The error text (it names the setting and URI, never a value), or ``None``.
    """
    try:
        BitwardenSecretBackend._resolve_credentials(config)
    except SecretBackendError as exc:
        return str(exc)
    return None


def _refuse_unsettable(name: str, field: str) -> None:
    if field in _UNSETTABLE_FIELDS:
        raise SecretBackendError(f"field '{field}' of Bitwarden item '{name}' cannot be set")


def _as_str(value: Any) -> str | None:
    return None if value is None else str(value)


def _custom_fields(item: dict[str, Any]) -> dict[str, str | None]:
    """Return an item's custom fields as name -> value."""
    return {
        str(f["name"]): _as_str(f.get("value"))
        for f in (item.get("fields") or [])
        if isinstance(f, dict) and f.get("name") is not None
    }


def register() -> SecretBackendMetadata:
    """Register the bitwarden secret backend.

    Returns:
        ``SecretBackendMetadata`` for the bitwarden backend.
    """
    from infrafoundry.secrets.plugin_type import SecretBackendMetadata

    return SecretBackendMetadata(
        name="bitwarden",
        version="1.0.0",
        description="Read secrets from a Bitwarden or Vaultwarden vault through the bw CLI",
        backend_class=BitwardenSecretBackend,
        read_only=True,
        author="InfraFoundry Team",
        url="https://github.com/infrascloudy/infrafoundry",
    )
