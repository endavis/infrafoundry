"""The release source of the glinet.tailscale resource: lookup, trust checks, download (#1742)."""

from __future__ import annotations

import hashlib
from typing import Any

import pytest
import requests

from infrafoundry.providers.openwrt.glinet.tailscale_release import (
    ReleaseSource,
    TailscaleReleaseError,
)

pytestmark = pytest.mark.unit

BODY = b"x" * 1000
SHA = hashlib.sha256(BODY).hexdigest()
ASSET = "tailscaled-linux-arm64"


class Response:
    def __init__(self, status: int = 200, payload: Any = None, body: bytes = b"") -> None:
        self.status_code = status
        self._payload = payload
        self._body = body

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("no json")
        return self._payload

    def iter_content(self, chunk_size: int = 1) -> Any:
        for i in range(0, len(self._body), 100):
            yield self._body[i : i + 100]

    def __enter__(self) -> Response:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def release(
    *, digest: str | None = None, listed: str | None = None, size: int = len(BODY)
) -> tuple[dict[str, Any], bytes]:
    payload = {
        "assets": [
            {
                "name": ASSET,
                "size": size,
                "digest": f"sha256:{digest or SHA}",
                "browser_download_url": "https://example.com/asset",
            },
            {
                "name": "checksums.txt",
                "size": 10,
                "digest": "sha256:" + "0" * 64,
                "browser_download_url": "https://example.com/checksums.txt",
            },
        ]
    }
    return payload, f"{listed or SHA}  {ASSET}\n{'1' * 64}  other\n".encode()


class Session:
    def __init__(self, routes: dict[str, Response]) -> None:
        self.routes = routes
        self.urls: list[str] = []

    def get(self, url: str, **kwargs: Any) -> Response:
        self.urls.append(url)
        if url not in self.routes:
            raise requests.ConnectionError("down")
        return self.routes[url]


def source(
    payload: dict[str, Any] | None = None,
    checksums: bytes = b"",
    asset: bytes = BODY,
    status: int = 200,
    **kwargs: Any,
) -> tuple[ReleaseSource, Session]:
    api = "https://api.example.com/repos/o/r/releases/tags/v1.2.3"
    session = Session(
        {
            api: Response(status, payload),
            "https://example.com/checksums.txt": Response(body=checksums),
            "https://example.com/asset": Response(body=asset),
        }
    )
    src = ReleaseSource(
        session,  # type: ignore[arg-type]
        api_base="https://api.example.com",
        repository="o/r",
        **kwargs,
    )
    return src, session


def test_resolve_uses_the_tag_url_and_selects_the_asset() -> None:
    payload, checksums = release()
    src, session = source(payload, checksums)
    asset = src.resolve("1.2.3", ASSET)
    assert session.urls[0] == "https://api.example.com/repos/o/r/releases/tags/v1.2.3"
    assert (asset.sha256, asset.size, asset.url) == (SHA, len(BODY), "https://example.com/asset")


def test_resolve_is_cached_per_version() -> None:
    payload, checksums = release()
    src, session = source(payload, checksums)
    src.resolve("1.2.3", ASSET)
    src.resolve("1.2.3", ASSET)
    assert len(session.urls) == 2  # one release call and one checksums.txt call, once


def test_digest_and_checksums_must_agree() -> None:
    payload, checksums = release(listed="9" * 64)
    with pytest.raises(TailscaleReleaseError, match="differ"):
        source(payload, checksums)[0].resolve("1.2.3", ASSET)


def test_missing_release_and_asset() -> None:
    with pytest.raises(TailscaleReleaseError, match="no release v1\\.2\\.3"):
        source({}, status=404)[0].resolve("1.2.3", ASSET)
    payload, checksums = release()
    with pytest.raises(TailscaleReleaseError, match="no asset tailscaled-linux-mips"):
        source(payload, checksums)[0].resolve("1.2.3", "tailscaled-linux-mips")
    with pytest.raises(TailscaleReleaseError, match="HTTP 500"):
        source({}, status=500)[0].resolve("1.2.3", ASSET)


def test_asset_missing_from_checksums_txt() -> None:
    payload, _ = release()
    with pytest.raises(TailscaleReleaseError, match="no entry"):
        source(payload, b"")[0].resolve("1.2.3", ASSET)


def test_oversized_asset_is_refused() -> None:
    payload, checksums = release(size=10_000)
    with pytest.raises(TailscaleReleaseError, match="cap"):
        source(payload, checksums, max_bytes=5000)[0].resolve("1.2.3", ASSET)


def test_network_failure_is_a_release_error() -> None:
    src = ReleaseSource(Session({}), api_base="https://api.example.com")  # type: ignore[arg-type]
    with pytest.raises(TailscaleReleaseError, match="could not reach"):
        src.resolve("1.2.3", ASSET)


def test_download_verifies_checksum_size_and_declared_sha() -> None:
    payload, checksums = release()
    src, _ = source(payload, checksums)
    asset = src.resolve("1.2.3", ASSET)
    assert src.download(asset, SHA.upper()) == BODY
    assert src.download(asset) == BODY
    with pytest.raises(TailscaleReleaseError, match="declared sha256"):
        src.download(asset, "0" * 64)


def test_download_with_tampered_body_fails() -> None:
    payload, checksums = release()
    src, _ = source(payload, checksums, asset=b"y" * 1000)
    asset = src.resolve("1.2.3", ASSET)
    with pytest.raises(TailscaleReleaseError, match="does not match the release checksum"):
        src.download(asset)


def test_download_over_the_announced_size_is_cut_off() -> None:
    payload, checksums = release()
    src, _ = source(payload, checksums, asset=BODY + b"z" * 5000)
    asset = src.resolve("1.2.3", ASSET)
    with pytest.raises(TailscaleReleaseError, match="larger than"):
        src.download(asset)
