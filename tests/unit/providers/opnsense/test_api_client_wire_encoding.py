"""Wire-level tests: path segments reach OPNsense percent-encoded exactly once (#2115)."""

from __future__ import annotations

import httpx
import pytest

from infrafoundry.providers.opnsense.api_client import OPNsenseClient, SystemClient


def _client(seen: list[httpx.Request], body: str = '{"status": "ok"}') -> OPNsenseClient:
    """Build the wrapper over the real library client with a mocked HTTP transport."""

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=body)

    client = OPNsenseClient("key", "secret", "https://fw-a.example.com")
    client.client._client = httpx.Client(transport=httpx.MockTransport(handler))
    return client


def test_plugin_name_is_encoded_once_as_one_segment() -> None:
    seen: list[httpx.Request] = []
    SystemClient(_client(seen)).install_plugin("a/b %c")
    assert [r.method for r in seen] == ["POST"]
    assert seen[0].url.raw_path == b"/api/core/firmware/install/a%2Fb%20%25c"


def test_tunable_uuid_is_encoded_once_as_one_segment() -> None:
    seen: list[httpx.Request] = []
    SystemClient(_client(seen)).set_tunable("a/b %c", {})
    assert [r.method for r in seen] == ["POST"]
    assert seen[0].url.raw_path == b"/api/core/tunables/setItem/a%2Fb%20%25c"


def test_dot_dot_segment_is_refused_and_nothing_is_sent() -> None:
    seen: list[httpx.Request] = []
    with pytest.raises(ValueError):
        SystemClient(_client(seen)).install_plugin("..")
    assert seen == []


def test_get_text_plain_path_is_unchanged_on_the_wire() -> None:
    seen: list[httpx.Request] = []
    client = _client(seen, body="<opnsense/>")
    assert client.get_text("core/backup/download/this") == "<opnsense/>"
    assert seen[0].method == "GET"
    assert seen[0].url.raw_path == b"/api/core/backup/download/this"
