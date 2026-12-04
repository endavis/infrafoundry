"""Where the ``glinet.tailscale`` resource gets its build (#1742, ADR-0044).

Service layer. The builds are the published tiny (UPX) releases of
``admonstrator/glinet-tailscale-updater``: tag ``v<tailscale version>``, one combined
``tailscaled-linux-<arch>`` asset per architecture and a ``checksums.txt``. A download is
trusted only when its SHA-256 equals the ``checksums.txt`` entry and the digest GitHub
reports for the asset (and the declared ``sha256`` when one is set; the caller checks that).
The unauthenticated GitHub API is used, one call per version and process.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
from dataclasses import dataclass
from typing import Any

import requests

from infrafoundry.core.exceptions import InfraFoundryError

logger = logging.getLogger(__name__)

API_BASE = "https://api.github.com"
REPOSITORY = "admonstrator/glinet-tailscale-updater"
CHECKSUMS_ASSET = "checksums.txt"
MAX_ASSET_BYTES = 64 * 1024 * 1024
"""Largest build the source downloads (the biggest published one is about 28 MB)."""
MAX_TEXT_BYTES = 1024 * 1024
REQUEST_TIMEOUT = 60.0
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_CHUNK = 64 * 1024


class TailscaleReleaseError(InfraFoundryError):
    """The release or its checksums could not be found, read or trusted."""


@dataclass(frozen=True)
class ReleaseAsset:
    """One verified-in-metadata build: its URL, size and the SHA-256 two sources agree on."""

    version: str
    name: str
    url: str
    size: int
    sha256: str


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and _SHA256_RE.match(value) is not None


class ReleaseSource:
    """Looks up and downloads the builds of the updater project."""

    def __init__(
        self,
        session: requests.Session | None = None,
        *,
        api_base: str = API_BASE,
        repository: str = REPOSITORY,
        timeout: float = REQUEST_TIMEOUT,
        max_bytes: int = MAX_ASSET_BYTES,
    ) -> None:
        """Initialize the source.

        Args:
            session: HTTP session; replaced in tests.
            api_base: GitHub API base URL.
            repository: ``owner/name`` of the project that publishes the builds.
            timeout: Seconds per HTTP request.
            max_bytes: Largest asset accepted, announced or streamed.
        """
        self._session = session or requests.Session()
        self._api_base = api_base.rstrip("/")
        self._repository = repository
        self._timeout = timeout
        self._max_bytes = max_bytes
        self._cache: dict[tuple[str, str], ReleaseAsset] = {}
        self._lock = threading.Lock()

    def resolve(self, version: str, asset_name: str) -> ReleaseAsset:
        """Return the asset of one release, its checksum cross-checked (cached).

        Args:
            version: ``X.Y.Z``; the release tag is ``v<version>``.
            asset_name: ``tailscaled-linux-<arch>``.

        Raises:
            TailscaleReleaseError: If there is no such release or asset, the sources
                disagree on the checksum, or the asset is larger than the cap.
        """
        key = (version, asset_name)
        with self._lock:
            cached = self._cache.get(key)
            if cached is None:
                cached = self._resolve(version, asset_name)
                self._cache[key] = cached
            return cached

    def _resolve(self, version: str, asset_name: str) -> ReleaseAsset:
        url = f"{self._api_base}/repos/{self._repository}/releases/tags/v{version}"
        try:
            response = self._session.get(
                url, headers={"Accept": "application/vnd.github+json"}, timeout=self._timeout
            )
        except requests.RequestException as exc:
            raise TailscaleReleaseError(
                f"could not reach the release source: {exc.__class__.__name__}"
            ) from None
        if response.status_code == 404:
            raise TailscaleReleaseError(f"no release v{version} in {self._repository}")
        if response.status_code != 200:
            raise TailscaleReleaseError(
                f"the release source answered HTTP {response.status_code} for v{version}"
            )
        try:
            assets = {a["name"]: a for a in response.json()["assets"]}
        except (ValueError, KeyError, TypeError):
            raise TailscaleReleaseError(
                f"release v{version} has an unreadable asset list"
            ) from None
        asset = assets.get(asset_name)
        if asset is None:
            raise TailscaleReleaseError(
                f"release v{version} has no asset {asset_name} for this architecture"
            )
        checksums = assets.get(CHECKSUMS_ASSET)
        if checksums is None:
            raise TailscaleReleaseError(f"release v{version} has no {CHECKSUMS_ASSET}")
        listed = self._checksum_of(self._text(checksums), asset_name, version)
        digest = _digest(asset)
        if digest != listed:
            raise TailscaleReleaseError(
                f"{asset_name} of v{version}: the checksum in {CHECKSUMS_ASSET} and the digest "
                "GitHub reports for the asset differ"
            )
        size = asset.get("size")
        url_ = asset.get("browser_download_url")
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
            raise TailscaleReleaseError(f"{asset_name} of v{version} has no usable size")
        if size > self._max_bytes:
            raise TailscaleReleaseError(
                f"{asset_name} of v{version} is {size} bytes, over the {self._max_bytes} cap"
            )
        if not isinstance(url_, str) or not url_.startswith("https://"):
            raise TailscaleReleaseError(f"{asset_name} of v{version} has no https download URL")
        return ReleaseAsset(version, asset_name, url_, size, listed)

    def _text(self, asset: dict[str, Any]) -> str:
        url = asset.get("browser_download_url")
        if not isinstance(url, str) or not url.startswith("https://"):
            raise TailscaleReleaseError(f"{CHECKSUMS_ASSET} has no https download URL")
        data = self._fetch(url, MAX_TEXT_BYTES)
        return data.decode("utf-8", errors="replace")

    @staticmethod
    def _checksum_of(text: str, asset_name: str, version: str) -> str:
        for line in text.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1].lstrip("*") == asset_name:
                value = parts[0].lower()
                if not _is_sha256(value):
                    break
                return value
        raise TailscaleReleaseError(
            f"{CHECKSUMS_ASSET} of v{version} has no entry for {asset_name}"
        )

    def _fetch(self, url: str, limit: int) -> bytes:
        try:
            with self._session.get(url, stream=True, timeout=self._timeout) as response:
                if response.status_code != 200:
                    raise TailscaleReleaseError(f"download answered HTTP {response.status_code}")
                data = bytearray()
                for chunk in response.iter_content(chunk_size=_CHUNK):
                    data.extend(chunk)
                    if len(data) > limit:
                        raise TailscaleReleaseError(f"download is larger than the {limit} byte cap")
                return bytes(data)
        except requests.RequestException as exc:
            raise TailscaleReleaseError(f"download failed: {exc.__class__.__name__}") from None

    def download(self, asset: ReleaseAsset, expected_sha256: str | None = None) -> bytes:
        """Download a build and verify it on this host.

        Args:
            asset: The asset from :meth:`resolve`.
            expected_sha256: The declared ``sha256``, when the resource pins one.

        Returns:
            The build's bytes.

        Raises:
            TailscaleReleaseError: If the download fails, exceeds the cap or its size, or
                its SHA-256 differs from the release's checksum or the declared one.
        """
        data = self._fetch(asset.url, min(asset.size, self._max_bytes))
        actual = hashlib.sha256(data).hexdigest()
        if len(data) != asset.size or actual != asset.sha256:
            raise TailscaleReleaseError(
                f"{asset.name} of v{asset.version}: the download does not match the release "
                f"checksum (got sha256 {actual})"
            )
        if expected_sha256 is not None and actual != expected_sha256.lower():
            raise TailscaleReleaseError(
                f"{asset.name} of v{asset.version}: the download does not match the declared "
                f"sha256 (got {actual})"
            )
        return data


def _digest(asset: dict[str, Any]) -> str:
    digest = asset.get("digest")
    if isinstance(digest, str) and digest.startswith("sha256:") and _is_sha256(digest[7:]):
        return digest[7:]
    raise TailscaleReleaseError(f"{asset.get('name')} has no sha256 digest from the release source")


_DEFAULT: ReleaseSource | None = None
_DEFAULT_LOCK = threading.Lock()


def default_release_source() -> ReleaseSource:
    """Return the process-wide source, so a lookup is made once per version."""
    global _DEFAULT  # one cache per process
    with _DEFAULT_LOCK:
        if _DEFAULT is None:
            _DEFAULT = ReleaseSource()
        return _DEFAULT


__all__ = [
    "ReleaseAsset",
    "ReleaseSource",
    "TailscaleReleaseError",
    "default_release_source",
]
