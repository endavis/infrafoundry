"""Rotation logic with a fake sops/age runner, so it runs without either binary."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.exceptions import SecretError
from infrafoundry.core.secrets import rotation
from infrafoundry.core.secrets.age_key_manager import environment_age_key_file, public_keys
from infrafoundry.core.secrets.rotation import SecretsRotator
from infrafoundry.core.secrets.sops_rules import age_recipients, age_recipients_of_text

pytestmark = pytest.mark.unit

OLD = "age1oldoldoldoldoldoldoldoldoldoldoldoldoldoldoldoldoldoldoldsq9z4k"
NEW = "age1newnewnewnewnewnewnewnewnewnewnewnewnewnewnewnewnewnewnewhr8x2m"
OTHER = "age1otherotherotherotherotherotherotherotherotherotherotherotherxy7w3n"

BODY = (
    "k: ENC[AES256_GCM,data:abc,tag:def,type:str]\n"
    "sops:\n    age:\n{age}    mac: ENC[AES256_GCM,data:m]\n"
)


def sops_text(*recipients: str) -> str:
    age = "".join(f"        - recipient: {r}\n          enc: x\n" for r in recipients)
    return BODY.format(age=age)


class FakeRun:
    """Stands in for subprocess.run for age-keygen and sops."""

    def __init__(self, pubs: dict[str, str]) -> None:
        self.pubs = pubs  # key file name -> public key line(s)
        self.calls: list[list[str]] = []
        self.fail_rotate_at: int | None = None
        self.rotated = 0
        self.decrypt_ok_for_old = False
        self.garble_decrypt = False

    def __call__(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[Any]:
        self.calls.append(argv)
        text = kwargs.get("text", False)

        def done(out: str = "", code: int = 0, err: str = "") -> subprocess.CompletedProcess[Any]:
            if text:
                return subprocess.CompletedProcess(argv, code, out, err)
            return subprocess.CompletedProcess(argv, code, out.encode(), err.encode())

        tool = Path(argv[0]).name
        if tool == "age-keygen" and argv[1] == "-y":
            name = Path(argv[2]).name
            return done(self.pubs[name]) if name in self.pubs else done("", 1, "no such file")
        if tool == "age-keygen" and argv[1] == "-o":
            Path(argv[2]).write_text("AGE-SECRET-KEY-FAKE\n", encoding="utf-8")
            self.pubs[Path(argv[2]).name] = NEW
            return done("", 0, "Public key: " + NEW)
        if argv[1] == "rotate":
            self.rotated += 1
            if self.fail_rotate_at == self.rotated:
                return done("", 1, "boom")
            file = Path(argv[-1])
            recips = [
                r for r in age_recipients(file) or [] if r != argv[argv.index("--rm-age") + 1]
            ]
            if "--add-age" in argv:
                recips.append(argv[argv.index("--add-age") + 1])
            return done(sops_text(*recips))
        if argv[1] == "--decrypt":
            key = Path(kwargs["env"]["SOPS_AGE_KEY_FILE"]).name
            pub = self.pubs[key]
            recips = age_recipients(Path(argv[2])) or []
            if pub not in recips:
                return done("", 1, "cannot decrypt")
            return done("plain" + ("x" if self.garble_decrypt and pub == NEW else ""))
        raise AssertionError(argv)


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("SOPS_AGE_KEY", "SOPS_AGE_KEY_FILE", "SOPS_AGE_KEY_CMD"):
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "repo"
        (self.root / ".git").mkdir(parents=True)
        self.dir = self.root / "envs" / "dev"
        (self.dir / "pkg").mkdir(parents=True)
        (self.dir / "age.key").write_text("AGE-SECRET-KEY-OLD\n")
        self.new_key = tmp_path / "keys" / "new.key"
        self.new_key.parent.mkdir()
        self.new_key.write_text("AGE-SECRET-KEY-NEW\n")
        self.config = self.root / ".sops.yaml"
        self.config.write_text(f"# c\ncreation_rules:\n  - path_regex: .*\n    age: {OLD}\n")
        self.a = self.dir / "secrets.yaml"
        self.b = self.dir / "pkg" / "secrets.yaml"
        self.a.write_text(sops_text(OLD, OTHER))
        self.b.write_text(sops_text(OLD))
        (self.dir / "plain.yaml").write_text("x: 1\n")
        self.run = FakeRun({"age.key": OLD, "new.key": NEW})

    def rotator(self, tmp_path: Path) -> SecretsRotator:
        return SecretsRotator(self.dir, run=self.run, key_dir=tmp_path / "home" / "keys")

    def snapshot(self) -> dict[str, bytes]:
        return {
            str(p): p.read_bytes()
            for p in sorted(self.root.rglob("*"))
            if p.is_file() and ".secrets_backups" not in str(p)
        }


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def test_success_rewrites_files_and_config(env: Env, tmp_path: Path) -> None:
    result = env.rotator(tmp_path).rotate(new_key_file=env.new_key)

    assert sorted(result["files_rotated"]) == ["pkg/secrets.yaml", "secrets.yaml"]
    assert set(age_recipients(env.a) or []) == {OTHER, NEW}
    assert age_recipients(env.b) == [NEW]
    assert env.config.read_text() == f"# c\ncreation_rules:\n  - path_regex: .*\n    age: {NEW}\n"
    assert (env.dir / "plain.yaml").read_text() == "x: 1\n"
    assert (env.dir / "age.key").read_text() == "AGE-SECRET-KEY-OLD\n"
    assert Path(result["backup_path"]).is_dir()
    assert not any(".infrafoundry-rotate-" in p.name for p in env.root.rglob("*"))


@pytest.mark.parametrize("failing", [1, 2])
def test_failure_at_nth_rotate_changes_nothing(env: Env, tmp_path: Path, failing: int) -> None:
    env.run.fail_rotate_at = failing
    before = env.snapshot()

    with pytest.raises(SecretError, match="Secrets rotation failed"):
        env.rotator(tmp_path).rotate(new_key_file=env.new_key)

    assert env.snapshot() == before


def test_failed_decrypt_check_changes_nothing(env: Env, tmp_path: Path) -> None:
    env.run.garble_decrypt = True
    before = env.snapshot()

    with pytest.raises(SecretError, match="differs from the original"):
        env.rotator(tmp_path).rotate(new_key_file=env.new_key)

    assert env.snapshot() == before


def test_no_verify_skips_decrypt_checks_but_not_recipient_checks(env: Env, tmp_path: Path) -> None:
    env.run.garble_decrypt = True

    env.rotator(tmp_path).rotate(new_key_file=env.new_key, verify=False)

    assert not any("--decrypt" in call for call in env.run.calls)
    assert age_recipients(env.b) == [NEW]


def test_wrong_recipients_from_sops_are_refused(env: Env, tmp_path: Path) -> None:
    original = env.run.__call__

    def wrong(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[Any]:
        if argv[1] == "rotate":
            return subprocess.CompletedProcess(argv, 0, sops_text(OLD).encode(), b"")
        return original(argv, **kwargs)

    before = env.snapshot()
    rotator = SecretsRotator(env.dir, run=wrong)

    with pytest.raises(SecretError, match="wrong recipients"):
        rotator.rotate(new_key_file=env.new_key)

    assert env.snapshot() == before


def test_swap_failure_restores_files_config_and_removes_generated_key(
    env: Env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = rotation._atomic_write
    count = {"n": 0}

    def writer(path: Path, data: bytes, mode: int | None) -> None:
        count["n"] += 1
        if count["n"] == 3:  # the .sops.yaml write
            raise OSError("disk full")
        real(path, data, mode)

    monkeypatch.setattr(rotation, "_atomic_write", writer)
    before = env.snapshot()

    with pytest.raises(SecretError, match="every file was restored"):
        env.rotator(tmp_path).rotate(generate_new_key=True)

    assert env.snapshot() == before
    assert not list((tmp_path / "home" / "keys").glob("*.key"))


def test_failed_restore_keeps_generated_key_and_says_so(
    env: Env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = rotation._atomic_write
    state = {"n": 0}

    def writer(path: Path, data: bytes, mode: int | None) -> None:
        state["n"] += 1
        if state["n"] >= 2:
            raise OSError("disk gone")
        real(path, data, mode)

    monkeypatch.setattr(rotation, "_atomic_write", writer)

    with pytest.raises(SecretError, match="restore FAILED") as info:
        env.rotator(tmp_path).rotate(generate_new_key=True)

    assert "generated key is kept" in str(info.value)
    assert list((tmp_path / "home" / "keys").glob("*.key"))


def test_refusals_create_no_key_and_change_nothing(env: Env, tmp_path: Path) -> None:
    (env.dir / "age.key").unlink()
    before = env.snapshot()

    with pytest.raises(SecretError, match="No old age key"):
        env.rotator(tmp_path).rotate(generate_new_key=True)

    assert env.snapshot() == before
    assert not (tmp_path / "home" / "keys").exists()


def test_parameter_errors(env: Env, tmp_path: Path) -> None:
    rotator = env.rotator(tmp_path)
    with pytest.raises(SecretError, match="Must specify either"):
        rotator.rotate()
    with pytest.raises(SecretError, match="Cannot specify both"):
        rotator.rotate(new_key_file=env.new_key, generate_new_key=True)
    with pytest.raises(SecretError, match="not found"):
        rotator.rotate(new_key_file=tmp_path / "missing.key")


def test_old_key_with_two_listed_identities_is_refused(env: Env, tmp_path: Path) -> None:
    env.run.pubs["age.key"] = f"{OLD}\n{OTHER}"

    with pytest.raises(SecretError, match="several keys"):
        env.rotator(tmp_path).rotate(new_key_file=env.new_key)


def test_new_key_file_with_two_identities_is_refused(env: Env, tmp_path: Path) -> None:
    env.run.pubs["new.key"] = f"{NEW}\n{OTHER}"

    with pytest.raises(SecretError, match="exactly one"):
        env.rotator(tmp_path).rotate(new_key_file=env.new_key)


def test_no_sops_files_is_refused(env: Env, tmp_path: Path) -> None:
    env.a.unlink()
    env.b.unlink()

    with pytest.raises(SecretError, match="No encrypted files found"):
        env.rotator(tmp_path).rotate(new_key_file=env.new_key)


def test_environment_age_key_prefers_env_dir(env: Env, tmp_path: Path, monkeypatch: Any) -> None:
    other = tmp_path / "other.key"
    other.write_text("x")
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(other))

    assert environment_age_key_file(env.dir) == env.dir / "age.key"
    (env.dir / "age.key").unlink()
    assert environment_age_key_file(env.dir) == other
    monkeypatch.delenv("SOPS_AGE_KEY_FILE")
    assert environment_age_key_file(env.dir) is None


class TestPublicKeys:
    def test_one_key_per_identity(self, tmp_path: Path) -> None:
        run = FakeRun({"k": f"{OLD}\n{OTHER}\n"})
        assert public_keys(tmp_path / "k", run) == [OLD, OTHER]
        assert run.calls[0][1] == "-y"

    def test_empty_output_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(SecretError, match="No age identity"):
            public_keys(tmp_path / "k", FakeRun({"k": "\n"}))

    def test_failure_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(SecretError, match="Failed to extract public key"):
            public_keys(tmp_path / "k", FakeRun({}))

    def test_age_keygen_missing(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("shutil.which", lambda name: None)
        with pytest.raises(SecretError, match="age-keygen not found"):
            public_keys(tmp_path / "k", FakeRun({}))


class TestGenerateAgeKey:
    def test_reads_the_public_key_with_dash_y(self, env: Env, tmp_path: Path) -> None:
        key = tmp_path / "gen" / "new.key"

        pub = env.rotator(tmp_path).generate_age_key(key)

        assert pub == NEW and key.is_file()
        assert [c[1] for c in env.run.calls] == ["-o", "-y"]

    def test_existing_file_is_refused(self, env: Env, tmp_path: Path) -> None:
        with pytest.raises(SecretError, match="already exists"):
            env.rotator(tmp_path).generate_age_key(env.new_key)

    def test_generation_failure(self, env: Env, tmp_path: Path) -> None:
        def failing(argv: list[str], **kwargs: Any) -> Any:
            raise subprocess.CalledProcessError(1, argv, stderr="error")

        rotator = SecretsRotator(env.dir, run=failing)
        with pytest.raises(SecretError, match="Failed to generate age key"):
            rotator.generate_age_key(tmp_path / "x.key")


def test_ciphertext_that_cannot_be_judged_is_reported(tmp_path: Path) -> None:
    env = Env(tmp_path)
    broken = env.dir / "broken.yaml"
    broken.write_text("a: ENC[AES256_GCM,data:x]\n  b: : [\n", encoding="utf-8")

    result = SecretsRotator(env.dir, run=env.run).rotate(new_key_file=env.new_key)

    assert result["unreadable"] == ["broken.yaml"]
    assert "broken.yaml" not in result["files_rotated"]


def test_oversized_file_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = Env(tmp_path)
    big = env.dir / "big.yaml"
    big.write_text(sops_text(OLD) + "# " + "x" * 4000 + "\n", encoding="utf-8")
    monkeypatch.setattr("infrafoundry.core.secrets.sops_rules.MAX_FILE_BYTES", 3000)

    result = SecretsRotator(env.dir, run=env.run).rotate(new_key_file=env.new_key)

    assert result["unreadable"] == ["big.yaml"]


def test_rules_that_keep_the_old_key_are_reported(tmp_path: Path) -> None:
    env = Env(tmp_path)
    env.config.write_text(
        "creation_rules:\n"
        f"  - path_regex: envs/dev/.*\n    age: {OLD}\n"
        f"  - path_regex: envs/.*\n    age: {OLD}\n",
        encoding="utf-8",
    )
    nested = env.dir / "empty"
    nested.mkdir()
    (nested / ".sops.yaml").write_text(f"creation_rules:\n  - age: {OLD}\n", encoding="utf-8")

    result = SecretsRotator(env.dir, run=env.run).rotate(new_key_file=env.new_key)

    assert result["config_files"] == ["../../.sops.yaml"]
    assert result["rules_left"] == ["../../.sops.yaml (rule 1)", "empty/.sops.yaml (rule 0)"]


def test_unknown_yaml_tags_do_not_hide_a_sops_file() -> None:
    text = "role: !Ref Something\nitems: !Sub [a, b]\nmap: !Map {k: v}\n" + sops_text(OLD)

    assert age_recipients_of_text(text) == [OLD]
