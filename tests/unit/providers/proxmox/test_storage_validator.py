"""Unit tests for Proxmox StorageValidator."""

from unittest.mock import MagicMock

import pytest

from infrafoundry.core.exceptions import APIError
from infrafoundry.core.validation import ValidationReport
from infrafoundry.providers.proxmox.api_client import ProxmoxClient
from infrafoundry.providers.proxmox.validators.context import ProxmoxLiveContext
from infrafoundry.providers.proxmox.validators.storage_validator import StorageValidator


@pytest.fixture
def report() -> MagicMock:
    """Create a mock validation report."""
    return MagicMock(spec=ValidationReport)


@pytest.fixture
def client() -> MagicMock:
    """Create a mock Proxmox API client."""
    return MagicMock(spec=ProxmoxClient)


@pytest.fixture
def validator(report: MagicMock) -> StorageValidator:
    """Create a StorageValidator instance."""
    return StorageValidator(report)


def test_validate_active_storage(
    validator: StorageValidator, client: MagicMock, report: MagicMock
) -> None:
    """Test validation of active storage."""
    client.get_json.return_value = {
        "data": [
            {"storage": "local", "active": 1, "type": "dir"},
        ]
    }

    validator.validate(ProxmoxLiveContext(client=client, storage_pools={("node1", "local")}))

    report.add_check.assert_called_once()
    call_args = report.add_check.call_args[1]
    assert call_args["passed"] is True
    assert "local" in call_args["message"]
    assert "active" in call_args["message"]


def test_validate_inactive_storage(
    validator: StorageValidator, client: MagicMock, report: MagicMock
) -> None:
    """Test validation of inactive storage."""
    client.get_json.return_value = {
        "data": [
            {"storage": "local", "active": 0, "type": "dir"},
        ]
    }

    validator.validate(ProxmoxLiveContext(client=client, storage_pools={("node1", "local")}))

    report.add_check.assert_called_once()
    call_args = report.add_check.call_args[1]
    assert call_args["passed"] is False
    assert "inactive" in call_args["message"]


def test_validate_missing_storage(
    validator: StorageValidator, client: MagicMock, report: MagicMock
) -> None:
    """Test validation of non-existent storage."""
    client.get_json.return_value = {
        "data": [
            {"storage": "local", "active": 1, "type": "dir"},
        ]
    }

    validator.validate(
        ProxmoxLiveContext(client=client, storage_pools={("node1", "missing-storage")})
    )

    report.add_check.assert_called_once()
    call_args = report.add_check.call_args[1]
    assert call_args["passed"] is False
    assert "not found" in call_args["message"]


def test_validate_api_fetch_failure(
    validator: StorageValidator, client: MagicMock, report: MagicMock
) -> None:
    """Test validation when API fetch fails."""
    client.get_json.side_effect = APIError("failed", provider="proxmox")

    validator.validate(ProxmoxLiveContext(client=client, storage_pools={("node1", "local")}))

    report.add_check.assert_called_once()
    call_args = report.add_check.call_args[1]
    assert call_args["passed"] is False
    assert "not accessible" in call_args["message"]


def test_validate_duplicate_storage_pools(
    validator: StorageValidator, client: MagicMock, report: MagicMock
) -> None:
    """Test that duplicate storage pools are only checked once."""
    client.get_json.return_value = {
        "data": [
            {"storage": "local", "active": 1, "type": "dir"},
        ]
    }

    validator.validate(
        ProxmoxLiveContext(client=client, storage_pools={("node1", "local"), ("node1", "local")})
    )

    # Should only check once despite duplicate in set
    client.get_json.assert_called_once()
    report.add_check.assert_called_once()


def test_validate_multiple_storage_pools(
    validator: StorageValidator, client: MagicMock, report: MagicMock
) -> None:
    """Test validation of multiple storage pools."""
    client.get_json.side_effect = [
        {"data": [{"storage": "local", "active": 1, "type": "dir"}]},
        {"data": [{"storage": "shared", "active": 1, "type": "nfs"}]},
    ]

    validator.validate(
        ProxmoxLiveContext(client=client, storage_pools={("node1", "local"), ("node2", "shared")})
    )

    assert client.get_json.call_count == 2
    assert report.add_check.call_count == 2


def test_validate_empty_storage_pools(
    validator: StorageValidator, client: MagicMock, report: MagicMock
) -> None:
    """Test validation with empty storage pool set."""
    validator.validate(ProxmoxLiveContext(client=client, storage_pools=set()))

    client.get_json.assert_not_called()
    report.add_check.assert_not_called()


def test_backup_storage_without_backup_content_is_an_error(
    validator: StorageValidator, client: MagicMock, report: MagicMock
) -> None:
    """A guest's backup block must name a storage that allows backup content (#2103)."""
    client.get_json.return_value = {
        "data": [{"storage": "local", "active": 1, "type": "dir", "content": "iso,images"}]
    }
    pair = {("node1", "local")}

    validator.validate(ProxmoxLiveContext(client=client, storage_pools=pair, backup_storages=pair))

    failed = [c[1] for c in report.add_check.call_args_list if not c[1]["passed"]]
    assert len(failed) == 1
    assert "does not allow backup content" in failed[0]["message"]


def test_backup_storage_with_backup_content_passes(
    validator: StorageValidator, client: MagicMock, report: MagicMock
) -> None:
    client.get_json.return_value = {
        "data": [{"storage": "local", "active": 1, "type": "dir", "content": "backup,iso"}]
    }
    pair = {("node1", "local")}

    validator.validate(ProxmoxLiveContext(client=client, storage_pools=pair, backup_storages=pair))

    assert all(c[1]["passed"] for c in report.add_check.call_args_list)


def test_storage_not_named_by_a_backup_block_is_not_checked_for_content(
    validator: StorageValidator, client: MagicMock, report: MagicMock
) -> None:
    client.get_json.return_value = {
        "data": [{"storage": "local", "active": 1, "type": "dir", "content": "iso"}]
    }

    validator.validate(ProxmoxLiveContext(client=client, storage_pools={("node1", "local")}))

    report.add_check.assert_called_once()
