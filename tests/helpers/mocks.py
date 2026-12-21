"""Spec'd mocks of the device and API clients (#2051).

A bare ``MagicMock()`` accepts any attribute, so a test that calls a method the
client does not have, or misspells one, passes. These factories build the mock
from the real class: an unknown attribute raises ``AttributeError`` and a call
with the wrong arguments raises ``TypeError``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import create_autospec

import requests

from infrafoundry.core.config import ConfigManager
from infrafoundry.core.orchestrator import Orchestrator
from infrafoundry.providers.oci.api_client import OCIClient
from infrafoundry.providers.opnsense.api_client import OPNsenseClient, SystemClient
from infrafoundry.providers.proxmox.api_client import ProxmoxClient


def opnsense_client_mock() -> Any:
    """Return an ``OPNsenseClient`` mock that checks its calls against the class."""
    return create_autospec(OPNsenseClient, instance=True)


def system_client_mock() -> Any:
    """Return a ``SystemClient`` mock that checks its calls against the class."""
    return create_autospec(SystemClient, instance=True)


def proxmox_client_mock() -> Any:
    """Return a ``ProxmoxClient`` mock that checks its calls against the class."""
    return create_autospec(ProxmoxClient, instance=True)


def requests_session_mock() -> Any:
    """Return a ``requests.Session`` mock that checks its calls against the class."""
    return create_autospec(requests.Session, instance=True)


def orchestrator_mock() -> Any:
    """Return an ``Orchestrator`` mock with a spec'd ``config_manager``.

    ``config_manager`` is set in ``Orchestrator.__init__``, so the class spec does
    not list it; it is added here with its own spec.
    """
    mock = create_autospec(Orchestrator, instance=True)
    mock.config_manager = create_autospec(ConfigManager, instance=True)
    return mock


def oci_client_mock() -> Any:
    """Return an ``OCIClient`` mock that checks its calls against the class."""
    return create_autospec(OCIClient, instance=True)
