"""ScriptHandler hands scripts absolute directories, whatever the cwd (#2098)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from infrafoundry.core.events.context import EventContext
from infrafoundry.core.events.handlers.script import ScriptHandler
from infrafoundry.core.events.types import EventType

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="runs a POSIX shell script that changes to /"
)

_SCRIPT = (
    "#!/bin/sh\n"
    "cd /\n"
    'printf "%s|%s|%s" "$INFRAFOUNDRY_PACKAGE_DIR" "$INFRAFOUNDRY_BLUEPRINT_DIR" '
    '"$INFRAFOUNDRY_CONFIG_DIR" > "$OUT_FILE"\n'
)


def _run(tmp_path: Path, config_base_dir: Path, **config: str) -> list[str]:
    script = tmp_path / "probe.sh"
    script.write_text(_SCRIPT)
    script.chmod(0o755)
    out = tmp_path / "out.txt"
    handler = ScriptHandler(
        {"script": str(script), "env": {"OUT_FILE": str(out)}, **config},
        config_base_dir=config_base_dir,
    )
    context = EventContext(event_type=EventType.AFTER_APPLY, environment="dev")
    result = handler.execute(context)
    assert result.success, result.reason
    return out.read_text().split("|")


def test_relative_directories_become_absolute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "cfg" / "envs" / "dev").mkdir(parents=True)
    (tmp_path / "bp").mkdir()
    (tmp_path / "pkg").mkdir()
    monkeypatch.chdir(tmp_path)

    package, blueprint, config_dir = _run(
        tmp_path, Path("cfg"), _package_dir="pkg", _blueprint_dir="bp"
    )

    assert Path(package) == tmp_path / "pkg"
    assert Path(blueprint) == tmp_path / "bp"
    assert Path(config_dir) == tmp_path / "cfg" / "envs" / "dev"
    assert all(Path(v).is_absolute() for v in (package, blueprint, config_dir))


def test_relative_config_base_dir_gives_an_absolute_env_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "cfg" / "envs" / "dev").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)

    _package, _blueprint, config_dir = _run(tmp_path, Path("cfg"))

    assert Path(config_dir) == tmp_path / "cfg" / "envs" / "dev"


def test_absolute_package_dir_is_passed_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "cfg" / "envs" / "dev").mkdir(parents=True)
    package_dir = tmp_path / "x" / ".." / "pkg"
    monkeypatch.chdir(tmp_path)

    package, _blueprint, _config_dir = _run(tmp_path, Path("cfg"), _package_dir=str(package_dir))

    assert package == str(package_dir)
