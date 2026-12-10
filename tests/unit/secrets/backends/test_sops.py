"""Tests for the ``sops`` secret backend, the name of the decrypted SOPS secrets (#1884)."""

from __future__ import annotations

import importlib.metadata

import pytest

from infrafoundry.secrets.backends.env_secrets import EnvSecretsBackend
from infrafoundry.secrets.backends.sops import register
from infrafoundry.secrets.resolver import (
    SOPS_BACKENDS,
    SOPS_URI_PREFIXES,
    SecretResolver,
    sops_uri_path,
)

SECRETS = {"app-db": {"password": "example-value"}}


def test_register_exposes_sops_backed_by_env_secrets_class() -> None:
    metadata = register()
    assert metadata.name == "sops"
    assert metadata.backend_class is EnvSecretsBackend
    assert metadata.read_only is True


def test_both_names_are_entry_points() -> None:
    names = {ep.name for ep in importlib.metadata.entry_points(group="infrafoundry.secrets")}
    assert {"sops", "env_secrets"} <= names


@pytest.mark.parametrize("backend", sorted(SOPS_BACKENDS))
def test_both_names_resolve_identically(backend: str) -> None:
    with SecretResolver() as resolver:
        resolver.configure_backend(backend, {"secrets": SECRETS})
        assert resolver.resolve(f"secret://{backend}/app-db/password") == "example-value"


def test_sops_discovered_through_entry_points() -> None:
    with SecretResolver() as resolver:
        resolver.configure_backend("sops", {"secrets": SECRETS})
        assert resolver.resolve("secret://sops/app-db/password") == "example-value"


def test_sops_uri_path_for_both_prefixes() -> None:
    assert sops_uri_path("secret://sops/app-db/password") == "app-db/password"
    assert sops_uri_path("secret://env_secrets/app-db/password") == "app-db/password"
    assert len(SOPS_URI_PREFIXES) == 2


@pytest.mark.parametrize("value", ["secret://env/FOO", "secret://bitwarden/a/b", "plain", ""])
def test_sops_uri_path_none_for_other_values(value: str) -> None:
    assert sops_uri_path(value) is None
