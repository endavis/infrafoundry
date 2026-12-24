"""``SnapshotService`` (#2107): support probe, create-and-confirm, name building."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from infrafoundry.core.exceptions import APIError
from infrafoundry.providers.opnsense.services.snapshots import SnapshotService, snapshot_name
from tests.helpers.opnsense_upgrade import FakeBox

pytestmark = pytest.mark.unit


def _service(box: FakeBox) -> SnapshotService:
    service = SnapshotService(MagicMock())
    service.system_client = box  # type: ignore[assignment]
    return service


@pytest.mark.parametrize(
    ("supported", "expected"),
    [(True, True), ("1", True), ("true", True), (False, False), ("0", False), (None, False)],
)
def test_supported_fails_closed(supported: object, expected: bool) -> None:
    assert _service(FakeBox("fw", [], supported=supported)).supported() is expected


def test_supported_false_for_a_reply_that_is_not_an_object() -> None:
    service = SnapshotService(MagicMock())
    client = MagicMock()
    client.snapshots_supported.return_value = ["x"]
    service.system_client = client
    assert service.supported() is False


def test_create_confirms_through_search() -> None:
    box = FakeBox("fw", [])
    assert _service(box).create("snap-a") == "snap-a"
    assert box.snapshots == ["snap-a"]


def test_create_fails_when_the_snapshot_is_not_listed() -> None:
    box = FakeBox("fw", [], snapshot_listed=False)
    with pytest.raises(APIError, match="does not list snapshot snap-a"):
        _service(box).create("snap-a")


def test_create_fails_when_the_add_is_rejected() -> None:
    client = MagicMock()
    client.add_snapshot.return_value = {"result": "failed"}
    service = SnapshotService(MagicMock())
    service.system_client = client
    with pytest.raises(APIError):
        service.create("snap-a")
    client.search_snapshots.assert_not_called()


def test_names_ignores_malformed_rows() -> None:
    client = MagicMock()
    client.search_snapshots.return_value = {"rows": [{"name": "a"}, {"x": 1}, "junk"]}
    service = SnapshotService(MagicMock())
    service.system_client = client
    assert service.names() == ["a"]
    client.search_snapshots.return_value = {"rows": "nope"}
    assert service.names() == []


def test_snapshot_name_uses_utc_and_safe_characters() -> None:
    local = datetime(2026, 7, 1, 12, 30, 5, tzinfo=timezone(timedelta(hours=2)))
    name = snapshot_name("26.7", local)
    assert name == "infrafoundry-pre-26_7-20260701T103005Z"
    assert re.fullmatch(r"[A-Za-z0-9._-]+", snapshot_name("26 .7/x", datetime.now(UTC)))
