"""Shared builders and the in-memory AIQUM fake for the AIQUM provider tests.

Documentation values only: ``cluster1``, ``aiqum.example.com``, 192.0.2.x.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from infrafoundry.core.config.models import EnvironmentConfig
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers._netapp.aiqum import AiqumAPIError
from infrafoundry.providers.aiqum.components.manager import AiqumManager
from infrafoundry.providers.aiqum.settings import AiqumSettings

PASSWORD = "pw-cluster-example-not-secret"
ADDRESS = "192.0.2.80"

SETTINGS = AiqumSettings(
    host="aiqum.example.com",
    username="umadmin-example",
    password="pw-aiqum-example-not-secret",
    fingerprint="a" * 64,
    api_spec_dir=Path("/spec-example"),
)

RAW_SETTINGS: dict[str, Any] = {
    "host": "aiqum.example.com",
    "username": "secret://env_secrets/aiqum/username",
    "password": "secret://env_secrets/aiqum/password",
    "tls_fingerprint": "AB:" * 31 + "AB",
}


def record(
    name: str = "cluster1",
    *,
    address: str = ADDRESS,
    key: str | None = None,
    status: str = "ok",
    operation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build an AIQUM cluster data source record."""
    row: dict[str, Any] = {
        "key": key or f"key-{name}",
        "name": name,
        "address": address,
        "status": status,
        "status_message": "example message",
    }
    if operation is not None:
        row["operation"] = operation
    return row


def source(resource_name: str = "cluster1-aiqum", /, **config: Any) -> ResourceConfig:
    """Build an ``admin.datasources.cluster`` resource; defaults match ``record()``."""
    values: dict[str, Any] = {
        "address": ADDRESS,
        "name": "cluster1",
        "password": "package.ontap_password",
    }
    values.update(config)
    return ResourceConfig(
        name=resource_name,
        type="admin.datasources.cluster",
        provider="aiqum",
        config={k: v for k, v in values.items() if v is not None},
    )


def make_env(
    settings: dict[str, Any] | None = None, secrets: dict[str, Any] | None = None
) -> EnvironmentConfig:
    """Build an EnvironmentConfig with AIQUM provider settings."""
    return EnvironmentConfig(
        name="test",
        provider_settings={"aiqum": settings} if settings is not None else {},
        secrets=secrets or {},
    )


class FakeClock:
    """A clock the fake sleep advances, so waits take no real time."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class FakeAiqumService:
    """A stateful stand-in for AIQUM: writes change what the next read returns."""

    def __init__(
        self,
        rows: list[dict[str, Any]] | None = None,
        *,
        delete_polls: int = 0,
        fail_delete: bool = False,
        conflict: bool = False,
        fail_add: bool = False,
        delete_status: int | None = None,
        delete_error: Exception | None = None,
        add_errors: list[Exception] | None = None,
        land_on_error: bool = False,
        landed_row: dict[str, Any] | None = None,
        list_errors: list[Exception] | None = None,
    ) -> None:
        self.rows: list[dict[str, Any]] = list(rows or [])
        self.calls: list[tuple[str, str]] = []
        self.added: list[dict[str, Any]] = []
        self.delete_polls = delete_polls
        self.fail_delete = fail_delete
        self.conflict = conflict
        self.fail_add = fail_add
        self.delete_status = delete_status
        self.delete_error = delete_error
        self.add_errors: list[Exception] = list(add_errors or [])
        """One error per ``add_cluster_source`` call, first call first, then it succeeds."""
        self.land_on_error = land_on_error
        """The create takes effect although AIQUM answers with an error."""
        self.landed_row = landed_row
        """With ``land_on_error``, the row the failed create leaves (default: a healthy one)."""
        self.list_errors: list[Exception] = list(list_errors or [])
        """One error per ``list_cluster_sources`` call, first call first, then it succeeds."""
        self.events: list[str] = []
        """Every add attempt, and every list and delete after the first one, in order."""
        self.add_attempts = 0
        self.countdown: dict[str, int] = {}
        self.reads = 0

    def list_cluster_sources(self) -> list[dict[str, Any]]:
        if self.add_attempts:  # the events and list errors start at the first create
            self.events.append("list")
            if self.list_errors:
                raise self.list_errors.pop(0)
        self.reads += 1
        for key in list(self.countdown):
            self.countdown[key] -= 1
            if self.countdown[key] < 0:
                self.rows = [r for r in self.rows if r["key"] != key]
                del self.countdown[key]
        return copy.deepcopy(self.rows)

    def add_cluster_source(self, *, address: str, username: str, password: str, port: int) -> bool:
        if self.fail_add:
            raise AiqumAPIError("AIQUM rejected the request (HTTP 500): boom")
        self.add_attempts += 1
        self.events.append("add")
        if self.add_errors:
            error = self.add_errors.pop(0)
            if self.land_on_error:
                landed = self.landed_row or record(f"added-{address}", address=address)
                self.rows.append(landed)
                if "operation" in landed:  # a deletion AIQUM finishes after delete_polls reads
                    self.countdown[landed["key"]] = self.delete_polls
            raise error
        self.calls.append(("add", address))
        self.added.append(
            {"address": address, "username": username, "password": password, "port": port}
        )
        if self.conflict:
            return False
        self.rows.append(record(f"added-{address}", address=address))
        return True

    def delete_cluster_source(self, key: str) -> None:
        self.calls.append(("delete", key))
        self.events.append("delete")
        if self.delete_error is not None:
            raise self.delete_error
        if self.delete_status is not None:
            raise AiqumAPIError("AIQUM rejected the request (HTTP error): boom", self.delete_status)
        if self.fail_delete:
            raise AiqumAPIError("AIQUM rejected the request (HTTP 500): boom")
        row = next(r for r in self.rows if r["key"] == key)
        if self.delete_polls:
            row["operation"] = {"type": "deletion", "state": "in_progress"}
            self.countdown[key] = self.delete_polls
        else:
            self.rows = [r for r in self.rows if r["key"] != key]

    @property
    def writes(self) -> list[str]:
        return [c[0] for c in self.calls]


def manager_for(
    fake: FakeAiqumService,
    tmp_path: Path,
    *,
    reachable: bool | Callable[[str, int], bool] = True,
    clock: FakeClock | None = None,
    **options: Any,
) -> AiqumManager:
    """Build a manager that talks to the fake, with a fake clock and a canned probe."""
    clock = clock or FakeClock()
    probe = reachable if callable(reachable) else (lambda _a, _p: reachable)
    return AiqumManager(
        tmp_path,
        lambda _settings: fake,
        probe=probe,
        password_resolver=lambda _env, _resource, _ref: PASSWORD,
        sleep=clock.sleep,
        clock=clock,
        **options,
    )


@pytest.fixture(autouse=True)
def _settings_loader() -> Iterator[None]:
    """Serve ``SETTINGS`` to every manager instead of reading a config repository."""
    with patch("infrafoundry.providers.aiqum.components.manager.load_settings") as loader:
        loader.return_value = SETTINGS
        yield


@pytest.fixture
def fake() -> FakeAiqumService:
    """An AIQUM that holds one healthy data source."""
    return FakeAiqumService([record()])
