"""Unit tests for CLI progress utilities."""

import re
import time
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import patch

from rich.console import Console

from infrafoundry.cli.progress import (
    OperationTimer,
    ProgressTracker,
    format_provider_status,
    format_resource_count,
    operation_status,
    progress_spinner,
    stage_printer,
)


class TestOperationTimer:
    """Tests for the OperationTimer class."""

    def test_timer_basic_usage(self) -> None:
        """Test basic timer start/stop functionality."""
        timer = OperationTimer()
        timer.start()
        time.sleep(0.1)
        timer.stop()

        assert timer.elapsed >= 0.1
        assert timer.elapsed < 0.5

    def test_timer_context_manager(self) -> None:
        """Test timer as context manager."""
        with OperationTimer() as timer:
            time.sleep(0.1)

        assert timer.elapsed >= 0.1
        assert timer.elapsed < 0.5

    def test_timer_elapsed_str_seconds(self) -> None:
        """Test elapsed time string formatting for seconds."""
        timer = OperationTimer()
        timer.start()
        time.sleep(0.1)
        timer.stop()

        elapsed_str = timer.elapsed_str
        assert "s" in elapsed_str
        # Should not have minutes for < 60 seconds
        assert "m" not in elapsed_str

    def test_timer_elapsed_str_minutes(self) -> None:
        """Test elapsed time string formatting for minutes."""
        timer = OperationTimer()
        timer._start_time = time.time() - 125  # 2m 5s ago
        timer._end_time = time.time()

        elapsed_str = timer.elapsed_str
        assert "2m" in elapsed_str
        assert "5s" in elapsed_str

    def test_timer_not_started(self) -> None:
        """Test elapsed time when timer not started."""
        timer = OperationTimer()
        assert timer.elapsed == 0.0
        assert timer.elapsed_str == "0.0s"


class TestProgressTracker:
    """Tests for the ProgressTracker class."""

    def test_tracker_creation(self) -> None:
        """Test progress tracker can be created."""
        tracker = ProgressTracker()
        assert tracker._current_status == ""
        assert tracker._start_time is None

    def test_tracker_with_custom_console(self) -> None:
        """Test progress tracker with custom console."""
        console = Console(force_terminal=True)
        tracker = ProgressTracker(console=console)
        assert tracker._console is console

    def test_tracker_format_elapsed_not_started(self) -> None:
        """Test elapsed formatting when not started."""
        tracker = ProgressTracker()
        assert tracker._format_elapsed() == ""

    def test_tracker_format_elapsed_seconds(self) -> None:
        """Test elapsed formatting for seconds."""
        tracker = ProgressTracker()
        tracker._start_time = time.time() - 30
        elapsed = tracker._format_elapsed()
        assert "30s" in elapsed

    def test_tracker_format_elapsed_minutes(self) -> None:
        """Test elapsed formatting for minutes."""
        tracker = ProgressTracker()
        tracker._start_time = time.time() - 90  # 1m 30s
        elapsed = tracker._format_elapsed()
        assert "1m" in elapsed
        assert "30s" in elapsed


class TestProgressSpinner:
    """Tests for the progress_spinner context manager."""

    def test_spinner_context_manager(self) -> None:
        """Test spinner as context manager."""
        console = Console(force_terminal=True, force_interactive=False)

        with (
            patch.object(ProgressTracker, "start") as mock_start,
            patch.object(ProgressTracker, "stop") as mock_stop,
        ):
            with progress_spinner("Testing...", console=console) as tracker:
                assert tracker is not None

            mock_start.assert_called_once_with("Testing...")
            mock_stop.assert_called_once()

    def test_spinner_with_success_message(self) -> None:
        """Test spinner with success message."""
        console = Console(force_terminal=True, force_interactive=False)

        with (
            patch.object(ProgressTracker, "start"),
            patch.object(ProgressTracker, "stop") as mock_stop,
        ):
            with progress_spinner("Testing...", success_message="Done!", console=console):
                pass

            mock_stop.assert_called_once_with("Done!")


class TestOperationStatus:
    """Tests for the operation_status context manager."""

    def test_operation_status_basic(self) -> None:
        """Test operation_status context manager."""
        console = Console(force_terminal=True, force_interactive=False)

        with (
            patch.object(ProgressTracker, "start") as mock_start,
            patch.object(ProgressTracker, "stop") as mock_stop,
        ):
            with operation_status("Planning", console=console) as tracker:
                assert tracker is not None

            mock_start.assert_called_once_with("Planning...")
            mock_stop.assert_called_once()

    def test_operation_status_handles_exception(self) -> None:
        """Test operation_status handles exceptions."""
        console = Console(force_terminal=True, force_interactive=False)

        with (
            patch.object(ProgressTracker, "start"),
            patch.object(ProgressTracker, "stop") as mock_stop,
        ):
            try:
                with operation_status("Testing", console=console):
                    raise ValueError("Test error")
            except ValueError:
                pass

            mock_stop.assert_called_once()


class TestFormatHelpers:
    """Tests for format helper functions."""

    def test_format_resource_count(self) -> None:
        """Test resource count formatting."""
        result = format_resource_count(3, 10, "Applying")
        assert result == "Applying resource 3/10..."

    def test_format_resource_count_default_action(self) -> None:
        """Test resource count with default action."""
        result = format_resource_count(1, 5)
        assert result == "Processing resource 1/5..."

    def test_format_provider_status(self) -> None:
        """Test provider status formatting."""
        result = format_provider_status("proxmox", "Planning")
        assert result == "Planning proxmox..."

    def test_format_provider_status_default_action(self) -> None:
        """Test provider status with default action."""
        result = format_provider_status("kubernetes")
        assert result == "Processing kubernetes..."


class TestStagePrinter:
    """Tests for stage_printer."""

    def test_line_has_timestamp_offset_and_message(self) -> None:
        lines: list[str] = []
        fixed = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=1)))
        printer = stage_printer(echo=lines.append, now=lambda: fixed)
        printer("device down")
        assert lines == ["[2026-01-02 03:04:05 +0100] device down"]

    def test_prefix_precedes_every_message(self) -> None:
        lines: list[str] = []
        fixed = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
        printer = stage_printer("'router-a': ", echo=lines.append, now=lambda: fixed)
        printer("router down")
        printer("router back up")
        assert lines == [
            "[2026-01-02 03:04:05 +0000] 'router-a': router down",
            "[2026-01-02 03:04:05 +0000] 'router-a': router back up",
        ]

    def test_default_clock_is_local_time_with_offset(self) -> None:
        lines: list[str] = []
        stage_printer(echo=lines.append)("x")
        assert re.match(r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} [+-]\d{4}\] x$", lines[0])
