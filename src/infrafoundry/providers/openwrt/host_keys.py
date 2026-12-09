"""Pinned SSH host keys for OpenWrt devices (#1849, ADR-0033, ADR-0035).

``foundry secrets host-keys`` records the ed25519 host key of every declared OpenWrt device
in the environment's SOPS ``secrets.yaml`` (or, with ``secret_store: bitwarden``, in one vault
item per device, ``<prefix><env>/ssh-host-key/openwrt/<device>``, #1868):

.. code-block:: yaml

    ssh_host_keys:
      openwrt:
        office:
          ed25519_public: "ssh-ed25519 AAAA..."

The key name is the device name under ``provider_settings.openwrt.devices``, or ``openwrt`` for
a flat configuration. With a recorded key every SSH connection to the device checks the key
strictly against a pinned ``known_hosts`` file instead of the controller's own, so every
controller holding the config repo verifies the same key. Without one nothing changes.
:func:`stored_host_key` reads the key from either place, the vault first.

This module must not import :mod:`infrafoundry.providers.openwrt.settings`, which imports it.
Messages name the secrets path, never the key.
"""

from __future__ import annotations

import contextlib
import os
import re
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from infrafoundry.providers.openwrt.devices import device_label

if TYPE_CHECKING:
    from infrafoundry.core.config.models import EnvironmentConfig
    from infrafoundry.providers.openwrt.settings import OpenWrtSettings

HOST_KEYS_SECTION = "ssh_host_keys"
"""Top-level key of the environment ``secrets.yaml`` that holds the host keys."""

PROVIDER_SECTION = "openwrt"
"""Key under ``ssh_host_keys`` that holds the OpenWrt devices."""

PUBLIC_FIELD = "ed25519_public"
FLAT_NAME = "openwrt"
"""Key name of a flat (single-device) configuration."""

_PUBLIC_KEY_RE = re.compile(r"^ssh-ed25519 [A-Za-z0-9+/]+={0,3}$")
_FAILURE_MARKERS = (
    "Host key verification failed",
    "REMOTE HOST IDENTIFICATION HAS CHANGED",
    "strict checking",
)


def device_key_name(raw: Mapping[str, Any] | None, provider_name: str) -> str:
    """Return the key name one device's host key is recorded under.

    Args:
        raw: The ``provider_settings.openwrt`` mapping.
        provider_name: ``openwrt`` or ``openwrt@<device>``.

    Returns:
        The device name, or ``openwrt`` for a flat configuration.
    """
    return device_label(dict(raw) if raw else None, provider_name) or FLAT_NAME


def secrets_path(name: str) -> str:
    """Return the dotted secrets path of one device's recorded key, for messages."""
    return f"{HOST_KEYS_SECTION}.{PROVIDER_SECTION}.{name}.{PUBLIC_FIELD}"


def recorded_host_key(secrets: Mapping[str, Any] | None, name: str) -> str | None:
    """Return the host key recorded for a device, or None when there is none.

    Args:
        secrets: The decrypted environment secrets (``env_config.secrets``).
        name: The key name, see :func:`device_key_name`.

    Raises:
        ValueError: If a key is recorded but is not an ``ssh-ed25519`` public key. The
            message names the secrets path, never the value.
    """
    section = (secrets or {}).get(HOST_KEYS_SECTION)
    devices = section.get(PROVIDER_SECTION) if isinstance(section, dict) else None
    entry = devices.get(name) if isinstance(devices, dict) else None
    if not isinstance(entry, dict) or entry.get(PUBLIC_FIELD) is None:
        return None
    value = entry[PUBLIC_FIELD]
    if not isinstance(value, str) or not _PUBLIC_KEY_RE.match(value.strip()):
        raise ValueError(f"{secrets_path(name)} is not an ssh-ed25519 public key")
    return value.strip()


def stored_host_key(env_config: EnvironmentConfig, env_name: str, name: str) -> str | None:
    """Return the host key recorded for a device in the vault or the SOPS secrets (#1868).

    The vault wins; SOPS is the fallback. ``env_config`` is not changed.

    Raises:
        SecretError: If the vault cannot be read. The message carries no value.
        ValueError: As :func:`recorded_host_key`.
    """
    from infrafoundry.core.generated_secrets import apply_device_host_key_store

    scoped = env_config.model_copy()
    apply_device_host_key_store(scoped, env_name)
    return recorded_host_key(scoped.secrets, name)


def known_hosts_line(address: str, key: str) -> str:
    """Return the ``known_hosts`` line for a device; the host field is its address (the alias)."""
    return f"{address} {key}"


def pinned_ssh_options(known_hosts: Path, address: str) -> list[str]:
    """Return the ssh arguments that check the device against a pinned file, strictly."""
    return [
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        f"UserKnownHostsFile={known_hosts}",
        "-o",
        "GlobalKnownHostsFile=/dev/null",
        "-o",
        f"HostKeyAlias={address}",
    ]


def pinned_options_string(known_hosts: Path, address: str) -> str:
    """Return :func:`pinned_ssh_options` as one string, for ``ansible_ssh_common_args``."""
    args = pinned_ssh_options(known_hosts, address)
    return " ".join(f"-o {args[i + 1]}" for i in range(0, len(args), 2))


@contextlib.contextmanager
def pinned_known_hosts(settings: OpenWrtSettings) -> Iterator[Path | None]:
    """Yield a 0600 ``known_hosts`` file holding the device's recorded key, removed after.

    Args:
        settings: Device settings.

    Yields:
        The file path, or None when no key is recorded for the device.
    """
    if not settings.ssh_host_key:
        yield None
        return
    with tempfile.TemporaryDirectory(prefix="infrafoundry-kh-") as directory:
        path = Path(directory) / "known_hosts"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(known_hosts_line(settings.address, settings.ssh_host_key) + "\n")
        yield path


def is_host_key_failure(stderr: str) -> bool:
    """Return whether ssh's stderr reports a failed strict host-key check."""
    return any(marker in stderr for marker in _FAILURE_MARKERS)


def pinned_failure_hint(settings: OpenWrtSettings) -> str:
    """Explain a host-key failure against a pinned key and how to re-pin it."""
    name = settings.host_key_name or FLAT_NAME
    return (
        f"The host key of {settings.address} does not match the key recorded in "
        f"{secrets_path(name)}. If the device was reset or reinstalled, run "
        f"'foundry secrets host-keys --env <env> --regenerate {name}' after checking the "
        "device is the one you expect."
    )
