"""Unit tests for the 'state' CLI commands."""

import sqlite3
import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from click.testing import CliRunner

from infrafoundry.cli.main import main
from infrafoundry.core.orchestrator import Orchestrator
from infrafoundry.core.state import StateManager


@pytest.fixture
def cli_runner() -> CliRunner:
    """Fixture for invoking CLI commands."""
    return CliRunner()


@pytest.fixture
def mock_orchestrator(tmp_path: Path) -> Mock:
    """Mock orchestrator with a mock state manager."""
    mock_state_manager = Mock(spec=StateManager)
    # Explicitly mock engine and engine.url
    mock_state_manager.engine = Mock()
    mock_state_manager.engine.url = Mock()
    mock_state_manager.engine.url.drivername = "sqlite"
    mock_state_manager.engine.url.database = str(tmp_path / ".infrafoundry" / "state.db")

    # Ensure the mock state db path exists for testing copy operations
    (tmp_path / ".infrafoundry").mkdir(exist_ok=True)
    with sqlite3.connect(tmp_path / ".infrafoundry" / "state.db") as conn:
        conn.execute("CREATE TABLE deployments (id INTEGER PRIMARY KEY, env TEXT)")
        conn.execute("INSERT INTO deployments (env) VALUES ('test')")
    conn.close()

    mock_orchestrator = Mock(spec=Orchestrator)
    mock_orchestrator.state_manager = mock_state_manager
    return mock_orchestrator


def test_state_backup_basic(cli_runner: CliRunner, mock_orchestrator: Mock, tmp_path: Path) -> None:
    """A backup is a readable SQLite copy of the state database, named in the output."""
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["state", "backup", "-o", str(tmp_path)])

    assert result.exit_code == 0
    (written,) = tmp_path.glob("infrafoundry_state_*.db")
    assert "State database backed up to:" in result.output
    assert written.name in result.output.replace("\n", "")
    with sqlite3.connect(written) as conn:
        assert conn.execute("SELECT env FROM deployments").fetchall() == [("test",)]
    conn.close()


def test_state_backup_with_generated(
    cli_runner: CliRunner, mock_orchestrator: Mock, tmp_path: Path
) -> None:
    """Test state backup including generated directory."""
    with cli_runner.isolated_filesystem() as td:
        cwd = Path(td)
        # Create a mock generated directory in the current working directory (isolated)
        (cwd / "generated").mkdir()
        (cwd / "generated" / "file.txt").touch()

        with (
            patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator),
            patch("shutil.make_archive", return_value="archive-name.tar.gz") as mock_make_archive,
        ):
            # Use tmp_path for output to keep it separate, or use cwd
            result = cli_runner.invoke(main, ["state", "backup", "-o", str(tmp_path), "-g"])

            assert result.exit_code == 0
            assert "State database backed up to:" in result.output
            assert "'generated/' directory archived to:" in result.output
            assert "archive-name.tar.gz" in result.output
            mock_make_archive.assert_called_once()
            # Check root_dir and base_dir arguments for make_archive
            # Path.cwd() inside the command will match cwd here
            assert str(cwd) == mock_make_archive.call_args[1]["root_dir"]
            assert mock_make_archive.call_args[1]["base_dir"] == "generated"


def test_state_backup_state_db_not_found(
    cli_runner: CliRunner, mock_orchestrator: Mock, tmp_path: Path
) -> None:
    """Test state backup when state.db file does not exist."""
    # Remove the mocked state.db file
    (tmp_path / ".infrafoundry" / "state.db").unlink()

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["state", "backup", "-o", str(tmp_path)])

        assert result.exit_code == 1
        assert "Nothing was backed up" in result.output
        assert "was not found" in result.output
        assert not list(tmp_path.glob("infrafoundry_state_*"))


def test_state_backup_output_dir_creation(
    cli_runner: CliRunner, mock_orchestrator: Mock, tmp_path: Path
) -> None:
    """Test state backup creates output directory if it doesn't exist."""
    non_existent_dir = tmp_path / "non_existent_backup_dir"
    assert not non_existent_dir.exists()

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["state", "backup", "-o", str(non_existent_dir)])

        assert result.exit_code == 0
        assert non_existent_dir.is_dir()  # Assert directory was created


def test_state_backup_failure(
    cli_runner: CliRunner, mock_orchestrator: Mock, tmp_path: Path
) -> None:
    """Test state backup handles copy failure gracefully."""
    with (
        patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator),
        patch(
            "infrafoundry.cli.commands.state.state._sqlite_backup",
            side_effect=OSError("Permission denied"),
        ),
    ):
        result = cli_runner.invoke(main, ["state", "backup", "-o", str(tmp_path)])

        assert result.exit_code == 1  # Expect failure
        assert "State backup failed: Permission denied" in result.output


def test_state_backup_non_sqlite(
    cli_runner: CliRunner, mock_orchestrator: Mock, tmp_path: Path
) -> None:
    """Test state backup with non-SQLite database (e.g., PostgreSQL)."""
    mock_orchestrator.state_manager.engine.url.drivername = "postgresql"

    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["state", "backup", "-o", str(tmp_path)])

        assert result.exit_code == 1
        assert "Nothing was backed up" in result.output
        assert "not a local SQLite database" in result.output
        assert "pg_dump" in result.output
        assert not list(tmp_path.glob("infrafoundry_state_*"))


def test_state_backup_default_dir_is_backups_next_to_db(
    cli_runner: CliRunner, mock_orchestrator: Mock, tmp_path: Path
) -> None:
    """Without -o the backup lands in <db parent>/backups, not the cwd."""
    db_parent = tmp_path / ".infrafoundry"
    with cli_runner.isolated_filesystem() as td:
        with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
            result = cli_runner.invoke(main, ["state", "backup"])

        assert result.exit_code == 0
        backups = list((db_parent / "backups").glob("infrafoundry_state_*"))
        assert len(backups) == 1
        assert list(Path(td).iterdir()) == []


def test_state_backup_output_dir_overrides_default(
    cli_runner: CliRunner, mock_orchestrator: Mock, tmp_path: Path
) -> None:
    """-o wins over the default and the default directory is not created."""
    target = tmp_path / "custom"
    with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
        result = cli_runner.invoke(main, ["state", "backup", "-o", str(target)])

    assert result.exit_code == 0
    assert len(list(target.glob("infrafoundry_state_*"))) == 1
    assert not (tmp_path / ".infrafoundry" / "backups").exists()


def test_state_backup_dot_restores_cwd_behavior(
    cli_runner: CliRunner, mock_orchestrator: Mock, tmp_path: Path
) -> None:
    """-o . writes the backup into the current directory."""
    with cli_runner.isolated_filesystem() as td:
        with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
            result = cli_runner.invoke(main, ["state", "backup", "-o", "."])

        assert result.exit_code == 0
        assert len(list(Path(td).glob("infrafoundry_state_*"))) == 1
        assert not (tmp_path / ".infrafoundry" / "backups").exists()


def test_state_backup_generated_archive_goes_to_default_dir(
    cli_runner: CliRunner, mock_orchestrator: Mock, tmp_path: Path
) -> None:
    """-g without -o puts the archive next to the DB backup in the backups dir."""
    backups = (tmp_path / ".infrafoundry" / "backups").resolve()
    with cli_runner.isolated_filesystem() as td:
        (Path(td) / "generated").mkdir()
        (Path(td) / "generated" / "file.txt").touch()
        with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
            result = cli_runner.invoke(main, ["state", "backup", "-g"])

        assert result.exit_code == 0
        assert len(list(backups.glob("infrafoundry_state_*"))) == 1
        assert len(list(backups.glob("infrafoundry_generated_*.tar.gz"))) == 1
        assert sorted(p.name for p in Path(td).iterdir()) == ["generated"]


def test_state_backup_non_sqlite_default_creates_no_directory(
    cli_runner: CliRunner, mock_orchestrator: Mock, tmp_path: Path
) -> None:
    """Non-SQLite with the default fails and creates no backups directory."""
    mock_orchestrator.state_manager.engine.url.drivername = "postgresql"
    with cli_runner.isolated_filesystem() as td:
        with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
            result = cli_runner.invoke(main, ["state", "backup"])

        assert result.exit_code == 1
        assert "Nothing was backed up" in result.output
        assert list(Path(td).iterdir()) == []
    assert not (tmp_path / ".infrafoundry" / "backups").exists()


def test_state_backup_names_the_archive_it_wrote(
    cli_runner: CliRunner, mock_orchestrator: Mock, tmp_path: Path
) -> None:
    """The reported archive exists, and is not named ``.tar.tar.gz``."""
    out = tmp_path / "out"
    with cli_runner.isolated_filesystem() as td:
        (Path(td) / "generated").mkdir()
        (Path(td) / "generated" / "file.txt").write_text("x")
        with patch("infrafoundry.cli.main._get_orchestrator", return_value=mock_orchestrator):
            result = cli_runner.invoke(main, ["state", "backup", "-o", str(out), "-g"])

    assert result.exit_code == 0
    (archive,) = out.glob("infrafoundry_generated_*")
    assert archive.name.endswith(".tar.gz")
    assert ".tar.tar" not in archive.name
    assert archive.name in result.output.replace("\n", "")


def test_copy_state_db_leaves_nothing_behind_when_the_copy_fails(tmp_path: Path) -> None:
    """A source that is not a SQLite database leaves no backup, partial or reserved file."""
    from infrafoundry.cli.commands.state.state import copy_state_db

    src = tmp_path / "src.db"
    src.write_bytes(b"this is not a sqlite database" * 10)
    out = tmp_path / "out"
    out.mkdir()

    with pytest.raises(sqlite3.DatabaseError):
        copy_state_db(src, out, "20260101_000000")

    assert list(out.iterdir()) == []


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file mode bits")
def test_copy_state_db_keeps_the_file_mode_of_the_database(tmp_path: Path) -> None:
    """A database only its owner can read gets a backup only its owner can read."""
    from infrafoundry.cli.commands.state.state import copy_state_db

    src = tmp_path / "src.db"
    sqlite3.connect(src).close()
    src.chmod(0o600)
    out = tmp_path / "out"
    out.mkdir()

    copied = copy_state_db(src, out, "20260101_000000")

    assert copied.stat().st_mode & 0o777 == 0o600


def test_copy_state_db_includes_uncheckpointed_wal_writes_and_leaves_the_source_alone(
    tmp_path: Path,
) -> None:
    """The backup holds a write that is still in the write-ahead log, as a plain copy would not."""
    from infrafoundry.cli.commands.state.state import copy_state_db

    src = tmp_path / "src.db"
    writer = sqlite3.connect(src)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute("CREATE TABLE t (v TEXT)")
    writer.execute("INSERT INTO t VALUES ('in-wal')")
    writer.commit()
    before = src.read_bytes()
    out = tmp_path / "out"
    out.mkdir()
    try:
        copied = copy_state_db(src, out, "20260101_000000")
        assert src.read_bytes() == before
    finally:
        writer.close()

    with sqlite3.connect(copied) as conn:
        assert conn.execute("SELECT v FROM t").fetchall() == [("in-wal",)]
    conn.close()
    assert [p.name for p in out.iterdir()] == [copied.name]
