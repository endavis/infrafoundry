"""Tests for the deprecated ``secret://env_secrets/`` scanner (#1884)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from infrafoundry.core.config.deprecated_secret_uris import find_deprecated_secret_uris

_LOAD = "infrafoundry.core.config.deprecated_secret_uris.load_yaml_with_sops"
OLD = "secret://env_secrets/app-db/password"
NEW = "secret://sops/app-db/password"


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_plain_file_counted_nested_and_in_lists(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "envs/test/settings.yaml",
        f"a: {OLD}\nb:\n  c: {OLD}\n  d:\n    - {OLD}\n    - other\n",
    )
    assert find_deprecated_secret_uris(tmp_path) == [("envs/test/settings.yaml", 3)]


def test_new_prefix_and_clean_files_not_listed(tmp_path: Path) -> None:
    _write(tmp_path, "envs/test/settings.yaml", f"a: {NEW}\n")
    _write(tmp_path, "envs/test/other.yml", "a: 1\n")
    assert find_deprecated_secret_uris(tmp_path) == []


def test_no_envs_dir(tmp_path: Path) -> None:
    assert find_deprecated_secret_uris(tmp_path) == []


def test_encrypted_file_counted_through_decrypt(tmp_path: Path) -> None:
    _write(tmp_path, "envs/test/secrets.yaml", "sops: {}\nENC[AES256_GCM,data]\n")
    with patch(_LOAD, return_value={"x": OLD, "y": OLD}):
        assert find_deprecated_secret_uris(tmp_path) == [("envs/test/secrets.yaml", 2)]


def test_decrypt_failure_and_invalid_yaml_skipped(tmp_path: Path) -> None:
    _write(tmp_path, "envs/test/secrets.yaml", "sops: {}\n")
    _write(tmp_path, "envs/test/bad.yaml", "a: [unclosed\n")
    _write(tmp_path, "envs/test/good.yaml", f"a: {OLD}\n")
    real = find_deprecated_secret_uris

    def fake(path: Path) -> dict[str, object]:
        if path.name == "secrets.yaml":
            raise RuntimeError("cannot decrypt")
        from infrafoundry.core.config.sops import load_yaml_with_sops

        return load_yaml_with_sops(path)

    with patch(_LOAD, side_effect=fake):
        assert real(tmp_path) == [("envs/test/good.yaml", 1)]


def test_result_never_contains_values(tmp_path: Path) -> None:
    _write(tmp_path, "envs/test/settings.yaml", f"a: {OLD}\n")
    flat = repr(find_deprecated_secret_uris(tmp_path))
    assert "app-db" not in flat
    assert "password" not in flat
