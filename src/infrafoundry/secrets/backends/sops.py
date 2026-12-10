"""The ``sops`` secret backend: the environment's decrypted SOPS secrets.

``secret://sops/<path>`` names a value from the environment's decrypted ``secrets.yaml``. It is
the same backend as the deprecated ``env_secrets`` alias (``EnvSecretsBackend``), registered
under a name that says where the value comes from.

Example:
    >>> metadata = register()
    >>> metadata.name
    'sops'
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from infrafoundry.secrets.backends.env_secrets import EnvSecretsBackend

if TYPE_CHECKING:
    from infrafoundry.secrets.plugin_type import SecretBackendMetadata


def register() -> SecretBackendMetadata:
    """Register the ``sops`` secret backend.

    Returns:
        ``SecretBackendMetadata`` for the ``sops`` backend (``EnvSecretsBackend``).
    """
    from infrafoundry.secrets.plugin_type import SecretBackendMetadata

    return SecretBackendMetadata(
        name="sops",
        version="1.0.0",
        description="Read secrets from the environment's decrypted SOPS secrets",
        backend_class=EnvSecretsBackend,
        read_only=True,
        author="InfraFoundry Team",
        url="https://github.com/infrascloudy/infrafoundry",
    )
