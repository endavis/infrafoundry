"""Which GL.iNet device a certificate ``target`` names (#1687).

A ``certificate`` target of ``provider: openwrt`` may carry ``device:``, a key of
``provider_settings.openwrt.devices``. Without it the target names the primary device (or
the only one, or the flat configuration).
"""

from __future__ import annotations

from typing import Any

from infrafoundry.core.certs.models import CertificateInstallError
from infrafoundry.core.provider_instances import (
    instance_name,
    primary_instance,
    qualified_provider_id,
)
from infrafoundry.providers.openwrt.devices import devices_declared
from infrafoundry.providers.openwrt.settings import PROVIDER_NAME


def device_provider_id(raw_settings: dict[str, Any] | None, device: str | None) -> str:
    """Return the provider id whose settings reach the device a target names.

    Args:
        raw_settings: ``provider_settings.openwrt`` (a flat mapping or one with ``devices:``).
        device: The target's ``device``, or ``None``.

    Returns:
        ``openwrt`` without a device, else ``openwrt@<device>``.

    Raises:
        CertificateInstallError: If the target names a device but no ``devices:`` map exists.
    """
    if device is None:
        return PROVIDER_NAME
    if not devices_declared(raw_settings):
        raise CertificateInstallError(
            f"the target names device '{device}', but provider_settings.openwrt declares no devices"
        )
    return qualified_provider_id(PROVIDER_NAME, device)


def target_matches_device(
    target: dict[str, Any], raw_settings: dict[str, Any] | None, provider_id: str
) -> bool:
    """Return whether a raw certificate ``target`` names the device ``provider_id`` addresses.

    Args:
        target: The raw ``config.target`` mapping.
        raw_settings: ``provider_settings.openwrt``.
        provider_id: ``openwrt`` or ``openwrt@<name>``.
    """
    settings = raw_settings or {}
    if not devices_declared(settings):
        return target.get("device") is None
    named = target.get("device")
    wanted = str(named) if named else primary_instance(PROVIDER_NAME, {PROVIDER_NAME: settings})
    return wanted is not None and wanted == instance_name(PROVIDER_NAME, settings, provider_id)
