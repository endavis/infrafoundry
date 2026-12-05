"""Restic snapshot parsing, selection and checks (#1749)."""

from __future__ import annotations

import json

import pytest

from infrafoundry.providers.kubernetes.restore.snapshots import (
    check_snapshot_path,
    parse_snapshots,
    select_snapshot,
)
from infrafoundry.providers.kubernetes.restore.spec import RestoreError

from .restore_fake import OLDER_ID, SNAPSHOT_ID, make_snapshot, snapshot_json

pytestmark = pytest.mark.unit


def test_parse_orders_oldest_first_and_reads_fields() -> None:
    parsed = parse_snapshots(snapshot_json(SNAPSHOT_ID, OLDER_ID))
    assert [s.id for s in parsed] == [SNAPSHOT_ID, OLDER_ID]  # times follow the argument order
    assert parsed[0].paths == ("/tmp/snap",) and parsed[0].tags == ("nightly",)
    assert parsed[0].size == 1000 and parsed[0].short_id == SNAPSHOT_ID[:8]


def test_parse_tolerates_log_noise_and_missing_size() -> None:
    entry = {"id": "ab" * 32, "time": "2026-01-01T00:00:00Z", "paths": ["/p"]}
    text = "repository opened\n" + json.dumps([entry]) + "\n"
    parsed = parse_snapshots(text)
    assert parsed[0].size is None and parsed[0].hostname == "" and parsed[0].tags == ()


@pytest.mark.parametrize("text", ["", "not json", '{"id": "x"}', "line\n[broken"])
def test_parse_rejects_unreadable_output(text: str) -> None:
    with pytest.raises(RestoreError) as info:
        parse_snapshots(text)
    assert info.value.step == "list-snapshots"


def test_select_latest_full_id_and_prefix() -> None:
    snaps = parse_snapshots(snapshot_json(OLDER_ID, SNAPSHOT_ID))
    assert select_snapshot(snaps, "latest").id == SNAPSHOT_ID
    assert select_snapshot(snaps, OLDER_ID).id == OLDER_ID
    assert select_snapshot(snaps, SNAPSHOT_ID[:6]).id == SNAPSHOT_ID


def test_select_rejects_unknown_ambiguous_short_and_empty() -> None:
    snaps = [make_snapshot("abc1" + "0" * 60), make_snapshot("abc2" + "0" * 60)]
    with pytest.raises(RestoreError, match="no snapshot matches"):
        select_snapshot(snaps, "abc")  # shorter than the minimum prefix
    snaps = [make_snapshot("abcd1" + "0" * 59), make_snapshot("abcd2" + "0" * 59)]
    with pytest.raises(RestoreError, match="ambiguous"):
        select_snapshot(snaps, "abcd")
    with pytest.raises(RestoreError, match="no snapshot matches"):
        select_snapshot(snaps, "ff")
    with pytest.raises(RestoreError, match="no matching snapshot"):
        select_snapshot([], "latest")


def test_check_path_accepts_the_path_or_a_parent() -> None:
    check_snapshot_path(make_snapshot(paths=("/tmp/snap",)), "/tmp/snap")
    check_snapshot_path(make_snapshot(paths=("/tmp",)), "/tmp/snap")


def test_check_path_rejects_other_paths() -> None:
    with pytest.raises(RestoreError, match="does not contain /tmp/snap"):
        check_snapshot_path(make_snapshot(paths=("/tmp/snapshots",)), "/tmp/snap")
    with pytest.raises(RestoreError, match="holds: nothing"):
        check_snapshot_path(make_snapshot(paths=()), "/tmp/snap")
