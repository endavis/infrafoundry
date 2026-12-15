"""Unit tests for BlueprintResolver."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from infrafoundry.core.config.blueprint_resolver import BlueprintResolver
from infrafoundry.core.exceptions import InvalidConfigurationError


def _make_resolver(base_dir: Any) -> BlueprintResolver:
    """Create a BlueprintResolver with blueprints_dir overridden for testing."""
    resolver = BlueprintResolver(base_dir)
    resolver.blueprints_dir = base_dir.parent / "blueprints"
    return resolver


def _create_blueprint(base_dir: Any, name: Any, manifest_data: Any, extra_files: Any = None) -> Any:
    """Helper to create a blueprint directory structure.

    Args:
        base_dir: The envs/ directory (blueprints dir is base_dir.parent / "blueprints")
        name: Blueprint name (directory name)
        manifest_data: Dict for blueprint.yaml content
        extra_files: Optional dict of relative_path -> content
    """
    blueprints_dir = base_dir.parent / "blueprints"
    blueprint_dir = blueprints_dir / name
    blueprint_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = blueprint_dir / "blueprint.yaml"
    with open(manifest_path, "w", encoding="utf-8") as f:
        yaml.dump(manifest_data, f)

    if extra_files:
        for rel_path, content in extra_files.items():
            file_path = blueprint_dir / rel_path
            file_path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, str):
                file_path.write_text(content)
            else:
                with open(file_path, "w", encoding="utf-8") as f:
                    yaml.dump(content, f)

    return blueprint_dir


@pytest.mark.unit
class TestBlueprintResolverResolve:
    """Tests for BlueprintResolver.resolve."""

    def test_resolve_full_blueprint(self, temp_dir: Path) -> None:
        """All fields are parsed and returned correctly."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        manifest = {
            "name": "ontap-cluster",
            "description": "ONTAP cluster blueprint",
            "version": "1.0.0",
            "defaults": {"cluster_name": "default-cluster", "node_count": 2},
            "resources": ["vm.yaml", "network.yaml"],
            "events": {"AFTER_APPLY": [{"type": "script", "script": "scripts/setup.sh"}]},
            "inventory": {"groups": {"hosts": {"host1": {}}}},
        }
        _create_blueprint(envs_dir, "ontap-cluster", manifest)

        result = resolver.resolve("ontap-cluster")

        assert result["name"] == "ontap-cluster"
        assert result["description"] == "ONTAP cluster blueprint"
        assert result["version"] == "1.0.0"
        assert result["defaults"]["cluster_name"] == "default-cluster"
        assert result["resources"] == ["vm.yaml", "network.yaml"]
        assert len(result["events"]["AFTER_APPLY"]) == 1
        # ``inventory`` is stripped from the parsed data; the raw block is
        # carried separately so the generator can Jinja-render it.
        assert result["inventory"] is None
        assert result["inventory_raw"] is not None
        assert "groups:" in result["inventory_raw"]
        assert "host1" in result["inventory_raw"]
        assert result["blueprint_dir"].name == "ontap-cluster"

    def test_resolve_minimal_blueprint(self, temp_dir: Path) -> None:
        """Name-only blueprint works with defaults for optional fields."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        _create_blueprint(envs_dir, "minimal", {"name": "minimal"})

        result = resolver.resolve("minimal")

        assert result["name"] == "minimal"
        assert result["description"] is None
        assert result["version"] is None
        assert result["defaults"] == {}
        assert result["resources"] == []
        assert result["events"] == {}
        assert result["inventory"] is None

    def test_resolve_nonexistent_blueprint(self, temp_dir: Path) -> None:
        """Resolving a missing blueprint raises InvalidConfigurationError."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        with pytest.raises(InvalidConfigurationError, match="not found"):
            resolver.resolve("nonexistent")

    def test_resolve_missing_manifest(self, temp_dir: Path) -> None:
        """Directory without blueprint.yaml raises InvalidConfigurationError."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        # Create directory without manifest
        bp_dir = envs_dir.parent / "blueprints" / "no-manifest"
        bp_dir.mkdir(parents=True)

        with pytest.raises(InvalidConfigurationError, match="manifest not found"):
            resolver.resolve("no-manifest")

    def test_resolve_invalid_yaml(self, temp_dir: Path) -> None:
        """Invalid YAML in manifest raises InvalidConfigurationError."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        bp_dir = envs_dir.parent / "blueprints" / "bad-yaml"
        bp_dir.mkdir(parents=True)
        (bp_dir / "blueprint.yaml").write_text("invalid: yaml: content::\n")

        with pytest.raises(InvalidConfigurationError, match="Invalid YAML"):
            resolver.resolve("bad-yaml")

    def test_resolve_missing_name_field(self, temp_dir: Path) -> None:
        """Manifest without name field raises InvalidConfigurationError."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        _create_blueprint(envs_dir, "no-name", {"description": "missing name"})

        with pytest.raises(InvalidConfigurationError, match="missing required 'name'"):
            resolver.resolve("no-name")

    def test_resolve_empty_manifest(self, temp_dir: Path) -> None:
        """Empty manifest file raises InvalidConfigurationError."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        bp_dir = envs_dir.parent / "blueprints" / "empty"
        bp_dir.mkdir(parents=True)
        (bp_dir / "blueprint.yaml").write_text("")

        with pytest.raises(InvalidConfigurationError, match="must be a YAML mapping"):
            resolver.resolve("empty")


@pytest.mark.unit
class TestBlueprintResolverInputs:
    """Tests for the ``inputs:`` schema parsing in ``resolve``."""

    def test_inputs_with_defaults_synthesises_defaults_dict(self, temp_dir: Path) -> None:
        """Inputs carrying ``default:`` populate the synthesised ``defaults``."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        manifest = {
            "name": "bp",
            "inputs": [
                {"name": "required_var", "description": "no default"},
                {"name": "cores", "default": 4},
                {"name": "bridge", "default": "vmbr0"},
            ],
        }
        _create_blueprint(envs_dir, "bp", manifest)

        result = resolver.resolve("bp")

        # Synthesised defaults only contain entries that had ``default:``.
        assert result["defaults"] == {"cores": 4, "bridge": "vmbr0"}
        # ``input_names`` contains every declared input (required + optional).
        assert result["input_names"] == frozenset({"required_var", "cores", "bridge"})

    def test_inputs_in_provider_block(self, temp_dir: Path) -> None:
        """Per-provider ``inputs:`` are parsed and exposed."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        manifest = {
            "name": "bp",
            "inputs": [{"name": "cluster_name", "default": "demo"}],
            "providers": {
                "proxmox": {
                    "inputs": [
                        {"name": "server_name"},
                        {"name": "cores", "default": 2},
                    ],
                    "resources": ["providers/proxmox/vm.yaml"],
                },
            },
        }
        _create_blueprint(envs_dir, "bp", manifest)

        result = resolver.resolve("bp")

        assert result["input_names"] == frozenset({"cluster_name"})
        proxmox = result["providers"]["proxmox"]
        assert proxmox["defaults"] == {"cores": 2}
        assert proxmox["input_names"] == frozenset({"server_name", "cores"})

    def test_both_inputs_and_defaults_raises(self, temp_dir: Path) -> None:
        """Declaring both sections at the top level is a hard error."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        manifest = {
            "name": "bp",
            "defaults": {"cores": 2},
            "inputs": [{"name": "cores", "default": 4}],
        }
        _create_blueprint(envs_dir, "bp", manifest)

        with pytest.raises(InvalidConfigurationError, match="both 'inputs:' and 'defaults:'"):
            resolver.resolve("bp")

    def test_both_inputs_and_defaults_in_provider_raises(self, temp_dir: Path) -> None:
        """Declaring both sections inside a provider block is a hard error."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        manifest = {
            "name": "bp",
            "providers": {
                "proxmox": {
                    "defaults": {"cores": 2},
                    "inputs": [{"name": "cores", "default": 4}],
                    "resources": [],
                },
            },
        }
        _create_blueprint(envs_dir, "bp", manifest)

        with pytest.raises(InvalidConfigurationError, match="provider 'proxmox'"):
            resolver.resolve("bp")

    def test_input_entry_missing_name_raises(self, temp_dir: Path) -> None:
        """An input entry without a ``name`` key is rejected."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        manifest = {
            "name": "bp",
            "inputs": [{"description": "missing name"}],
        }
        _create_blueprint(envs_dir, "bp", manifest)

        with pytest.raises(InvalidConfigurationError, match="missing 'name'"):
            resolver.resolve("bp")

    def test_input_entry_unknown_key_raises(self, temp_dir: Path) -> None:
        """Unknown keys in an input entry are rejected."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        manifest = {
            "name": "bp",
            "inputs": [{"name": "foo", "defualt": 1}],  # codespell:ignore defualt
        }
        _create_blueprint(envs_dir, "bp", manifest)

        with pytest.raises(InvalidConfigurationError, match="unknown keys"):
            resolver.resolve("bp")

    def test_guest_address_inputs_are_collected(self, temp_dir: Path) -> None:
        """``guest_address`` marks map to None (first boot only) or a provider (#1928)."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)
        manifest = {
            "name": "bp",
            "inputs": [
                {"name": "a", "guest_address": True},
                {"name": "b", "guest_address": "mikrotik"},
                {"name": "c", "guest_address": False},
                {"name": "d"},
            ],
            "providers": {"proxmox": {"inputs": [{"name": "e", "guest_address": "ontap"}]}},
        }
        _create_blueprint(envs_dir, "bp", manifest)

        result = resolver.resolve("bp")

        assert result["guest_address_inputs"] == {"a": None, "b": "mikrotik"}
        assert result["providers"]["proxmox"]["guest_address_inputs"] == {"e": "ontap"}

    def test_recorded_inputs_are_collected(self, temp_dir: Path) -> None:
        """``recorded: true`` inputs are listed, at the top level and per provider (#1954)."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)
        manifest = {
            "name": "bp",
            "inputs": [
                {"name": "a", "recorded": True},
                {"name": "b", "recorded": False},
                {"name": "c"},
            ],
            "providers": {"proxmox": {"inputs": [{"name": "e", "recorded": True}]}},
        }
        _create_blueprint(envs_dir, "bp", manifest)

        result = resolver.resolve("bp")

        assert result["recorded_inputs"] == ["a"]
        assert result["providers"]["proxmox"]["recorded_inputs"] == ["e"]

    @pytest.mark.parametrize("value", [1, "yes", None, ["a"]])
    def test_recorded_invalid_value_raises(self, temp_dir: Path, value: Any) -> None:
        """A non-boolean ``recorded`` names the input (#1954)."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)
        manifest = {"name": "bp", "inputs": [{"name": "foo", "recorded": value}]}
        _create_blueprint(envs_dir, "bp", manifest)

        with pytest.raises(InvalidConfigurationError, match=r"input 'foo'.*'recorded'"):
            resolver.resolve("bp")

    @pytest.mark.parametrize("value", [1, "", "bogus", None, ["mikrotik"]])
    def test_guest_address_invalid_value_raises(self, temp_dir: Path, value: Any) -> None:
        """Other ``guest_address`` values name the scope, input and allowed values (#1928)."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)
        manifest = {"name": "bp", "inputs": [{"name": "foo", "guest_address": value}]}
        _create_blueprint(envs_dir, "bp", manifest)

        with pytest.raises(
            InvalidConfigurationError, match=r"input 'foo'.*guest_address.*mikrotik"
        ):
            resolver.resolve("bp")

    def test_input_section_must_be_list(self, temp_dir: Path) -> None:
        """``inputs:`` must be a list of entries."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        manifest = {"name": "bp", "inputs": {"cores": 2}}
        _create_blueprint(envs_dir, "bp", manifest)

        with pytest.raises(InvalidConfigurationError, match="non-list 'inputs:'"):
            resolver.resolve("bp")

    def test_duplicate_input_name_raises(self, temp_dir: Path) -> None:
        """Declaring the same input twice is rejected."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        manifest = {
            "name": "bp",
            "inputs": [
                {"name": "cores", "default": 2},
                {"name": "cores", "default": 4},
            ],
        }
        _create_blueprint(envs_dir, "bp", manifest)

        with pytest.raises(InvalidConfigurationError, match="more than once"):
            resolver.resolve("bp")


@pytest.mark.unit
class TestBlueprintResolverExists:
    """Tests for BlueprintResolver.exists."""

    def test_exists_returns_true(self, temp_dir: Path) -> None:
        """Returns True for valid blueprint."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        _create_blueprint(envs_dir, "test-bp", {"name": "test-bp"})

        assert resolver.exists("test-bp") is True

    def test_exists_returns_false_missing(self, temp_dir: Path) -> None:
        """Returns False for non-existent blueprint."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        assert resolver.exists("nonexistent") is False

    def test_exists_returns_false_no_manifest(self, temp_dir: Path) -> None:
        """Returns False for directory without blueprint.yaml."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        bp_dir = envs_dir.parent / "blueprints" / "no-manifest"
        bp_dir.mkdir(parents=True)

        assert resolver.exists("no-manifest") is False


@pytest.mark.unit
class TestBlueprintResolverListBlueprints:
    """Tests for BlueprintResolver.list_blueprints."""

    def test_list_blueprints(self, temp_dir: Path) -> None:
        """Lists all valid blueprints sorted by name."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        _create_blueprint(envs_dir, "zeta-bp", {"name": "zeta"})
        _create_blueprint(envs_dir, "alpha-bp", {"name": "alpha"})

        result = resolver.list_blueprints()
        assert result == ["alpha-bp", "zeta-bp"]

    def test_list_blueprints_empty(self, temp_dir: Path) -> None:
        """Returns empty list when no blueprints directory exists."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        assert resolver.list_blueprints() == []

    def test_list_blueprints_skips_invalid(self, temp_dir: Path) -> None:
        """Skips directories without blueprint.yaml."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        _create_blueprint(envs_dir, "valid", {"name": "valid"})
        # Create dir without manifest
        (envs_dir.parent / "blueprints" / "invalid").mkdir(parents=True)

        result = resolver.list_blueprints()
        assert result == ["valid"]


@pytest.mark.unit
class TestBlueprintResolverResolveFile:
    """Tests for BlueprintResolver.resolve_file."""

    def test_resolve_file_from_package(self, temp_dir: Path) -> None:
        """File in package dir is preferred over blueprint."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        package_dir = temp_dir / "pkg"
        package_dir.mkdir()
        (package_dir / "vm.yaml").write_text("vm: []\n")

        blueprint_dir = temp_dir / "bp"
        blueprint_dir.mkdir()
        (blueprint_dir / "vm.yaml").write_text("bp_vm: []\n")

        result = resolver.resolve_file("vm.yaml", package_dir, blueprint_dir)
        assert result == package_dir / "vm.yaml"

    def test_resolve_file_fallback_to_blueprint(self, temp_dir: Path) -> None:
        """File not in package falls back to blueprint."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        package_dir = temp_dir / "pkg"
        package_dir.mkdir()

        blueprint_dir = temp_dir / "bp"
        blueprint_dir.mkdir()
        (blueprint_dir / "vm.yaml").write_text("bp_vm: []\n")

        result = resolver.resolve_file("vm.yaml", package_dir, blueprint_dir)
        assert result == blueprint_dir / "vm.yaml"

    def test_resolve_file_nested_path(self, temp_dir: Path) -> None:
        """Nested paths (scripts/setup.sh) resolve correctly."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        package_dir = temp_dir / "pkg"
        package_dir.mkdir()

        blueprint_dir = temp_dir / "bp"
        scripts_dir = blueprint_dir / "scripts"
        scripts_dir.mkdir(parents=True)
        (scripts_dir / "setup.sh").write_text("#!/bin/bash\n")

        result = resolver.resolve_file("scripts/setup.sh", package_dir, blueprint_dir)
        assert result == blueprint_dir / "scripts" / "setup.sh"

    def test_resolve_file_not_found(self, temp_dir: Path) -> None:
        """File in neither location raises InvalidConfigurationError."""
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)

        package_dir = temp_dir / "pkg"
        package_dir.mkdir()

        blueprint_dir = temp_dir / "bp"
        blueprint_dir.mkdir()

        with pytest.raises(InvalidConfigurationError, match="not found"):
            resolver.resolve_file("missing.yaml", package_dir, blueprint_dir)


@pytest.mark.unit
class TestBlueprintResolverRequiredInputs:
    """Tests for the ``required: true`` input flag."""

    def _resolve(self, temp_dir: Path, manifest: dict[str, Any]) -> dict[str, Any]:
        envs_dir = temp_dir / "envs"
        envs_dir.mkdir()
        resolver = _make_resolver(envs_dir)
        _create_blueprint(envs_dir, "bp", manifest)
        return resolver.resolve("bp")

    def test_required_input_is_listed(self, temp_dir: Path) -> None:
        """``required: true`` inputs are exposed in ``required_inputs``."""
        result = self._resolve(
            temp_dir,
            {
                "name": "bp",
                "inputs": [
                    {"name": "secret", "required": True},
                    {"name": "opt", "required": False},
                    {"name": "cores", "default": 2},
                ],
            },
        )
        assert result["required_inputs"] == frozenset({"secret"})
        assert result["input_names"] == frozenset({"secret", "opt", "cores"})

    def test_absent_required_keeps_old_behaviour(self, temp_dir: Path) -> None:
        """Without ``required`` nothing is enforced."""
        result = self._resolve(temp_dir, {"name": "bp", "inputs": [{"name": "a"}]})
        assert result["required_inputs"] == frozenset()

    def test_non_bool_required_raises(self, temp_dir: Path) -> None:
        """A non-boolean ``required`` is a config error."""
        with pytest.raises(InvalidConfigurationError, match="non-boolean 'required'"):
            self._resolve(temp_dir, {"name": "bp", "inputs": [{"name": "a", "required": "yes"}]})

    def test_required_with_default_raises(self, temp_dir: Path) -> None:
        """``required: true`` together with ``default`` is a config error."""
        with pytest.raises(InvalidConfigurationError, match="cannot have a default"):
            self._resolve(
                temp_dir,
                {"name": "bp", "inputs": [{"name": "a", "required": True, "default": "x"}]},
            )

    def test_per_provider_required_input(self, temp_dir: Path) -> None:
        """A provider block carries its own ``required_inputs``."""
        result = self._resolve(
            temp_dir,
            {
                "name": "bp",
                "inputs": [{"name": "shared", "default": 1}],
                "providers": {
                    "proxmox": {
                        "inputs": [{"name": "token", "required": True}],
                        "resources": ["vm.yaml"],
                    }
                },
            },
        )
        assert result["required_inputs"] == frozenset()
        assert result["providers"]["proxmox"]["required_inputs"] == frozenset({"token"})
