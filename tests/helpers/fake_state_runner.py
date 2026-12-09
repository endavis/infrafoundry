"""An in-memory stand-in for the Terraform state commands ``move-package`` uses (#1862)."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from infrafoundry.core.exceptions import TerraformError


def state_doc(
    names: list[str],
    *,
    serial: int = 1,
    lineage: str = "lineage-a",
    resource_type: str = "terraform_data",
) -> str:
    """Return a state document holding one managed resource per name."""
    return json.dumps(
        {
            "version": 4,
            "terraform_version": "1.13.5",
            "serial": serial,
            "lineage": lineage,
            "outputs": {},
            "resources": [
                {
                    "mode": "managed",
                    "type": resource_type,
                    "name": name,
                    "provider": 'provider["terraform.io/builtin/terraform"]',
                    "instances": [{"schema_version": 0, "attributes": {"id": name}}],
                }
                for name in names
            ],
        }
    )


def resource_names(document: str) -> list[str]:
    """Return the resource names of a state document, sorted."""
    return sorted(r["name"] for r in json.loads(document)["resources"])


class FakeStateRunner:
    """Mimics init, pull, push and ``state mv`` over documents kept per directory.

    Attributes:
        backends: State document of each remote directory; ``""`` when it holds none.
        pushes: ``(directory, document)`` of every push, in order.
        runner: The ``MagicMock`` to hand to code under test.
    """

    def __init__(self, backends: dict[Path, str]) -> None:
        """Create the fake.

        Args:
            backends: Initial state document per remote directory.
        """
        self.backends = dict(backends)
        self.pushes: list[tuple[Path, str]] = []
        self.fail_push_at: int | None = None
        self.corrupt_after_push = False
        self.runner = MagicMock()
        self.runner.initialize.return_value = {"success": True}
        self.runner.state_pull.side_effect = self._pull
        self.runner.state_push.side_effect = self._push
        self.runner.state_mv_files.side_effect = self._mv

    def _pull(self, directory: Path) -> str:
        return self.backends[directory]

    def _push(self, directory: Path, state_file: Path) -> None:
        if self.fail_push_at is not None and len(self.pushes) == self.fail_push_at:
            self.fail_push_at = None
            raise TerraformError("push refused")
        document = state_file.read_text(encoding="utf-8")
        current = self.backends[directory]
        if current:
            old, new = json.loads(current), json.loads(document)
            if old["lineage"] != new["lineage"] or new["serial"] <= old["serial"]:
                raise TerraformError("push refused: lineage or serial")
        stored = json.loads(document)
        if self.corrupt_after_push:
            stored["resources"] = []
        self.backends[directory] = json.dumps(stored)
        self.pushes.append((directory, document))

    def _mv(self, source: Path, target: Path, addresses: list[str], scratch_dir: Path) -> None:
        del scratch_dir
        src: dict[str, Any] = json.loads(source.read_text(encoding="utf-8"))
        dst: dict[str, Any] = (
            json.loads(target.read_text(encoding="utf-8"))
            if target.exists() and target.read_text(encoding="utf-8").strip()
            else {
                "version": 4,
                "serial": 0,
                "lineage": "lineage-new",
                "outputs": {},
                "resources": [],
            }
        )
        for address in addresses:
            name = address.split(".")[-1]
            moved = [r for r in src["resources"] if r["name"] == name]
            if not moved:
                raise TerraformError(f"no such address {address}")
            src["resources"] = [r for r in src["resources"] if r["name"] != name]
            dst["resources"].extend(moved)
        src["serial"] += 1
        dst["serial"] += 1
        source.write_text(json.dumps(src), encoding="utf-8")
        target.write_text(json.dumps(dst), encoding="utf-8")
