"""AiqumProvider: registration, Terraform stub, rest_* delegation, lazy import."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from infrafoundry.providers.aiqum import AiqumProvider, register

from .conftest import FakeAiqumService, record, source

pytestmark = pytest.mark.unit

MANAGER = "infrafoundry.providers.aiqum.components.manager"


def _provider(tmp_path: Path) -> AiqumProvider:
    provider = AiqumProvider(tmp_path, tmp_path / "generated")
    provider.set_environment("test")
    return provider


def test_register_metadata() -> None:
    meta = register()
    assert meta.name == "aiqum"
    assert meta.resource_types == ["admin.datasources.cluster"]
    assert meta.provider_class is AiqumProvider


def test_resource_types_dependencies_and_terraform_types(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    assert provider.get_resource_types() == ["admin.datasources.cluster"]
    assert provider.get_dependencies() == {"admin.datasources.cluster": []}
    assert provider.get_terraform_resource_types() == {
        "admin.datasources.cluster": ["aiqum_admin_datasources_cluster"]
    }
    assert provider.deletable_types() == {"admin.datasources.cluster"}
    assert provider.validate_config({}) and not provider.validate_config([])  # type: ignore[arg-type]


def test_generate_terraform_writes_an_empty_block(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    provider.generate_terraform([source()])
    written = list((tmp_path / "generated").rglob("main.tf"))
    assert written and "terraform {}" in written[0].read_text()


def test_generate_ansible_creates_directories_and_the_hook_is_a_no_op(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    provider.generate_ansible([source()])
    provider.generate_aiqum_rest([source()])


def test_rest_methods_delegate_to_the_manager(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    fake = FakeAiqumService([record()])
    with (
        patch(f"{MANAGER}.default_service_factory", return_value=fake),
        patch(f"{MANAGER}.tcp_probe", return_value=True),
    ):
        plan = provider.rest_plan("test", [source(absent=True, password=None)])
        assert plan.counts["delete"] == 1 and fake.calls == []
        resources = [source(absent=True, password=None)]
        assert provider.rest_apply("test", resources).success and fake.writes == ["delete"]
        fake.rows = [record()]
        assert provider.rest_resource_ids("test", [source()]) == {"cluster1-aiqum": "key-cluster1"}
        assert provider.rest_destroy("test", [source()]).success and fake.rows == []


def test_importing_the_provider_does_not_load_pynetappfoundry() -> None:
    code = (
        "import sys\n"
        "import infrafoundry.providers.aiqum\n"
        "import infrafoundry.providers._netapp.aiqum\n"
        "assert not any(m.split('.')[0] == 'pynetappfoundry' for m in sys.modules)\n"
    )
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
