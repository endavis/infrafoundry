"""Unit tests for Proxmox StorageConfigValidator."""

from typing import Any
from unittest.mock import MagicMock

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.validation import ValidationLevel, ValidationReport
from infrafoundry.providers.proxmox.validators.context import ProxmoxConfigContext
from infrafoundry.providers.proxmox.validators.storage_config_validator import (
    StorageConfigValidator,
)


@pytest.fixture
def report() -> MagicMock:
    """Create a mock validation report."""
    return MagicMock(spec=ValidationReport)


@pytest.fixture
def validator(report: MagicMock) -> StorageConfigValidator:
    """Create a StorageConfigValidator instance."""
    return StorageConfigValidator(report)


def _storage(name: str = "test-storage", **config: Any) -> ResourceConfig:
    """Helper to create a storage ResourceConfig."""
    return ResourceConfig(
        name=name,
        type="storage",
        provider="proxmox",
        config={"name": name, **config},
    )


class TestBackendValidation:
    """Tests for backend field validation."""

    def test_valid_nfs_backend(self, validator: StorageConfigValidator, report: MagicMock) -> None:
        """Valid NFS backend should not trigger an error."""
        validator.validate(
            ProxmoxConfigContext(
                storage=[_storage(backend="nfs", server="192.0.2.1", export="/export/vol2")]
            )
        )
        # Only the CIFS username warning should NOT be present; no errors
        error_calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert len(error_calls) == 0

    def test_valid_cifs_backend(self, validator: StorageConfigValidator, report: MagicMock) -> None:
        """Valid CIFS backend with username should not trigger errors."""
        validator.validate(
            ProxmoxConfigContext(
                storage=[
                    _storage(
                        backend="cifs",
                        server="192.0.2.1",
                        share="backups",
                        username="admin",
                    )
                ]
            )
        )
        error_calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert len(error_calls) == 0

    def test_valid_dir_backend(self, validator: StorageConfigValidator, report: MagicMock) -> None:
        """Valid dir backend should not trigger an error."""
        validator.validate(
            ProxmoxConfigContext(storage=[_storage(backend="dir", path="/mnt/data")])
        )
        error_calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert len(error_calls) == 0

    def test_missing_backend(self, validator: StorageConfigValidator, report: MagicMock) -> None:
        """Missing backend should trigger an error."""
        validator.validate(ProxmoxConfigContext(storage=[_storage()]))
        report.add_check.assert_called()
        call_args = report.add_check.call_args_list[0][1]
        assert call_args["passed"] is False
        assert call_args["level"] == ValidationLevel.ERROR
        assert "backend" in call_args["message"]

    def test_invalid_backend(self, validator: StorageConfigValidator, report: MagicMock) -> None:
        """Invalid backend value should trigger an error."""
        validator.validate(ProxmoxConfigContext(storage=[_storage(backend="iscsi")]))
        calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert len(calls) == 1
        assert "iscsi" in calls[0]["message"]
        assert calls[0]["level"] == ValidationLevel.ERROR


class TestNFSValidation:
    """Tests for NFS backend field validation."""

    def test_missing_server(self, validator: StorageConfigValidator, report: MagicMock) -> None:
        """NFS without server should trigger an error."""
        validator.validate(
            ProxmoxConfigContext(storage=[_storage(backend="nfs", export="/export/vol2")])
        )
        error_calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert any("server" in c["message"] for c in error_calls)

    def test_missing_export(self, validator: StorageConfigValidator, report: MagicMock) -> None:
        """NFS without export should trigger an error."""
        validator.validate(
            ProxmoxConfigContext(storage=[_storage(backend="nfs", server="192.0.2.1")])
        )
        error_calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert any("export" in c["message"] for c in error_calls)

    def test_valid_nfs(self, validator: StorageConfigValidator, report: MagicMock) -> None:
        """Valid NFS config should not trigger errors."""
        validator.validate(
            ProxmoxConfigContext(
                storage=[_storage(backend="nfs", server="192.0.2.1", export="/export/vol2")]
            )
        )
        error_calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert len(error_calls) == 0


class TestCIFSValidation:
    """Tests for CIFS backend field validation."""

    def test_missing_server(self, validator: StorageConfigValidator, report: MagicMock) -> None:
        """CIFS without server should trigger an error."""
        validator.validate(
            ProxmoxConfigContext(storage=[_storage(backend="cifs", share="backups")])
        )
        error_calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert any("server" in c["message"] for c in error_calls)

    def test_missing_share(self, validator: StorageConfigValidator, report: MagicMock) -> None:
        """CIFS without share should trigger an error."""
        validator.validate(
            ProxmoxConfigContext(storage=[_storage(backend="cifs", server="192.0.2.1")])
        )
        error_calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert any("share" in c["message"] for c in error_calls)

    def test_cifs_without_username_warning(
        self, validator: StorageConfigValidator, report: MagicMock
    ) -> None:
        """CIFS without username should trigger a warning."""
        validator.validate(
            ProxmoxConfigContext(
                storage=[_storage(backend="cifs", server="192.0.2.1", share="backups")]
            )
        )
        warning_calls = [
            c[1]
            for c in report.add_check.call_args_list
            if c[1].get("level") == ValidationLevel.WARNING
        ]
        assert len(warning_calls) == 1
        assert "username" in warning_calls[0]["message"]

    def test_cifs_with_username_no_warning(
        self, validator: StorageConfigValidator, report: MagicMock
    ) -> None:
        """CIFS with username should not trigger the username warning."""
        validator.validate(
            ProxmoxConfigContext(
                storage=[
                    _storage(
                        backend="cifs",
                        server="192.0.2.1",
                        share="backups",
                        username="admin",
                    )
                ]
            )
        )
        warning_calls = [
            c[1]
            for c in report.add_check.call_args_list
            if c[1].get("level") == ValidationLevel.WARNING
        ]
        assert len(warning_calls) == 0

    def test_valid_cifs(self, validator: StorageConfigValidator, report: MagicMock) -> None:
        """Valid CIFS config should not trigger errors."""
        validator.validate(
            ProxmoxConfigContext(
                storage=[
                    _storage(
                        backend="cifs",
                        server="192.0.2.1",
                        share="backups",
                        username="admin",
                    )
                ]
            )
        )
        error_calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert len(error_calls) == 0


class TestDirValidation:
    """Tests for dir backend field validation."""

    def test_missing_path(self, validator: StorageConfigValidator, report: MagicMock) -> None:
        """Dir without path should trigger an error."""
        validator.validate(ProxmoxConfigContext(storage=[_storage(backend="dir")]))
        error_calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert any("path" in c["message"] for c in error_calls)

    def test_valid_dir(self, validator: StorageConfigValidator, report: MagicMock) -> None:
        """Valid dir config should not trigger errors."""
        validator.validate(
            ProxmoxConfigContext(storage=[_storage(backend="dir", path="/mnt/data")])
        )
        error_calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert len(error_calls) == 0


class TestContentTypesValidation:
    """Tests for content_types validation."""

    def test_valid_content_types(
        self, validator: StorageConfigValidator, report: MagicMock
    ) -> None:
        """Valid content types should not trigger errors."""
        validator.validate(
            ProxmoxConfigContext(
                storage=[
                    _storage(
                        backend="dir",
                        path="/mnt/data",
                        content_types=["snippets", "iso", "vztmpl"],
                    )
                ]
            )
        )
        error_calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert len(error_calls) == 0

    def test_invalid_content_type(
        self, validator: StorageConfigValidator, report: MagicMock
    ) -> None:
        """Invalid content type should trigger an error."""
        validator.validate(
            ProxmoxConfigContext(
                storage=[_storage(backend="dir", path="/mnt/data", content_types=["invalid_type"])]
            )
        )
        error_calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert any("invalid_type" in c["message"] for c in error_calls)

    def test_content_types_not_list(
        self, validator: StorageConfigValidator, report: MagicMock
    ) -> None:
        """Non-list content_types should trigger an error."""
        validator.validate(
            ProxmoxConfigContext(
                storage=[_storage(backend="dir", path="/mnt/data", content_types="snippets")]
            )
        )
        error_calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert len(error_calls) == 1
        assert "list" in error_calls[0]["message"]

    def test_no_content_types(self, validator: StorageConfigValidator, report: MagicMock) -> None:
        """Missing content_types should not trigger an error."""
        validator.validate(
            ProxmoxConfigContext(storage=[_storage(backend="dir", path="/mnt/data")])
        )
        error_calls = [c[1] for c in report.add_check.call_args_list if c[1].get("passed") is False]
        assert len(error_calls) == 0


class TestNonStorageResources:
    """Tests that non-storage resources are skipped."""

    def test_skips_non_storage_resources(
        self, validator: StorageConfigValidator, report: MagicMock
    ) -> None:
        """Non-storage resources should be skipped entirely."""
        resource = ResourceConfig(
            name="test-vm",
            type="vm",
            provider="proxmox",
            config={"name": "test-vm"},
        )
        validator.validate(ProxmoxConfigContext(storage=[resource]))
        report.add_check.assert_not_called()


class TestImportIdAndOptions:
    """``import_id`` and ``options`` of a storage (#2189)."""

    @staticmethod
    def _errors(validator: StorageConfigValidator, resource: ResourceConfig) -> list[str]:
        validator.validate(ProxmoxConfigContext(storage=[resource]))
        return [
            call.kwargs["check_name"]
            for call in validator.report.add_check.call_args_list  # type: ignore[attr-defined]
            if call.kwargs["level"] == ValidationLevel.ERROR
        ]

    def test_matching_import_id_passes(self, validator: StorageConfigValidator) -> None:
        resource = _storage(backend="nfs", server="192.0.2.10", export="/e")
        resource.import_id = "test-storage"
        assert self._errors(validator, resource) == []

    @pytest.mark.parametrize(
        ("import_id", "config"),
        [
            ("other", {"backend": "nfs", "server": "192.0.2.10", "export": "/e"}),
            ("test-storage", {"backend": "cifs", "server": "192.0.2.10", "share": "s"}),
        ],
    )
    def test_a_bad_import_id_is_rejected(
        self, validator: StorageConfigValidator, import_id: str, config: dict[str, Any]
    ) -> None:
        resource = _storage(**{"username": "u", **config})
        resource.import_id = import_id
        assert self._errors(validator, resource) == ["proxmox_storage_test-storage_import_id"]

    def test_options_must_be_a_string(self, validator: StorageConfigValidator) -> None:
        resource = _storage(backend="nfs", server="192.0.2.10", export="/e", options=["a"])
        assert self._errors(validator, resource) == ["proxmox_storage_test-storage_options_format"]
