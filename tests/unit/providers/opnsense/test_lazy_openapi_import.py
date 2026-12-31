"""The OPNsense provider must not load ``opnsense_openapi`` until it uses it (#2158)."""

from __future__ import annotations

import subprocess
import sys

import pytest

_HEAVY_MODULES = ("opnsense_openapi.client", "jsonschema", "rfc3987_syntax")


def _run(code: str) -> subprocess.CompletedProcess[str]:
    """Run ``code`` in a fresh interpreter, where nothing is imported yet."""
    return subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "module",
    [
        "infrafoundry.cli.main",
        # The CLI does not import these two at startup, so they need their own cases.
        "infrafoundry.providers.opnsense.endpoint_support",
        "infrafoundry.providers.opnsense.services.system_firmware",
    ],
)
def test_import_does_not_load_openapi_client(module: str) -> None:
    """Importing the module leaves the OpenAPI client and its slow imports unloaded."""
    code = (
        "import sys\n"
        f"import {module}\n"
        f"loaded = [m for m in {_HEAVY_MODULES!r} if m in sys.modules]\n"
        "print(','.join(loaded))\n"
    )
    result = _run(code)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ""


def test_openapi_client_loads_when_used() -> None:
    """Building the API client loads the package the import deferred."""
    code = (
        "import sys\n"
        "import infrafoundry.cli.main\n"
        "from infrafoundry.providers.opnsense.api_client import OPNsenseClient\n"
        "OPNsenseClient(api_key='k', api_secret='s', base_url='https://opnsense.example')\n"
        "print('opnsense_openapi.client' in sys.modules)\n"
    )
    result = _run(code)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "True"
