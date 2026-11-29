"""Validate a device certificate against a fixed host name, not the address used to connect.

Devices are reached by an address (often an IP literal) while their Let's Encrypt
certificate names a DNS name. Shared by the providers that install certificates over their
own API (MikroTik #1683, ONTAP #1684): :class:`ServerNameAdapter` for ``requests``, and
:class:`ServerNameHTTPSConnection` for the ``http.client`` clients (GL.iNet #1687).
"""

from __future__ import annotations

import http.client
import socket
import ssl
from typing import Any

from requests.adapters import HTTPAdapter


class ServerNameAdapter(HTTPAdapter):
    """Send SNI and check the certificate's host name against a fixed name, not the URL host."""

    def __init__(self, server_name: str) -> None:
        """Initialize the adapter.

        Args:
            server_name: The host name for SNI and the host name check.
        """
        self._server_name = server_name
        super().__init__()

    def init_poolmanager(
        self, connections: int, maxsize: int, block: bool = False, **pool_kwargs: Any
    ) -> None:
        """Create the pool manager with the fixed server name for SNI and host name checks."""
        super().init_poolmanager(
            connections,
            maxsize,
            block=block,
            server_hostname=self._server_name,
            assert_hostname=self._server_name,
            **pool_kwargs,
        )


class ServerNameHTTPSConnection(http.client.HTTPSConnection):
    """An HTTPS connection that sends a fixed SNI and checks the certificate against it.

    The chain is validated against the default trust store and the host name against
    ``server_name``, whatever address the connection is opened to.
    """

    def __init__(
        self,
        host: str,
        port: int,
        *,
        server_name: str,
        timeout: float,
        context: ssl.SSLContext | None = None,
    ) -> None:
        """Create the connection; nothing is sent until :meth:`connect` succeeds.

        Args:
            host: Device address.
            port: HTTPS port.
            server_name: The host name for SNI and the certificate's host name check.
            timeout: Socket timeout in seconds.
            context: TLS context; the default validates with TLS 1.2 or later.
        """
        if context is None:
            context = ssl.create_default_context()
            context.minimum_version = ssl.TLSVersion.TLSv1_2
        super().__init__(host, port, timeout=timeout, context=context)
        self._server_name = server_name
        self._tls_context = context

    def connect(self) -> None:
        """Open the socket and validate the certificate for the fixed server name.

        Raises:
            ssl.SSLCertVerificationError: If the chain or the host name does not validate.
            OSError: If the device cannot be reached.
        """
        sock = socket.create_connection((self.host, self.port), self.timeout)
        try:
            self.sock = self._tls_context.wrap_socket(sock, server_hostname=self._server_name)
        except BaseException:
            sock.close()
            raise
