"""Unit tests for PolicyChecker."""

from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from rich.console import Console

from infrafoundry.core.events import EventType
from infrafoundry.core.exceptions import PolicyError
from infrafoundry.core.policy import PolicyEngine
from infrafoundry.core.policy.models import PolicyLevel, PolicyType, PolicyViolation
from infrafoundry.core.policy_checker import PolicyChecker


def _violation(level: PolicyLevel) -> PolicyViolation:
    return PolicyViolation(
        policy_name="test-policy",
        policy_type=PolicyType.REQUIRED_TAGS,
        level=level,
        resource_name="res1",
        provider="test",
        message="violation",
    )


def test_policy_checker_passes_when_no_violations() -> None:
    policy_engine = MagicMock()
    policy_engine.evaluate_resources.return_value = []
    event_manager = MagicMock()
    console = Console(file=StringIO(), force_terminal=False)

    checker = PolicyChecker(policy_engine, event_manager, console)
    passed, violations = checker.check("dev", [])

    assert passed is True
    assert violations == []
    event_manager.emit_event.assert_any_call(
        EventType.POLICY_CHECK_STARTED, "dev", {"resource_count": 0}
    )
    event_manager.emit_event.assert_any_call(
        EventType.POLICY_CHECK_PASSED, "dev", {"violations": 0}
    )


def test_policy_checker_warns_without_failing() -> None:
    policy_engine = MagicMock()
    policy_engine.evaluate_resources.return_value = [_violation(PolicyLevel.WARNING)]
    event_manager = MagicMock()
    console = Console(file=StringIO(), force_terminal=False)

    checker = PolicyChecker(policy_engine, event_manager, console)
    passed, violations = checker.check("dev", [{"name": "r"}])

    assert passed is True
    assert violations and violations[0].level is PolicyLevel.WARNING
    event_manager.emit_event.assert_any_call(
        EventType.POLICY_VIOLATION,
        "dev",
        {
            "policy": "test-policy",
            "resource": "res1",
            "level": "warning",
            "message": "violation",
        },
    )
    event_manager.emit_event.assert_any_call(
        EventType.POLICY_CHECK_PASSED, "dev", {"violations": 1}
    )


def test_policy_checker_enforce_errors_raises() -> None:
    policy_engine = MagicMock()
    policy_engine.load_errors = []
    policy_engine.unevaluable_policies.return_value = []
    policy_engine.policies = [MagicMock()]
    policy_engine.evaluate_resources.return_value = [_violation(PolicyLevel.ERROR)]
    event_manager = MagicMock()
    console = Console(file=StringIO(), force_terminal=False)

    checker = PolicyChecker(policy_engine, event_manager, console)

    try:
        checker.check("dev", [{"name": "r"}], enforce=True)
    except Exception as exc:
        assert "Policy check failed" in str(exc)
        assert "--skip-policies" not in str(exc)
        assert "--enforce-policies" in str(exc)
    else:
        raise AssertionError("Expected exception not raised")

    event_manager.emit_event.assert_any_call(
        EventType.POLICY_VIOLATION,
        "dev",
        {
            "policy": "test-policy",
            "resource": "res1",
            "level": "error",
            "message": "violation",
        },
    )
    event_manager.emit_event.assert_any_call(
        EventType.POLICY_CHECK_FAILED, "dev", {"errors": 1, "warnings": 0}
    )


def _real_checker(policy_dir: Path) -> tuple[PolicyChecker, MagicMock, StringIO]:
    out = StringIO()
    events = MagicMock()
    checker = PolicyChecker(
        PolicyEngine(policy_dir), events, Console(file=out, force_terminal=False, width=300)
    )
    return checker, events, out


def _write(policy_dir: Path, name: str, text: str) -> None:
    policy_dir.mkdir(exist_ok=True)
    (policy_dir / name).write_text(text, encoding="utf-8")


def test_enforce_refuses_a_policy_file_that_failed_to_load(tmp_path: Path) -> None:
    """A broken file must not count as 'all policies passed' (#2041)."""
    policies = tmp_path / "policies"
    _write(policies, "broken.yaml", "invalid: yaml: content:\n  bad indentation")
    checker, events, _ = _real_checker(policies)

    with pytest.raises(PolicyError, match=r"broken\.yaml"):
        checker.check("dev", [], enforce=True)

    events.emit_event.assert_not_called()


def test_enforce_refuses_a_bad_policy_structure(tmp_path: Path) -> None:
    policies = tmp_path / "policies"
    _write(policies, "naming.yaml", "policies:\n  - description: no name or type\n")
    checker, events, _ = _real_checker(policies)

    with pytest.raises(PolicyError, match=r"naming\.yaml"):
        checker.check("dev", [], enforce=True)

    events.emit_event.assert_not_called()


def test_without_enforce_a_broken_file_still_only_warns(tmp_path: Path) -> None:
    policies = tmp_path / "policies"
    _write(policies, "broken.yaml", "invalid: yaml: content:\n  bad indentation")
    checker, _, _ = _real_checker(policies)

    passed, violations = checker.check("dev", [])

    assert passed is True
    assert violations == []


def test_enforce_refuses_a_policy_type_without_an_evaluator(tmp_path: Path) -> None:
    policies = tmp_path / "policies"
    _write(
        policies,
        "regions.yaml",
        "policies:\n  - name: eu-only\n    type: allowed_regions\n"
        "    rules:\n      allowed: [eu-1]\n",
    )
    checker, events, _ = _real_checker(policies)

    with pytest.raises(PolicyError, match="eu-only"):
        checker.check("dev", [], enforce=True)

    events.emit_event.assert_not_called()


def test_enforce_ignores_a_policy_without_evaluator_of_another_environment(
    tmp_path: Path,
) -> None:
    policies = tmp_path / "policies"
    _write(
        policies,
        "regions.yaml",
        "policies:\n  - name: eu-only\n    type: allowed_regions\n"
        "    environments: [prod]\n    rules:\n      allowed: [eu-1]\n",
    )
    checker, _, _ = _real_checker(policies)

    passed, _ = checker.check("dev", [], enforce=True)

    assert passed is True


def test_enforce_without_any_policies_warns_with_the_searched_directory(
    tmp_path: Path,
) -> None:
    missing = tmp_path / "no-such-policies"
    checker, _, out = _real_checker(missing)

    passed, _ = checker.check("dev", [], enforce=True)

    assert passed is True
    assert "no policies are loaded" in out.getvalue()
    assert "no-such-policies" in out.getvalue()


def test_without_enforce_no_policies_prints_no_warning(tmp_path: Path) -> None:
    checker, _, out = _real_checker(tmp_path / "no-such-policies")

    checker.check("dev", [])

    assert "no policies are loaded" not in out.getvalue()
