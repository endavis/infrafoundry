"""Tie the apply to the plan the operator approved (#2083).

``ApprovedRun`` exists only for a run in which a question was answered (``infra apply`` and
``infra rollback to`` without ``--auto-approve``). It holds a random per-run key, what was
approved per provider and runner, and whether this run has already changed something. The
key never leaves the process: fingerprints are HMACs under it, so a changed secret changes
the fingerprint without the value appearing anywhere.
"""

from __future__ import annotations

import dataclasses
import enum
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import shutil
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import PurePath
from typing import TYPE_CHECKING, Any

from infrafoundry.core.result_types import PlanResult

if TYPE_CHECKING:
    from pathlib import Path

logger = logging.getLogger(__name__)

#: Directory name, under ``<output_dir>/<env>``, that holds the saved Terraform plans of a run.
APPROVED_PLAN_DIRNAME = ".approved-plan"

#: Dataclass fields left out of a fingerprint: raw live rows carry counters and status that
#: change on their own (only the OPNsense ``Live*`` classes have one).
_SKIPPED_FIELDS = frozenset({"raw"})

_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9_.-]")


def _canonical(value: Any) -> Any:  # one branch per supported type
    """Return a JSON-serializable, order-independent form of *value*.

    Raises:
        TypeError: For a type that has no stable form. A ``repr`` fallback would carry memory
            addresses and never match twice, so it is refused. The message names the type only.
    """
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, enum.Enum):
        return {"__enum__": type(value).__name__, "value": _canonical(value.value)}
    if isinstance(value, bytes | bytearray):
        return {"__bytes__": bytes(value).hex()}
    if isinstance(value, PurePath):
        return {"__path__": value.as_posix()}
    if isinstance(
        value,
        ipaddress.IPv4Address
        | ipaddress.IPv6Address
        | ipaddress.IPv4Network
        | ipaddress.IPv6Network
        | ipaddress.IPv4Interface
        | ipaddress.IPv6Interface,
    ):
        return {"__ip__": str(value)}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            "__dataclass__": type(value).__name__,
            "fields": {
                f.name: _canonical(getattr(value, f.name))
                for f in dataclasses.fields(value)
                if f.name not in _SKIPPED_FIELDS
            },
        }
    if isinstance(value, Mapping):
        pairs = [[_canonical(k), _canonical(v)] for k, v in value.items()]
        return {"__map__": sorted(pairs, key=_sort_key)}
    if isinstance(value, set | frozenset):
        return {"__set__": sorted((_canonical(v) for v in value), key=_sort_key)}
    if isinstance(value, list | tuple):
        return [_canonical(v) for v in value]
    raise TypeError(f"cannot fingerprint a value of type {type(value).__name__}")


def _sort_key(canonical: Any) -> str:
    return json.dumps(canonical, sort_keys=True, separators=(",", ":"))


def plan_fingerprint(key: bytes, material: Any) -> str:
    """Return the keyed digest of *material*, the data an apply would write.

    Supports dataclasses (a field named ``raw`` is skipped), mappings, lists and tuples (order
    kept), sets (sorted), enums, bytes, paths, IP objects and primitives. The same material
    and key give the same digest; a different value or key does not.

    Args:
        key: The per-run key (:attr:`ApprovedRun.key`).
        material: What would be written.

    Returns:
        A hexadecimal HMAC-SHA256. It reveals nothing about the values it covers.

    Raises:
        TypeError: If the material holds a type with no stable form.
    """
    payload = json.dumps(_canonical(material), sort_keys=True, separators=(",", ":"))
    return hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()


def sorted_material(items: Iterable[Any]) -> list[Any]:
    """Return *items* in a stable order, for material whose order carries no meaning.

    The order is that of the canonical form, so two plans that list the same entries in a
    different order give the same fingerprint.

    Raises:
        TypeError: If an entry holds a type with no stable form.
    """
    return sorted(items, key=lambda item: _sort_key(_canonical(item)))


def with_fingerprint(
    result: PlanResult, key: bytes | None, material: Callable[[], Any]
) -> PlanResult:
    """Add the plan's fingerprint to *result* when a per-run key was given.

    Args:
        result: The runner's successful plan result.
        key: The ``plan_key`` keyword the runner got, or None.
        material: Builds what an apply would write; called only with a key.

    Returns:
        *result* with a ``fingerprint``; unchanged without a key; a failed result when the
        material holds a type that cannot be fingerprinted or cannot be read. A plan that
        cannot be compared must not be approved, so the plan fails rather than going on.
    """
    if key is None:
        return result
    try:
        result["fingerprint"] = plan_fingerprint(key, material())
    except (TypeError, OSError) as exc:
        logger.warning("plan cannot be fingerprinted: %s", type(exc).__name__)
        return PlanResult(
            success=False, error=f"the plan cannot be fingerprinted ({type(exc).__name__})"
        )
    return result


@dataclass(frozen=True)
class ApprovedPlan:
    """What was approved for one runner of one provider.

    Attributes:
        fingerprint: The plan's fingerprint.
        plan_file: Saved plan file the apply can use as is, or None.
        skipped: The runner had nothing to run, and will have nothing at apply time.
    """

    fingerprint: str
    plan_file: str | None = None
    skipped: bool = False


class ApprovedRun:
    """The approval of one run and what it has done since."""

    def __init__(
        self, approve: Callable[[], bool], plan_dir: Path, key: bytes | None = None
    ) -> None:
        """Create the approval of a run.

        Nothing is written until a runner asks for a plan file.

        Args:
            approve: Asks the operator; False is a no.
            plan_dir: The directory for saved plans. This object creates and removes exactly
                this directory.
            key: The per-run key; random when omitted.
        """
        self._approve = approve
        self._plan_dir = plan_dir
        self._key = key if key is not None else secrets.token_bytes(32)
        self._created = False
        self._plans: dict[str, dict[str, ApprovedPlan]] = {}
        self.run_changed = False
        """True once this run has changed, or may have changed, something."""
        self.applied: list[str] = []
        """Providers this run applied, in order."""
        self.planned_deletes: dict[str, set[str]] = {}
        """Resource names per provider the current plan deletes or replaces."""
        self.config_digest: str | None = None
        """Digest of the configuration taken before the plan."""
        self.declined_by: BaseException | None = None
        """The exception a renewed question raised, which counted as a no."""
        self.config_check: Callable[[], None] | None = None
        """Raises ``PlanChangedError`` when the configuration changed since the plan."""

    def __repr__(self) -> str:
        """Never show the key."""
        return f"ApprovedRun(run_changed={self.run_changed}, applied={self.applied})"

    @property
    def key(self) -> bytes:
        """The per-run key. Never log, store or print it."""
        return self._key

    @property
    def plan_dir(self) -> Path:
        """The directory for saved plans."""
        return self._plan_dir

    def begin(self) -> None:
        """Remove a plan directory a killed run left behind.

        Safe because the caller holds the environment lock. Only what this feature writes is
        removed: a link (never followed), or a directory holding nothing but saved plans and
        the ``.gitignore``. Anything else at the path is left for the operator.
        """
        self._remove_dir()

    def _is_ours(self, path: Path) -> bool:
        """Whether *path* is a directory this feature made: only plan files and a .gitignore."""
        try:
            return all(
                entry.is_file()
                and not entry.is_symlink()
                and (entry.name == ".gitignore" or entry.name.endswith(".tfplan"))
                for entry in path.iterdir()
            )
        except OSError:
            return False

    def _remove_dir(self, *, created: bool = False) -> None:
        """Remove the plan directory without following a symlink.

        Args:
            created: This object made the directory, so whatever is in it goes.
        """
        path = self._plan_dir
        try:
            if path.is_symlink() or path.is_file():
                path.unlink()
            elif path.is_dir():
                if created or self._is_ours(path):
                    shutil.rmtree(path)
                else:
                    logger.warning("Not removing %s: it holds files this tool did not write", path)
        except OSError as exc:
            logger.warning("Could not remove the saved plans in %s: %s", path, exc)

    def _ensure_dir(self) -> None:
        if self._created:
            return
        self._remove_dir()
        self._plan_dir.parent.mkdir(parents=True, exist_ok=True)
        self._plan_dir.mkdir(mode=0o700)
        self._created = True
        self._plan_dir.chmod(0o700)  # mkdir's mode is masked by the umask
        (self._plan_dir / ".gitignore").write_text("*\n", encoding="utf-8")

    def plan_options(self, provider: str, tool: str, *, saves_plan: bool) -> dict[str, Any]:
        """Return the keyword arguments a runner's ``plan`` takes for this run.

        Args:
            provider: Provider id.
            tool: Runner name.
            saves_plan: The runner can save its plan to a file (Terraform, OpenTofu).

        Returns:
            ``plan_key``, and ``plan_out`` for a runner that saves its plan. The file is
            created empty with mode 0600 in a 0700 directory.
        """
        options: dict[str, Any] = {"plan_key": self._key}
        if saves_plan:
            self._ensure_dir()
            path = (
                self._plan_dir
                / f"{_UNSAFE_NAME.sub('_', provider)}-{_UNSAFE_NAME.sub('_', tool)}.tfplan"
            )
            if not path.exists():
                os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            options["plan_out"] = str(path)
        return options

    def remember(self, provider: str, tool: str, result: Mapping[str, Any]) -> None:
        """Keep what a runner's plan approved. A result without a fingerprint is not kept."""
        fingerprint = result.get("fingerprint")
        if not isinstance(fingerprint, str):
            return
        plan_file = result.get("plan_file")
        self._plans.setdefault(provider, {})[tool] = ApprovedPlan(
            fingerprint=fingerprint,
            plan_file=plan_file if isinstance(plan_file, str) else None,
            skipped=bool(result.get("skipped")),
        )

    def remembered(self, provider: str) -> dict[str, ApprovedPlan]:
        """Return the approved plans of a provider by runner name."""
        return dict(self._plans.get(provider, {}))

    def ask(self) -> bool:
        """Ask the operator again, after something was applied.

        Any exception the question raises (``click.Abort`` on Ctrl-C or end of input) is a no;
        it is kept in :attr:`declined_by` so the caller can chain it.
        """
        self.declined_by = None
        try:
            return bool(self._approve())
        except Exception as exc:
            self.declined_by = exc
            return False

    def check_config(self) -> None:
        """Stop the run when the configuration changed since the plan was made.

        Raises:
            PlanChangedError: If :attr:`config_check` finds a change.
        """
        if self.config_check is not None:
            self.config_check()

    def cleanup(self) -> None:
        """Remove the plan directory this object created. Safe to call more than once."""
        if not self._created:
            return
        self._created = False
        self._remove_dir(created=True)
