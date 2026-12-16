"""The restore skips the SELinux xattr and any extra ``exclude_xattrs`` (#1980)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.providers.kubernetes.restore.jobs import restore_script
from infrafoundry.providers.kubernetes.restore.spec import (
    RestoreSpec,
    restore_spec,
    restore_spec_errors,
)

from .restore_fake import backup_resources

pytestmark = pytest.mark.unit

SNAPSHOT_ID = "a" * 64


def spec_for(**restore: Any) -> RestoreSpec:
    resources = backup_resources(**restore)
    return restore_spec(resources[0], resources)


def restore_line(spec: RestoreSpec) -> str:
    return next(
        line
        for line in restore_script(spec, SNAPSHOT_ID).splitlines()
        if line.startswith("restic restore")
    )


def test_default_excludes_selinux_xattr() -> None:
    assert restore_line(spec_for()) == (
        'restic restore "$src" --target /data --exclude-xattr security.selinux'
    )


def test_extra_patterns_are_appended_and_quoted() -> None:
    line = restore_line(spec_for(exclude_xattrs=["user.*", "a b;c"]))
    assert line.endswith(
        "--exclude-xattr security.selinux --exclude-xattr 'user.*' --exclude-xattr 'a b;c'"
    )


def test_duplicate_selinux_is_not_repeated() -> None:
    line = restore_line(spec_for(exclude_xattrs=["security.selinux", "user.x"]))
    assert line.count("security.selinux") == 1
    assert line.endswith("--exclude-xattr user.x")


def test_valid_list_parses() -> None:
    assert spec_for(exclude_xattrs=["user.x"]).exclude_xattrs == ("user.x",)
    assert spec_for().exclude_xattrs == ()


@pytest.mark.parametrize("value", ["security.selinux", [""], [1], {"a": "b"}])
def test_invalid_exclude_xattrs_is_reported(value: Any) -> None:
    resources = backup_resources(exclude_xattrs=value)
    found = restore_spec_errors(resources[0], resources)
    assert any("exclude_xattrs must be a list of non-empty strings" in m for m in found), found
