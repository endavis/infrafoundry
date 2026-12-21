"""Rotation with the real sops and age binaries and throwaway keys (skipped if missing)."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from infrafoundry.core.exceptions import SecretError
from infrafoundry.core.secrets.rotation import SecretsRotator
from infrafoundry.core.secrets.sops_rules import SopsConfig, age_recipients
from tests.unit.core.secrets.rotation_helpers import (
    HAVE_TOOLS,
    SENTINEL,
    Repo,
    build_repo,
    decrypt,
    encrypt,
    make_key,
    snapshot,
)

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(not HAVE_TOOLS, reason="sops and age-keygen are not installed"),
]


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No real key or home directory is reachable from a test."""
    for name in ("SOPS_AGE_KEY", "SOPS_AGE_KEY_FILE", "SOPS_AGE_KEY_CMD"):
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return build_repo(tmp_path)


def test_new_key_file_rotates_everything(repo: Repo, tmp_path: Path) -> None:
    new_key, new_pub = repo.key("new.key")
    old_bytes = repo.old_key.read_bytes()
    plain_before = (repo.env_dir / "plain.yaml").read_bytes()

    result = SecretsRotator(repo.env_dir).rotate(new_key_file=new_key)

    assert result["success"] is True
    assert sorted(result["files_rotated"]) == [
        "packages/web/creds.env",
        "packages/web/secrets.json",
        "secrets.yaml",
    ]
    assert result["outside_files"] == ["../prod/secrets.yaml"]
    assert result["new_public_key"] == new_pub
    assert (repo.env_dir / "plain.yaml").read_bytes() == plain_before
    assert repo.old_key.read_bytes() == old_bytes
    for rel in ("secrets.yaml", "packages/web/secrets.json", "packages/web/creds.env"):
        path = repo.env_dir / rel
        assert age_recipients(path) == [new_pub]
        assert decrypt(path, repo.old_key).returncode != 0
        out = decrypt(path, new_key)
        assert out.returncode == 0 and SENTINEL in out.stdout
    prod = repo.root / "envs" / "prod" / "secrets.yaml"
    assert age_recipients(prod) == [new_pub]
    text = repo.sops_config.read_text(encoding="utf-8")
    assert text.startswith("# keep this comment\n")
    assert new_pub in text and repo.old_pub not in text
    assert result["backup_path"] and Path(result["backup_path"]).is_dir()


def test_generate_new_key_stores_key_outside_repo(repo: Repo, tmp_path: Path) -> None:
    result = SecretsRotator(repo.env_dir).rotate(generate_new_key=True)

    key = Path(result["new_key_file"])
    assert key.is_file()
    assert not key.resolve().is_relative_to(repo.root.resolve())
    assert key.resolve().is_relative_to((tmp_path / "home").resolve())
    if sys.platform != "win32":
        assert stat.S_IMODE(key.stat().st_mode) == 0o600
    out = decrypt(repo.env_dir / "secrets.yaml", key)
    assert out.returncode == 0 and SENTINEL in out.stdout
    assert decrypt(repo.env_dir / "secrets.yaml", repo.old_key).returncode != 0


def test_other_recipients_are_kept(tmp_path: Path) -> None:
    repo = build_repo(tmp_path, recipients_both=True)
    new_key, new_pub = repo.key("new.key")

    SecretsRotator(repo.env_dir).rotate(new_key_file=new_key)

    path = repo.env_dir / "secrets.yaml"
    assert set(age_recipients(path) or []) == {repo.other_pub, new_pub}
    assert decrypt(path, repo.other_key).returncode == 0
    assert decrypt(path, repo.old_key).returncode != 0
    rule = SopsConfig.load(repo.sops_config).rules[0]
    assert set(rule.recipients) == {repo.other_pub, new_pub}


def test_files_option_leaves_the_rest_listed(repo: Repo) -> None:
    new_key, new_pub = repo.key("new.key")
    rotator = SecretsRotator(repo.env_dir)

    result = rotator.rotate(new_key_file=new_key, file_patterns=["secrets.yaml"])

    assert result["files_rotated"] == ["secrets.yaml"]
    assert sorted(result["left_behind"]) == ["packages/web/creds.env", "packages/web/secrets.json"]
    assert age_recipients(repo.env_dir / "packages" / "web" / "secrets.json") == [repo.old_pub]

    # The documented follow-up finishes the job; the finished file is skipped.
    again = rotator.rotate(new_key_file=new_key)
    assert again["already_done"] == ["secrets.yaml"]
    assert age_recipients(repo.env_dir / "packages" / "web" / "secrets.json") == [new_pub]


def test_files_pattern_matching_nothing_is_refused(repo: Repo) -> None:
    new_key, _ = repo.key("new.key")
    before = snapshot(repo.root)

    with pytest.raises(SecretError, match="matches no SOPS file"):
        SecretsRotator(repo.env_dir).rotate(new_key_file=new_key, file_patterns=["plain.yaml"])

    assert snapshot(repo.root) == before


def test_no_backup_removes_the_backup(repo: Repo) -> None:
    new_key, _ = repo.key("new.key")

    result = SecretsRotator(repo.env_dir).rotate(new_key_file=new_key, keep_backup=False)

    assert result["backup_path"] == ""
    assert not (repo.root / "envs" / ".secrets_backups").exists() or not any(
        (repo.root / "envs" / ".secrets_backups").iterdir()
    )


def test_no_verify_still_checks_recipients(repo: Repo) -> None:
    new_key, new_pub = repo.key("new.key")

    result = SecretsRotator(repo.env_dir).rotate(new_key_file=new_key, verify=False)

    assert result["success"] is True
    assert age_recipients(repo.env_dir / "secrets.yaml") == [new_pub]


def test_dry_run_plan_changes_and_creates_nothing(repo: Repo, tmp_path: Path) -> None:
    before = snapshot(tmp_path)

    plan = SecretsRotator(repo.env_dir).plan(generate_new_key=True)

    assert {p.path.name for p in plan.to_rotate} == {"secrets.yaml", "secrets.json", "creds.env"}
    assert [p.path.name for p in plan.outside] == ["secrets.yaml"]
    assert plan.old_public == repo.old_pub
    assert snapshot(tmp_path) == before
    assert not (tmp_path / "home" / ".infrafoundry").exists()


def test_old_key_from_environment_variable(repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:
    moved = repo.old_key.parent.parent.parent.parent / "keys" / "moved.key"
    moved.parent.mkdir(parents=True, exist_ok=True)
    os.replace(repo.old_key, moved)
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(moved))
    new_key, new_pub = repo.key("new.key")

    SecretsRotator(repo.env_dir).rotate(new_key_file=new_key)

    assert age_recipients(repo.env_dir / "secrets.yaml") == [new_pub]


def test_file_for_neither_key_is_refused_before_any_change(repo: Repo, tmp_path: Path) -> None:
    stranger = tmp_path / "keys" / "stranger.key"
    stranger_pub = make_key(stranger)
    foreign_config = repo.env_dir / "foreign.sops.yaml"
    foreign_config.write_text(f"creation_rules:\n  - age: {stranger_pub}\n", encoding="utf-8")
    target = repo.env_dir / "foreign.yaml"
    target.write_text("a: b\n", encoding="utf-8")
    encrypt(foreign_config, target)
    foreign_config.unlink()
    new_key, _ = repo.key("new.key")
    before = snapshot(tmp_path)

    with pytest.raises(SecretError, match="neither the old nor the new key"):
        SecretsRotator(repo.env_dir).rotate(new_key_file=new_key)

    assert snapshot(tmp_path) == before


def test_failure_during_swap_restores_everything(
    repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infrafoundry.core.secrets import rotation

    real = rotation._atomic_write
    calls = {"n": 0}

    def flaky(path: Path, data: bytes, mode: int | None) -> None:
        calls["n"] += 1
        if calls["n"] == 3:
            raise OSError("disk full")
        real(path, data, mode)

    monkeypatch.setattr(rotation, "_atomic_write", flaky)
    new_key, _ = repo.key("new.key")
    before = snapshot(tmp_path)

    with pytest.raises(SecretError, match="every file was restored"):
        SecretsRotator(repo.env_dir).rotate(new_key_file=new_key)

    after = snapshot(tmp_path)
    assert after == before
    assert not any(".infrafoundry-rotate-" in k for k in after)


def test_generated_key_removed_when_rotation_fails(
    repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infrafoundry.core.secrets import rotation

    real = rotation._atomic_write
    state = {"fail": True}

    def writer(path: Path, data: bytes, mode: int | None) -> None:
        if state["fail"]:
            state["fail"] = False
            raise OSError("disk full")
        real(path, data, mode)

    monkeypatch.setattr(rotation, "_atomic_write", writer)
    with pytest.raises(SecretError):
        SecretsRotator(repo.env_dir).rotate(generate_new_key=True)

    keys = tmp_path / "home" / ".infrafoundry" / "age-keys"
    assert not keys.exists() or list(keys.iterdir()) == []
    assert age_recipients(repo.env_dir / "secrets.yaml") == [repo.old_pub]


def test_keyboard_interrupt_restores(
    repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infrafoundry.core.secrets import rotation

    real = rotation._atomic_write
    state = {"n": 0}

    def writer(path: Path, data: bytes, mode: int | None) -> None:
        state["n"] += 1
        if state["n"] == 2:
            raise KeyboardInterrupt
        real(path, data, mode)

    monkeypatch.setattr(rotation, "_atomic_write", writer)
    new_key, _ = repo.key("new.key")
    before = snapshot(tmp_path)

    with pytest.raises(KeyboardInterrupt):
        SecretsRotator(repo.env_dir).rotate(new_key_file=new_key)

    after = {k: v for k, v in snapshot(tmp_path).items() if ".secrets_backups" not in k}
    assert after == before


def test_failed_verification_restores(repo: Repo, tmp_path: Path) -> None:
    """A new key file whose private key does not match its listed recipient cannot verify."""
    new_key, _ = repo.key("new.key")
    rotator = SecretsRotator(repo.env_dir)
    original_sops = rotator._sops_stdout
    seen = {"n": 0}

    def tampered(argv: list[str], key_file: Path, what: str) -> bytes:
        out = original_sops(argv, key_file, what)
        if "--decrypt" in argv and key_file == new_key:
            seen["n"] += 1
            return out + b"x"
        return out

    rotator._sops_stdout = tampered  # type: ignore[method-assign]
    before = snapshot(tmp_path)

    with pytest.raises(SecretError, match="differs from the original"):
        rotator.rotate(new_key_file=new_key)

    after = {k: v for k, v in snapshot(tmp_path).items() if ".secrets_backups" not in k}
    assert after == before


def test_generated_key_inside_repo_is_refused(repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(repo.root))
    before = snapshot(repo.root)

    with pytest.raises(SecretError, match="inside the configuration repository"):
        SecretsRotator(repo.env_dir).rotate(generate_new_key=True)

    assert snapshot(repo.root) == before
    assert not (repo.root / ".infrafoundry").exists()


def test_kept_backup_is_not_rotated_by_a_later_run(repo: Repo) -> None:
    kept = repo.root / "envs" / ".secrets_backups" / "backup_old" / "secrets.yaml"
    kept.parent.mkdir(parents=True)
    kept.write_bytes((repo.env_dir / "secrets.yaml").read_bytes())
    new_key, _ = repo.key("new.key")

    result = SecretsRotator(repo.env_dir).rotate(new_key_file=new_key)

    assert result["outside_files"] == ["../prod/secrets.yaml"]
    assert age_recipients(kept) == [repo.old_pub]


def test_multi_document_and_tagged_yaml_are_rotated(repo: Repo) -> None:
    multi = repo.env_dir / "multi.yaml"
    multi.write_text("a: one\n---\nb: two\n", encoding="utf-8")
    encrypt(repo.sops_config, multi)
    new_key, new_pub = repo.key("new.key")

    result = SecretsRotator(repo.env_dir).rotate(new_key_file=new_key)

    assert "multi.yaml" in result["files_rotated"]
    assert result["unreadable"] == []
    assert age_recipients(multi) == [new_pub]
    assert decrypt(multi, repo.old_key).returncode != 0
    assert "one" in decrypt(multi, new_key).stdout


def test_run_interrupted_before_the_config_swap_is_finished_by_the_next_run(repo: Repo) -> None:
    new_key, new_pub = repo.key("new.key")
    old_config = repo.sops_config.read_bytes()
    prod = repo.root / "envs" / "prod" / "secrets.yaml"
    old_prod = prod.read_bytes()
    SecretsRotator(repo.env_dir).rotate(new_key_file=new_key)
    # A killed run: the environment's files were swapped, the rest was not.
    repo.sops_config.write_bytes(old_config)
    prod.write_bytes(old_prod)

    result = SecretsRotator(repo.env_dir).rotate(new_key_file=new_key)

    assert result["files_rotated"] == []
    assert result["outside_files"] == ["../prod/secrets.yaml"]
    assert SopsConfig.load(repo.sops_config).rules[0].recipients == (new_pub,)
    assert age_recipients(prod) == [new_pub]


def test_config_only_run_finishes_and_then_nothing_is_left(repo: Repo) -> None:
    new_key, new_pub = repo.key("new.key")
    old_config = repo.sops_config.read_bytes()
    SecretsRotator(repo.env_dir).rotate(new_key_file=new_key)
    repo.sops_config.write_bytes(old_config)

    result = SecretsRotator(repo.env_dir).rotate(new_key_file=new_key)
    again = SecretsRotator(repo.env_dir).rotate(new_key_file=new_key)

    assert result["files_rotated"] == result["outside_files"] == []
    assert result["config_files"] == ["../../.sops.yaml"]
    assert SopsConfig.load(repo.sops_config).rules[0].recipients == (new_pub,)
    assert again["config_files"] == []
