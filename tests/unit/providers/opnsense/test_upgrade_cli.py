"""``foundry provider opnsense upgrade`` with fake firewalls and a fake orchestrator (#2107)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import click
import pytest
from click.testing import CliRunner, Result

from infrafoundry.core.exceptions import LockAcquisitionError
from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.opnsense import cli as opnsense_cli
from infrafoundry.providers.opnsense import register, register_cli
from infrafoundry.providers.opnsense.components.major_upgrade import OPNsenseMajorUpgrader
from tests.helpers.mocks import orchestrator_mock
from tests.helpers.opnsense_upgrade import (
    HA_PAIR,
    TIME_PATH,
    FakeBox,
    env_config,
    firewall_entry,
    services_for,
)

pytestmark = pytest.mark.unit


class Harness:
    def __init__(
        self,
        *,
        settings: dict[str, Any] | None = None,
        boxes: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.events: list[str] = []
        self.settings = HA_PAIR if settings is None else settings
        names = list(self.settings.get("firewalls", {"opnsense": None}))
        self.boxes = {
            name: FakeBox(name, self.events, **(boxes or {}).get(name, {})) for name in names
        }
        self.orchestrator = orchestrator_mock()
        manager = self.orchestrator.config_manager
        manager.base_dir = Path("unused-config-dir")
        manager.load_environment.return_value = env_config(self.settings)
        manager.get_all_resources_all_providers.return_value = [
            ResourceConfig(name="r", type="firewall.rules", provider="opnsense", config={}),
        ]
        self.lock_error: Exception | None = None

        @contextmanager
        def lock(env_name: str, *, timeout: int = 0) -> Iterator[None]:
            if self.lock_error:
                raise self.lock_error
            self.events.append(f"lock:{timeout}")
            yield
            self.events.append("unlock")

        self.orchestrator.environment_lock.side_effect = lock

    def services(self, config_dir: Path, env: str, provider_id: str) -> tuple[Any, Any]:
        name = provider_id.partition("@")[2] or self.settings.get("primary", "opnsense")
        return services_for(self.boxes[name])

    def run(self, *args: str, input: str | None = None) -> Result:
        deps = opnsense_cli._UpgradeDeps(
            services=self.services,
            upgrader=lambda service, snapshots, progress=None: OPNsenseMajorUpgrader(
                service,
                snapshots,
                now=lambda: datetime(2026, 7, 1, 10, 30, 5, tzinfo=UTC),
                progress=progress,
            ),
        )
        with (
            patch.object(opnsense_cli, "_DEPS", deps),
            patch(TIME_PATH) as fake_time,
            patch("infrafoundry.cli.main._get_orchestrator", return_value=self.orchestrator),
            patch("infrafoundry.cli.main._load_env_credentials"),
        ):
            fake_time.monotonic.return_value = 0.0
            return CliRunner().invoke(
                opnsense_cli.opnsense,
                ["upgrade", "--env", "dev", "--series", "26.7", *args],
                input=input,
            )

    @property
    def writes(self) -> list[str]:
        return [e for e in self.events if ":upgrade" in e or ":snapshot:" in e]


def test_register_cli_lists_upgrade() -> None:
    group = click.Group("opnsense")
    register_cli(group)
    assert "upgrade" in group.commands


def test_register_describes_the_provider() -> None:
    metadata = register()
    assert metadata.name == "opnsense" and metadata.cli_registration is register_cli
    assert "firewall.rules" in metadata.resource_types


def test_foundry_lists_the_upgrade_command() -> None:
    from infrafoundry.cli.main import foundry

    result = CliRunner().invoke(foundry, ["provider", "opnsense", "--help"])
    assert result.exit_code == 0, result.output
    assert "upgrade" in result.output


def test_bad_series_is_rejected() -> None:
    harness = Harness()
    with (
        patch("infrafoundry.cli.main._get_orchestrator", return_value=harness.orchestrator),
        patch("infrafoundry.cli.main._load_env_credentials"),
    ):
        result = CliRunner().invoke(
            opnsense_cli.opnsense, ["upgrade", "--env", "dev", "--series", "next"]
        )
    assert result.exit_code != 0 and "--series must look like 26.7" in result.output


def test_dry_run_makes_no_write_calls() -> None:
    harness = Harness()
    result = harness.run("--dry-run")
    assert result.exit_code == 0, result.output
    assert "Dry run: nothing was changed" in result.output
    assert harness.writes == []


def test_the_reboot_the_upgrade_needs_is_not_refused() -> None:
    harness = Harness(boxes={"fw-a": {"reboot": "0", "status_reboot": "1"}})
    result = harness.run("--dry-run")
    assert result.exit_code == 0, result.output
    assert "needs a reboot" not in result.output


def test_dry_run_exits_1_when_anything_is_refused() -> None:
    harness = Harness(boxes={"fw-c": {"state": "update"}})
    result = harness.run("--dry-run")
    assert result.exit_code == 1
    assert "minor update first" in result.output and "refused: fw-c" in result.output
    assert harness.writes == []


def test_dry_run_reports_every_refusal_of_every_firewall() -> None:
    harness = Harness(boxes={"fw-a": {"reboot": "1"}, "fw-b": {"supported": False}})
    result = harness.run("--dry-run")
    assert result.exit_code == 1
    assert "fw-a: the box needs a reboot" in result.output
    assert "fw-b: the box does not support snapshots" in result.output


def test_a_refusal_blocks_the_whole_run_without_a_dry_run() -> None:
    harness = Harness(boxes={"fw-c": {"state": "update"}})
    result = harness.run("--yes")
    assert result.exit_code == 1 and "nothing was changed" in result.output
    assert harness.writes == []


def test_declined_prompt_changes_nothing() -> None:
    harness = Harness()
    result = harness.run(input="n\n")
    assert result.exit_code == 0 and "Aborted; nothing was changed" in result.output
    assert harness.writes == []


def test_backup_is_upgraded_fully_before_the_primary() -> None:
    harness = Harness()
    result = harness.run("--yes")
    assert result.exit_code == 0, result.output
    assert harness.writes == [
        "fw-b:snapshot:infrafoundry-pre-26_7-20260701T103005Z",
        "fw-b:upgrade",
        "fw-a:snapshot:infrafoundry-pre-26_7-20260701T103005Z",
        "fw-a:upgrade",
        "fw-c:snapshot:infrafoundry-pre-26_7-20260701T103005Z",
        "fw-c:upgrade",
    ]
    assert "Next: foundry infra plan --env dev -P opnsense@fw-b" in result.output
    assert re.search(r"Next: foundry infra plan --env dev -P opnsense$", result.output, re.M)


def test_lock_is_held_for_the_whole_run() -> None:
    harness = Harness()
    harness.run("--yes", "--lock-timeout", "5")
    assert harness.events[0] == "lock:5" and harness.events[-1] == "unlock"
    assert all(e.startswith("fw") for e in harness.events[1:-1])


def test_lock_contention_is_reported() -> None:
    harness = Harness()
    harness.lock_error = LockAcquisitionError(
        "dev", "someone", "2026-01-01", "2026-01-02", "locked"
    )
    result = harness.run("--yes")
    assert result.exit_code != 0 and "locked" in result.output
    assert harness.events == []


def test_failure_on_the_backup_leaves_the_primary_untouched() -> None:
    harness = Harness(boxes={"fw-b": {"upgrade_works": False}})
    result = harness.run("--yes")
    assert result.exit_code == 1
    assert "fw-b failed at step 'upgrade'" in result.output
    assert "infrafoundry-pre-26_7-20260701T103005Z" in result.output
    assert "activate that snapshot" in result.output
    assert "Firewalls not touched: fw-a, fw-c." in result.output
    assert not any(e.startswith("fw-a:") and e != "fw-a:check" for e in harness.events)


def test_no_snapshot_option_skips_snapshots_and_the_support_requirement() -> None:
    harness = Harness(boxes={"fw-a": {"supported": False}})
    result = harness.run("--yes", "--no-snapshot", "--firewall", "fw-c")
    assert result.exit_code == 0, result.output
    assert harness.writes == ["fw-c:upgrade"]


def test_primary_alone_is_refused_until_its_backup_is_upgraded() -> None:
    harness = Harness()
    result = harness.run("--yes", "--firewall", "fw-a")
    assert result.exit_code == 1 and "its HA backup fw-b is not in this run" in result.output
    assert harness.writes == []
    harness.boxes["fw-b"].version = "26.7.2"
    assert harness.run("--yes", "--firewall", "fw-a").exit_code == 0
    assert harness.writes == [
        "fw-a:snapshot:infrafoundry-pre-26_7-20260701T103005Z",
        "fw-a:upgrade",
    ]


def test_unknown_firewall_is_a_usage_error() -> None:
    result = Harness().run("--firewall", "fw-x")
    assert result.exit_code == 1 and "not declared" in result.output


def test_endpoint_errors_after_a_successful_upgrade_exit_non_zero() -> None:
    harness = Harness(settings={"primary": "fw-a", "firewalls": {"fw-a": firewall_entry()}})
    with patch(
        "infrafoundry.providers.opnsense.components.major_upgrade.check_resource_types"
    ) as check:
        check.return_value = MagicMock(errors=["firewall.rules needs X"], warnings=["w"])
        result = harness.run("--yes")
    assert result.exit_code == 1
    assert "the upgrade of fw-a succeeded, but" in result.output
    assert "firewall.rules needs X" in result.output
    assert harness.boxes["fw-a"].version == "26.7.2"


def test_check_failure_is_reported_with_the_firewall_name() -> None:
    harness = Harness()
    harness.boxes["fw-b"].check_firmware = MagicMock(  # type: ignore[method-assign]
        side_effect=OSError("down")
    )
    result = harness.run("--yes")
    assert result.exit_code == 1 and "the check of fw-b failed" in result.output
    assert harness.writes == []
