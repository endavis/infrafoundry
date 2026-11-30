"""Install an ACME certificate on OpenMediaVault through its JSON-RPC API (#1729).

Order: log in, list the certificate objects this module installed earlier (those whose
``comment`` is :data:`COMMENT`), create a new one, point the web UI at it, deploy the pending
configuration, check what the NAS now serves and that the validating client can log in, then
delete the previous marked objects and deploy again. Every install is a new object because
OpenMediaVault restarts nginx only when the site file changes, and that file names the
certificate by uuid. The private key travels only in the JSON body of
``CertificateMgmt.set`` over the cookie session and is scrubbed from every message. There is
no automatic rollback once the configuration is applied: the failure message names the object
and the previous web UI settings.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from infrafoundry.core.certs.install import (
    CertificateTarget,
    TargetEndpoint,
    served_chain_validates,
    verify_served,
)
from infrafoundry.core.certs.keys import describe
from infrafoundry.core.certs.models import CertificateError, CertificateInstallError
from infrafoundry.core.exceptions import InfraFoundryError

from ..client import OmvClient, OmvConnectionError, OmvRpc
from ..settings import OmvSettings

logger = logging.getLogger(__name__)

__all__ = ["COMMENT", "NEW_OBJECT_UUID", "OmvCertificateInstaller", "served_chain_validates"]

COMMENT = "infrafoundry-acme"
"""Marker in the ``comment`` of the certificate object this module owns."""

NEW_OBJECT_UUID = "fa4b1c66-ef79-11e5-87a0-0002b3a176b4"
"""OpenMediaVault's ``OMV_CONFIGOBJECT_NEW_UUID``: a ``CertificateMgmt.set`` with it creates."""

_PEM_RE = re.compile(r"-----BEGIN [A-Z ]+-----.*?-----END [A-Z ]+-----", re.DOTALL)
_WEBGUI_KEYS = ("port", "enablessl", "sslport", "forcesslonly", "sslcertificateref", "timeout")
_PENDING_HINT = (
    "OpenMediaVault may hold pending changes: revert them from the pending-changes banner "
    "in its web UI"
)

Validates = Callable[[str, int, str], bool]
"""``(address, port, server_name) -> True`` when the served leaf passes default validation."""

Verifier = Callable[[CertificateTarget, str], None]


class OmvCertificateInstaller:
    """Installs one certificate on one OpenMediaVault NAS."""

    def __init__(
        self,
        settings: OmvSettings,
        client: OmvRpc | None = None,
        *,
        client_factory: Callable[[OmvSettings], OmvRpc] = OmvClient,
        verify: Verifier = lambda target, sha: verify_served(target, sha),
        validates: Validates = served_chain_validates,
    ) -> None:
        """Initialize the installer.

        Args:
            settings: Connection settings of the NAS.
            client: The RPC client; built from ``settings`` when omitted.
            client_factory: Builds a client from settings (the validating one after install).
            verify: Checks the served certificate; ``verify_served`` by default.
            validates: Tells whether the served certificate passes default TLS validation.
        """
        self._settings = settings
        self._client: OmvRpc = client or client_factory(settings)
        self._client_factory = client_factory
        self._verify = verify
        self._validates = validates

    def install(
        self, target: CertificateTarget, cert_pem: str, chain_pem: str, key_pem: str
    ) -> None:
        """Install the certificate and key, activate them and verify what is served.

        Args:
            target: The resolved install target.
            cert_pem: The leaf certificate.
            chain_pem: The intermediate chain (may be empty).
            key_pem: The private key. Never logged.

        Raises:
            CertificateInstallError: On any failure. The message holds no PEM text and no
                credentials.
        """
        secrets = (key_pem, cert_pem, chain_pem)
        try:
            self._install(target, cert_pem, chain_pem, key_pem)
        except CertificateInstallError as exc:
            raise CertificateInstallError(self._scrub(str(exc), secrets)) from None
        except (InfraFoundryError, OSError) as exc:
            raise CertificateInstallError(
                f"installing on OpenMediaVault failed: {self._scrub(str(exc), secrets)}"
            ) from None

    # -- the steps ----------------------------------------------------------------------

    def _install(
        self, target: CertificateTarget, cert_pem: str, chain_pem: str, key_pem: str
    ) -> None:
        try:
            sha = describe(cert_pem).sha256
        except CertificateError as exc:
            raise CertificateInstallError(str(exc)) from None
        self._client.login()
        try:
            previous, uuid, old_uuids = self._write(target, cert_pem, chain_pem, key_pem)
        finally:
            self._client.logout()
        sslport = int(previous["sslport"])
        try:
            validated = self._check_served(target, sha, sslport)
        except CertificateInstallError as exc:
            kept = f"; the previous certificate objects {old_uuids} are kept" if old_uuids else ""
            raise CertificateInstallError(
                f"{exc}; the certificate object '{uuid}' is installed and the web UI points at "
                f"it, the previous settings were enablessl="
                f"{previous.get('enablessl')} sslcertificateref="
                f"'{previous.get('sslcertificateref', '')}'{kept}. To go back, restore them in "
                "the OpenMediaVault web UI (System > Workbench)"
            ) from None
        if old_uuids:
            self._delete_previous(target, old_uuids, uuid, validated)

    def _write(
        self, target: CertificateTarget, cert_pem: str, chain_pem: str, key_pem: str
    ) -> tuple[dict[str, Any], str, list[str]]:
        """Create the certificate object, switch the web UI to it and deploy.

        Returns the old web UI settings, the new uuid and the uuids of the previous marked
        objects. OpenMediaVault restarts nginx only when the site file changes and that file
        names the certificate by uuid, so a renewal must be a new object.
        """
        old_uuids = self._marked_uuids()
        webgui = self._client.call("WebGui", "getSettings")
        if not isinstance(webgui, dict) or not all(k in webgui for k in _WEBGUI_KEYS):
            raise CertificateInstallError("OpenMediaVault returned unusable web UI settings")
        if int(webgui["sslport"]) != self._settings.https_port:
            raise CertificateInstallError(
                f"the web UI's TLS port is {webgui['sslport']} but provider_settings.omv."
                f"https_port is {self._settings.https_port}; set https_port to the web UI's "
                "TLS port (nothing was changed)"
            )
        certificate = "\n".join(p.strip() for p in (cert_pem, chain_pem) if p.strip()) + "\n"
        try:
            stored = self._client.call(
                "CertificateMgmt",
                "set",
                {
                    "uuid": NEW_OBJECT_UUID,
                    "certificate": certificate,
                    "privatekey": key_pem,
                    "comment": COMMENT,
                },
            )
            uuid = stored.get("uuid") if isinstance(stored, dict) else None
            if not isinstance(uuid, str) or not uuid:
                raise CertificateInstallError(
                    "OpenMediaVault did not return the new certificate's uuid"
                )
            self._client.call(
                "WebGui",
                "setSettings",
                {
                    "port": webgui["port"],
                    "enablessl": True,
                    "sslport": webgui["sslport"],
                    "forcesslonly": target.force_ssl_only,
                    "sslcertificateref": uuid,
                    "timeout": webgui["timeout"],
                },
            )
            self._apply()
        except InfraFoundryError as exc:
            raise CertificateInstallError(f"{exc}; {_PENDING_HINT}") from None
        return webgui, uuid, [u for u in old_uuids if u != uuid]

    def _apply(self) -> None:
        """Deploy the pending configuration; a dropped connection is expected."""
        try:
            self._client.call(
                "Config",
                "applyChanges",
                {"modules": [], "force": False},
                timeout=self._settings.apply_timeout,
            )
        except OmvConnectionError:
            # nginx restarts on the new certificate and drops the session in use.
            logger.info("web server restarted while applying; verifying")

    def _marked_uuids(self) -> list[str]:
        """Return the uuids of the certificate objects this module installed earlier."""
        listing = self._client.call("CertificateMgmt", "getList", {"start": 0, "limit": -1})
        rows = listing.get("data", []) if isinstance(listing, dict) else []
        return [str(r["uuid"]) for r in rows if isinstance(r, dict) and r.get("comment") == COMMENT]

    def _delete_previous(
        self, target: CertificateTarget, old_uuids: list[str], new_uuid: str, validated: bool
    ) -> None:
        """Delete the previous marked objects; a failure only warns, the install succeeded."""
        client = self._client
        if validated and target.verify_server_name:
            client = self._client_factory(
                replace(
                    self._settings,
                    tls_server_name=target.verify_server_name,
                    https_port=target.verify_port or self._settings.https_port,
                )
            )
        try:
            client.login()
            try:
                deleted = False
                for old in old_uuids:
                    try:
                        client.call("CertificateMgmt", "delete", {"uuid": old})
                        deleted = True
                    except InfraFoundryError as exc:
                        logger.warning(
                            "could not delete the previous certificate object '%s' "
                            "(new object '%s' is in use): %s",
                            old,
                            new_uuid,
                            exc,
                        )
                if deleted:
                    client.call(
                        "Config",
                        "applyChanges",
                        {"modules": [], "force": False},
                        timeout=self._settings.apply_timeout,
                    )
            finally:
                client.logout()
        except (InfraFoundryError, OSError) as exc:
            logger.warning(
                "could not clean up the previous certificate objects %s: %s", old_uuids, exc
            )

    def _check_served(self, target: CertificateTarget, sha: str, sslport: int) -> bool:
        """Check the NAS serves the new leaf and that the validating client can log in.

        Returns:
            True when the served chain passes default validation.
        """
        address = self._settings.host
        port = target.verify_port or sslport
        server_name = target.verify_server_name
        if not server_name:
            raise CertificateInstallError("the target has no verify.server_name")
        self._verify(
            replace(
                target,
                endpoint=TargetEndpoint(address=address),
                verify_port=port,
                verify_server_name=server_name,
            ),
            sha,
        )
        if not self._validates(address, port, server_name):
            return False  # staging or custom directory: verify_ssl setting stays
        validating = self._client_factory(
            replace(self._settings, tls_server_name=server_name, https_port=port)
        )
        try:
            validating.login()
            try:
                validating.call("WebGui", "getSettings")
            finally:
                validating.logout()
        except InfraFoundryError as exc:
            raise CertificateInstallError(
                f"the NAS serves the new certificate but the validating client failed: {exc}"
            ) from None
        return True

    def _scrub(self, text: str, secrets: tuple[str, ...]) -> str:
        """Remove PEM blocks, key and certificate lines and the credentials from a message."""
        text = _PEM_RE.sub("", text)
        secret_lines = {ln.strip() for pem in secrets for ln in pem.splitlines() if ln.strip()}
        kept = "\n".join(
            ln for ln in text.splitlines() if ln.strip() not in secret_lines and "PRIVATE" not in ln
        )
        # A secret line quoted in the middle of a sentence is removed too.
        for line in sorted(secret_lines, key=len, reverse=True):
            kept = kept.replace(line, "")
        if self._settings.password:
            kept = kept.replace(self._settings.password, "***")
        return kept
