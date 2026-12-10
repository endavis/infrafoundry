"""One-key edits of SOPS-encrypted files, shared by every writer.

``sops set --value-stdin`` and ``sops unset`` change one key and keep the rest of the file
encrypted. The value travels on stdin, so no key is ever on a command line or in a plaintext
file. ``set_value`` and ``unset_value`` edit a sibling copy and ``os.replace`` it in, so a crash
leaves either the old file or the new one.
"""

from __future__ import annotations

import os
import shutil
import subprocess  # nosec B404  # runs sops with list args
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from infrafoundry.core.exceptions import SecretError

Run = Callable[..., "subprocess.CompletedProcess[Any]"]

TIMEOUT_SECONDS = 60
TEMP_MARK = ".infrafoundry-new"


class SopsEditError(SecretError):
    """A one-key sops edit failed. The message never carries the value."""


def temp_path(path: Path) -> Path:
    """Return the sibling copy ``sops set`` edits; it keeps the extension so sops reads YAML."""
    return path.with_name(path.stem + TEMP_MARK + path.suffix)


def sops_index(segments: Sequence[str | int]) -> str:
    """Build a ``sops set`` index from key segments.

    Args:
        segments: Key segments; an ``int`` or an all-digit string is a list index.

    Returns:
        For example ``["a"]["b"][0]``.
    """
    parts: list[str] = []
    for seg in segments:
        if isinstance(seg, int) or seg.isdigit():
            parts.append(f"[{int(seg)}]")
        else:
            parts.append(f'["{seg}"]')
    return "".join(parts)


def _run_sops(run: Run, argv: list[str], what: str, stdin: str | None) -> None:
    kwargs: dict[str, Any] = {}
    if stdin is not None:
        kwargs["input"] = stdin
    try:
        result = run(
            argv,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
            **kwargs,
        )
    except subprocess.TimeoutExpired as exc:
        raise SopsEditError(f"{what} timed out after {TIMEOUT_SECONDS}s") from exc
    except OSError as exc:
        raise SopsEditError(f"{what} could not run '{argv[0]}': {exc.strerror or exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or "").strip().splitlines()
        raise SopsEditError(
            f"{what} failed (exit {result.returncode})" + (f": {detail[-1]}" if detail else "")
        )


def sops_set(target: Path, index: str, value_json: str, run: Run, *, what: str) -> None:
    """Run ``sops set --value-stdin`` on ``target`` in place.

    Args:
        target: The encrypted file.
        index: A ``sops set`` index.
        value_json: The JSON-encoded value, sent on stdin.
        run: ``subprocess.run`` or a stand-in.
        what: Description used in error messages.

    Raises:
        SopsEditError: If sops fails, times out or cannot run.
    """
    _run_sops(run, ["sops", "set", "--value-stdin", str(target), index], what, value_json)


def sops_unset(target: Path, index: str, run: Run, *, what: str) -> None:
    """Run ``sops unset`` on ``target`` in place.

    Args:
        target: The encrypted file.
        index: A ``sops unset`` index.
        run: ``subprocess.run`` or a stand-in.
        what: Description used in error messages.

    Raises:
        SopsEditError: If sops fails, times out or cannot run.
    """
    _run_sops(run, ["sops", "unset", str(target), index], what, None)


def _edit_copy(path: Path, edit: Callable[[Path], None]) -> None:
    temp = temp_path(path)
    try:
        shutil.copy2(path, temp)
        edit(temp)
        os.replace(temp, path)
    except OSError as exc:
        raise SopsEditError(
            f"could not edit {path.name}: {exc.strerror or exc.__class__.__name__}"
        ) from None
    finally:
        temp.unlink(missing_ok=True)


def set_value(path: Path, index: str, value_json: str, run: Run, *, what: str) -> None:
    """Set one key atomically: copy, ``sops set`` the copy, ``os.replace``.

    Args:
        path: The encrypted file; it must exist.
        index: A ``sops set`` index.
        value_json: The JSON-encoded value.
        run: ``subprocess.run`` or a stand-in.
        what: Description used in error messages.

    Raises:
        SopsEditError: If sops or the file operations fail.
    """
    _edit_copy(path, lambda temp: sops_set(temp, index, value_json, run, what=what))


def unset_value(path: Path, index: str, run: Run, *, what: str) -> None:
    """Remove one key atomically: copy, ``sops unset`` the copy, ``os.replace``.

    Args:
        path: The encrypted file; it must exist.
        index: A ``sops unset`` index.
        run: ``subprocess.run`` or a stand-in.
        what: Description used in error messages.

    Raises:
        SopsEditError: If sops or the file operations fail.
    """
    _edit_copy(path, lambda temp: sops_unset(temp, index, run, what=what))
