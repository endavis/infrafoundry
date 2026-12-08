"""Install an ACME certificate on a GL.iNet router (#1687).

A GL.iNet firmware serves its admin page and RPC API from nginx, which reads
``/etc/nginx/nginx.cer`` (leaf plus intermediates) and ``/etc/nginx/nginx.key``. The files go
in over SSH through the core :class:`SshCertificateInstaller` (key on stdin, ``umask 077``,
move, ``nginx -t`` and reload, rollback of a failed reload). Around it this module:

1. refuses a device that is not a GL.iNet firmware (no ``gl.conf``) and copies both files to
   ``*.infrafoundry-prev``;
2. runs the core install;
3. checks the certificate nginx now serves and, for a production chain, that the RPC client
   validates it;
4. on a failed check puts the ``-prev`` files back and reloads; on success removes them.

Messages never carry PEM text.
"""

from __future__ import annotations

import logging
import re
import shlex
from collections.abc import Callable
from dataclasses import replace
from typing import Protocol

from infrafoundry.core.certs.install import (
    CertificateTarget,
    TargetEndpoint,
    fetch_served_der,
    served_chain_validates,
    verify_served,
)
from infrafoundry.core.certs.keys import der_sha256, describe
from infrafoundry.core.certs.models import CertificateError, CertificateInstallError
from infrafoundry.core.certs.ssh_installer import SshCertificateInstaller
from infrafoundry.core.exceptions import InfraFoundryError
from infrafoundry.providers.openwrt.glinet.rpc import GlinetRpcClient
from infrafoundry.providers.openwrt.glinet.settings import GlinetWebSettings
from infrafoundry.providers.openwrt.glinet.targets import (
    device_provider_id,
    target_matches_device,
)
from infrafoundry.providers.openwrt.host_keys import known_hosts_line
from infrafoundry.providers.openwrt.settings import OpenWrtSettings

logger = logging.getLogger(__name__)

__all__ = [
    "NGINX_CERT",
    "NGINX_CONF",
    "NGINX_KEY",
    "GlinetCertificateInstaller",
    "device_provider_id",
    "served_sha256",
    "target_matches_device",
]

NGINX_CERT = "/etc/nginx/nginx.cer"
NGINX_KEY = "/etc/nginx/nginx.key"
NGINX_CONF = "/etc/nginx/conf.d/gl.conf"
PREV_SUFFIX = ".infrafoundry-prev"
RELOAD_COMMAND = "nginx -t && nginx -s reload"
RELOAD = ("sh", "-c", RELOAD_COMMAND)
"""``nginx -t`` runs after the files moved in, so the core script restores them if it fails.

``nginx -s reload`` signals the running master. ``/etc/init.d/nginx reload`` does not: the
GL.iNet init script defines no ``reload_service``, and procd restarts the instance only when
``nginx.conf`` itself changed, so a new certificate pair would never be loaded.
"""

_PEM_RE = re.compile(r"-----BEGIN [A-Z ]+-----.*?-----END [A-Z ]+-----", re.DOTALL)
_PREV_FILES = (NGINX_CERT + PREV_SUFFIX, NGINX_KEY + PREV_SUFFIX)
# The post-install TLS probe never logs in, so its web settings carry no credential.
_NO_LOGIN = ""


class Probe(Protocol):
    """What the installer needs from the RPC client: one handshake, no login."""

    def probe_tls(self) -> None:
        """Complete one TLS handshake with the client's validation."""
        ...


Verifier = Callable[[CertificateTarget, str], None]
Validates = Callable[[str, int, str], bool]
ClientFactory = Callable[[GlinetWebSettings], Probe]
Fetch = Callable[[str, int, str], bytes]


def served_sha256(
    address: str, port: int, server_name: str, fetch: Fetch = fetch_served_der
) -> str:
    """Return the SHA-256 of the leaf certificate the router serves on ``port``.

    Args:
        address: Router address.
        port: HTTPS port.
        server_name: Host name for SNI.
        fetch: Fetches the served DER; replaced in tests.

    Raises:
        OSError: If the router cannot be reached or presents no certificate.
    """
    return der_sha256(fetch(address, port, server_name))


class GlinetCertificateInstaller:
    """Installs one certificate on one GL.iNet router."""

    def __init__(
        self,
        settings: OpenWrtSettings,
        web_port: int,
        *,
        ssh: SshCertificateInstaller | None = None,
        verify: Verifier | None = None,
        validates: Validates = served_chain_validates,
        client_factory: ClientFactory = GlinetRpcClient,
    ) -> None:
        """Initialize the installer.

        Args:
            settings: SSH settings of the router.
            web_port: The port nginx serves the admin page and RPC API on.
            ssh: The core SSH installer; the default runs ``ssh``.
            verify: Checks the served certificate; ``verify_served`` by default.
            validates: Tells whether the served certificate passes default TLS validation.
            client_factory: Builds the RPC client that must validate the new certificate.
        """
        self._settings = settings
        self._web_port = web_port
        self._ssh = ssh or SshCertificateInstaller()
        self._verify: Verifier = verify or (lambda target, sha: verify_served(target, sha))
        self._validates = validates
        self._client_factory = client_factory

    def install(
        self, target: CertificateTarget, cert_pem: str, chain_pem: str, key_pem: str
    ) -> None:
        """Install the certificate and key, reload nginx and check what is served.

        Args:
            target: The resolved ``openwrt`` target.
            cert_pem: The leaf certificate.
            chain_pem: The intermediate chain (may be empty).
            key_pem: The private key. Never logged.

        Raises:
            CertificateInstallError: On any failure. The message holds no PEM text, and
                says when the previous certificate was restored.
        """
        secrets = (key_pem, cert_pem, chain_pem)
        try:
            self._install(target, cert_pem, chain_pem, key_pem)
        except CertificateInstallError as exc:
            raise CertificateInstallError(_scrub(str(exc), secrets)) from None
        except (InfraFoundryError, OSError) as exc:
            raise CertificateInstallError(
                f"installing on '{target.resource}' failed: {_scrub(str(exc), secrets)}"
            ) from None

    # -- the steps ----------------------------------------------------------------------

    def _install(
        self, target: CertificateTarget, cert_pem: str, chain_pem: str, key_pem: str
    ) -> None:
        try:
            sha = describe(cert_pem).sha256
        except CertificateError as exc:
            raise CertificateInstallError(str(exc)) from None
        settings = self._settings
        ssh_target = replace(
            target,
            key_path=NGINX_KEY,
            cert_path=None,
            fullchain_path=NGINX_CERT,
            owner="root",
            group="root",
            cert_mode="0644",
            key_mode="0600",
            sudo=False,
            reload=RELOAD,
            endpoint=TargetEndpoint(
                address=settings.address,
                port=settings.ssh_port,
                user=settings.ssh_user,
                key_file=settings.ssh_private_key_file,
                known_hosts=(
                    (known_hosts_line(settings.address, settings.ssh_host_key),)
                    if settings.ssh_host_key
                    else ()
                ),
                host_key_alias=settings.address if settings.ssh_host_key else None,
            ),
        )
        self._ssh.run_script(ssh_target, _backup_script(), "backing up the current certificate")
        try:
            self._ssh.install(ssh_target, cert_pem, chain_pem, key_pem)
        except CertificateInstallError:
            self._remove_prev(ssh_target)
            raise
        try:
            self._check_served(target, sha)
        except (CertificateInstallError, InfraFoundryError, OSError) as exc:
            self._restore(ssh_target, exc)
            raise CertificateInstallError(f"{exc}; the previous certificate was restored") from None
        self._remove_prev(ssh_target)

    def _check_served(self, target: CertificateTarget, sha: str) -> None:
        port = target.verify_port or self._web_port
        server_name = target.verify_server_name
        if not server_name:
            return
        address = self._settings.address
        verify_target = replace(target, endpoint=TargetEndpoint(address=address))
        verify_target = replace(verify_target, verify_port=port, verify_server_name=server_name)
        self._verify(verify_target, sha)
        if not self._validates(address, port, server_name):
            return  # a staging or custom-directory chain: only the hash is checked
        web = GlinetWebSettings(
            address=address,
            password=_NO_LOGIN,
            port=self._web_port,
            fingerprint=None,
            connect_timeout=self._settings.connect_timeout,
            tls_server_name=server_name,
        )
        self._client_factory(web).probe_tls()

    def _restore(self, target: CertificateTarget, cause: BaseException) -> None:
        try:
            self._ssh.run_script(target, _restore_script(), "restoring the previous certificate")
        except CertificateInstallError as exc:
            logger.warning("restoring the previous GL.iNet certificate failed")
            leftovers = ", ".join(_PREV_FILES)
            raise CertificateInstallError(
                f"{cause}; restoring the previous certificate failed ({exc}); "
                f"the previous files are still on the router: {leftovers}"
            ) from None

    def _remove_prev(self, target: CertificateTarget) -> None:
        try:
            self._ssh.run_script(
                target,
                "rm -f " + " ".join(shlex.quote(p) for p in _PREV_FILES),
                "removing the backup of the previous certificate",
            )
        except CertificateInstallError as exc:
            logger.warning("could not remove the GL.iNet certificate backup: %s", exc)


def _backup_script() -> str:
    q = shlex.quote
    return "\n".join(
        [
            f"if [ ! -f {q(NGINX_CONF)} ]; then",
            f"  echo 'not a GL.iNet firmware: {NGINX_CONF} is missing' >&2; exit 20",
            "fi",
            "umask 077",
            f"cp -p {q(NGINX_CERT)} {q(NGINX_CERT + PREV_SUFFIX)} && "
            f"cp -p {q(NGINX_KEY)} {q(NGINX_KEY + PREV_SUFFIX)} || "
            f"{{ rm -f {q(NGINX_CERT + PREV_SUFFIX)} {q(NGINX_KEY + PREV_SUFFIX)}; "
            "echo 'could not copy the current certificate files' >&2; exit 21; }",
        ]
    )


def _restore_script() -> str:
    q = shlex.quote
    return (
        f"mv -f {q(NGINX_CERT + PREV_SUFFIX)} {q(NGINX_CERT)} && "
        f"mv -f {q(NGINX_KEY + PREV_SUFFIX)} {q(NGINX_KEY)} && "
        f"{RELOAD_COMMAND}"
    )


def _scrub(text: str, secrets: tuple[str, ...]) -> str:
    """Remove PEM blocks and every line of the key, certificate and chain from a message."""
    text = _PEM_RE.sub("", text)
    secret_lines = {ln.strip() for pem in secrets for ln in pem.splitlines() if ln.strip()}
    return "\n".join(
        ln for ln in text.splitlines() if ln.strip() not in secret_lines and "PRIVATE" not in ln
    )
