"""Tests for the shared one-key sops writer."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import yaml

from infrafoundry.core.sops_edit import (
    SopsEditError,
    set_value,
    sops_index,
    sops_set,
    sops_unset,
    temp_path,
    unset_value,
)
from tests.unit.core.certs.fakes import FakeRun, FakeSopsRun, have_tool

SENTINEL = "sentinel-secret-value-1234"


def test_sops_index_quotes_keys_and_indexes_lists() -> None:
    assert sops_index(["a", "b"]) == '["a"]["b"]'
    assert sops_index(["a", "0"]) == '["a"][0]'
    assert sops_index(["a", 0]) == '["a"][0]'


def test_sops_set_sends_the_value_on_stdin_only(tmp_path: Path) -> None:
    run = FakeRun()
    target = tmp_path / "secrets.yaml"
    sops_set(target, '["a"]', json.dumps(SENTINEL), run, what="writing")
    argv, kwargs = run.calls[0]
    assert argv == ["sops", "set", "--value-stdin", str(target), '["a"]']
    assert SENTINEL not in " ".join(argv)
    assert json.loads(kwargs["input"]) == SENTINEL


def test_sops_unset_passes_no_input(tmp_path: Path) -> None:
    run = FakeRun()
    sops_unset(tmp_path / "s.yaml", '["a"]', run, what="removing")
    assert "input" not in run.calls[0][1]


def test_failures_use_the_what_wording_and_never_the_value(tmp_path: Path) -> None:
    target = tmp_path / "secrets.yaml"
    failing = FakeRun(returncode=3, stderr="boom\nlast line\n")
    with pytest.raises(SopsEditError, match=r"^writing failed \(exit 3\): last line$"):
        sops_set(target, '["a"]', json.dumps(SENTINEL), failing, what="writing")
    timeout = FakeRun()
    timeout.raises = subprocess.TimeoutExpired(["sops"], 60)
    with pytest.raises(SopsEditError, match=r"^writing timed out after 60s$"):
        sops_set(target, '["a"]', json.dumps(SENTINEL), timeout, what="writing")
    missing = FakeRun()
    missing.raises = FileNotFoundError(2, "No such file or directory")
    with pytest.raises(SopsEditError, match="could not run 'sops'") as info:
        sops_set(target, '["a"]', json.dumps(SENTINEL), missing, what="writing")
    assert SENTINEL not in str(info.value)


def test_set_and_unset_replace_the_file_on_success(tmp_path: Path) -> None:
    path = tmp_path / "secrets.yaml"
    path.write_text(json.dumps({"a": {"b": "old"}}))
    set_value(path, '["a"]["c"]', json.dumps("new"), FakeSopsRun(), what="w")
    assert json.loads(path.read_text()) == {"a": {"b": "old", "c": "new"}}
    unset_value(path, '["a"]["b"]', FakeSopsRun(), what="w")
    assert json.loads(path.read_text()) == {"a": {"c": "new"}}
    assert not temp_path(path).exists()


def test_failure_leaves_the_file_identical_and_no_temp(tmp_path: Path) -> None:
    path = tmp_path / "secrets.yaml"
    path.write_text('{"a": 1}')
    before = path.read_bytes()
    with pytest.raises(SopsEditError):
        set_value(path, '["a"]', "2", FakeSopsRun(returncode=1, stderr="no\n"), what="w")
    with pytest.raises(SopsEditError):
        unset_value(path, '["a"]', FakeSopsRun(returncode=1, stderr="no\n"), what="w")
    assert path.read_bytes() == before
    assert not temp_path(path).exists()


@pytest.mark.skipif(
    not (have_tool("sops") and have_tool("age-keygen")), reason="sops and age are not installed"
)
def test_real_sops_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    key_file = tmp_path / "age.key"
    generated = subprocess.run(
        ["age-keygen", "-o", str(key_file)], capture_output=True, text=True, check=True
    )
    recipient = next(
        line.split()[-1]
        for line in (generated.stderr + generated.stdout).splitlines()
        if line.startswith("Public key:")
    )
    (tmp_path / ".sops.yaml").write_text(
        yaml.safe_dump({"creation_rules": [{"path_regex": ".*", "age": recipient}]})
    )
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(key_file))
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "secrets.yaml"
    plain = tmp_path / "plain.yaml"
    plain.write_text("variables: {}\n")
    encrypted = subprocess.run(
        ["sops", "--encrypt", str(plain)], capture_output=True, text=True, check=True
    ).stdout
    path.write_text(encrypted)
    set_value(
        path, sops_index(["variables", "token"]), json.dumps(SENTINEL), subprocess.run, what="w"
    )
    assert SENTINEL not in path.read_text()
    decrypted = subprocess.run(
        ["sops", "--decrypt", str(path)], capture_output=True, text=True, check=True
    ).stdout
    assert yaml.safe_load(decrypted)["variables"]["token"] == SENTINEL
