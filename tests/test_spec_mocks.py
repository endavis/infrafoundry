"""The shared client mocks reject what the real client would reject (#2051)."""

from __future__ import annotations

import pytest

from tests.helpers.mocks import (
    oci_client_mock,
    opnsense_client_mock,
    orchestrator_mock,
    proxmox_client_mock,
    requests_session_mock,
    system_client_mock,
)


@pytest.mark.parametrize(
    ("factory", "misspelled"),
    [
        (opnsense_client_mock, "request_"),
        (system_client_mock, "get_firmware_infos"),
        (proxmox_client_mock, "get_jsno"),
        (oci_client_mock, "list_resource"),
        (requests_session_mock, "gett"),
        (orchestrator_mock, "plann"),
    ],
)
def test_a_misspelled_method_is_an_error(factory, misspelled: str) -> None:  # type: ignore[no-untyped-def]
    """A call to a method the real class lacks fails instead of returning a mock."""
    with pytest.raises(AttributeError):
        getattr(factory(), misspelled)


def test_a_call_with_the_wrong_arguments_is_an_error() -> None:
    """The signature is checked, not only the name."""
    with pytest.raises(TypeError):
        opnsense_client_mock().request()  # method and endpoint are required


def test_the_orchestrator_config_manager_is_spec_d_too() -> None:
    """``config_manager`` is set in ``__init__``, yet it must not accept any name."""
    with pytest.raises(AttributeError):
        orchestrator_mock().config_manager.no_such_method()
