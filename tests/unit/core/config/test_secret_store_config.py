"""``secret_store`` in ``settings.yaml``: defaults and validation."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from infrafoundry.core.config.models import EnvironmentConfig, SecretStoreConfig

pytestmark = pytest.mark.unit

VAULT = "https://vault.example.com"


def env(**fields: Any) -> EnvironmentConfig:
    return EnvironmentConfig(name="prod", **fields)


def test_the_store_is_unset_by_default() -> None:
    assert env().secret_store is None


def test_sops_is_the_default_backend() -> None:
    config = SecretStoreConfig()
    assert config.backend == "sops"
    assert config.item_prefix == "infrafoundry/"
    assert env(secret_store={"backend": "sops"}).secret_store is not None


def test_bitwarden_needs_the_backend_block() -> None:
    with pytest.raises(ValidationError, match=r"requires secret_backends\.bitwarden"):
        env(secret_store={"backend": "bitwarden"})


def test_bitwarden_without_organization_needs_no_collection() -> None:
    config = env(
        secret_store={"backend": "bitwarden", "item_prefix": "if/"},
        secret_backends={"bitwarden": {"server": VAULT}},
    )
    assert config.secret_store is not None
    assert config.secret_store.item_prefix == "if/"


def test_an_organization_needs_a_collection() -> None:
    with pytest.raises(ValidationError, match="requires a collection"):
        env(
            secret_store={"backend": "bitwarden"},
            secret_backends={"bitwarden": {"server": VAULT, "organization": "Example Org"}},
        )
    config = env(
        secret_store={"backend": "bitwarden"},
        secret_backends={
            "bitwarden": {"server": VAULT, "organization": "Example Org", "collection": "Auto"}
        },
    )
    assert config.secret_store is not None


def test_an_unknown_backend_is_rejected() -> None:
    with pytest.raises(ValidationError):
        env(secret_store={"backend": "vault"})


@pytest.mark.parametrize("prefix", ["bad prefix/", "x;y/", "a\nb/"])
def test_a_bad_item_prefix_is_rejected(prefix: str) -> None:
    with pytest.raises(ValidationError, match="item_prefix"):
        SecretStoreConfig(item_prefix=prefix)


def test_an_empty_prefix_is_allowed() -> None:
    assert SecretStoreConfig(item_prefix="").item_prefix == ""
