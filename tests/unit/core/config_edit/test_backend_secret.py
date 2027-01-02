"""``BackendSecretEditor`` and ``uri_referenced``."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

import pytest

from infrafoundry.core.config.models import SecretStoreConfig
from infrafoundry.core.config_edit import (
    BackendSecretEditor,
    ConfigEditError,
    uri_referenced,
)
from infrafoundry.secrets.protocol import SecretBackendError, SecretNotFoundError

pytestmark = pytest.mark.unit

SENTINEL = "backend-sentinel-value-7731"
TAMPERED = "tampered-sentinel-value-1199"
URI = "secret://bitwarden/app-db/password"


class FakeWriter:
    supports_write = True

    def __init__(
        self, *, tamper: bool = False, raises: Exception | None = None, item_exists: bool = True
    ) -> None:
        self.item_exists = item_exists
        self.values: dict[str, str] = {}
        self.tamper = tamper
        self.raises = raises
        self.updates = 0
        self.reads = 0

    def update_field(self, key: str, value: str) -> None:
        self.updates += 1
        if self.raises is not None:
            raise self.raises
        self.values[key] = value

    def get_secret(self, key: str) -> str:
        self.reads += 1
        return TAMPERED if self.tamper else self.values[key]

    def describe_field(self, key: str) -> Any:
        return SimpleNamespace(item_exists=self.item_exists, field_exists=key in self.values)


class FakeReadOnly:
    def get_secret(self, key: str) -> str:
        return "x"


def env_config() -> Any:
    return SimpleNamespace(
        name="test", secrets={}, secret_backends=SimpleNamespace(bitwarden=object())
    )


def editor(tmp_path: Path, backend: object) -> tuple[BackendSecretEditor, Mock]:
    factory = Mock(return_value=backend)
    return BackendSecretEditor(tmp_path, "test", env_config(), factory), factory


def test_write_stores_and_reports(tmp_path: Path) -> None:
    fake = FakeWriter()
    ed, _ = editor(tmp_path, fake)
    result = ed.write(ed.target(URI), SENTINEL)
    assert fake.values == {"app-db/password": SENTINEL}
    assert result.dry_run is False
    assert SENTINEL not in repr(result)


def test_read_back_mismatch_is_refused_without_values(tmp_path: Path) -> None:
    ed, _ = editor(tmp_path, FakeWriter(tamper=True))
    with pytest.raises(ConfigEditError, match="differs") as exc:
        ed.write(ed.target(URI), SENTINEL)
    assert SENTINEL not in str(exc.value)
    assert TAMPERED not in str(exc.value)


@pytest.mark.parametrize("uri", ["secret://vault/x/y", "secret://env/X"])
def test_unconfigured_backend_is_refused(tmp_path: Path, uri: str) -> None:
    ed, factory = editor(tmp_path, FakeWriter())
    with pytest.raises(ConfigEditError, match="not configured"):
        ed.target(uri)
    factory.assert_not_called()


def test_read_only_backend_is_refused(tmp_path: Path) -> None:
    ed, _ = editor(tmp_path, FakeReadOnly())
    with pytest.raises(ConfigEditError, match="cannot be written"):
        ed.target("secret://env_secrets/x")


def test_not_implemented_update_is_refused(tmp_path: Path) -> None:
    ed, _ = editor(tmp_path, FakeWriter(raises=NotImplementedError()))
    with pytest.raises(ConfigEditError, match="cannot be written"):
        ed.write(ed.target(URI), SENTINEL)


def test_backend_error_becomes_config_edit_error(tmp_path: Path) -> None:
    ed, _ = editor(tmp_path, FakeWriter(raises=SecretBackendError("bw edit failed (exit 1)")))
    with pytest.raises(ConfigEditError, match="bw edit failed"):
        ed.write(ed.target(URI), SENTINEL)


def test_malformed_uri_is_refused(tmp_path: Path) -> None:
    ed, _ = editor(tmp_path, FakeWriter())
    with pytest.raises(ConfigEditError, match="Invalid secret URI"):
        ed.target("secret://bitwarden")


def test_empty_value_is_refused_before_writing(tmp_path: Path) -> None:
    fake = FakeWriter()
    ed, _ = editor(tmp_path, fake)
    with pytest.raises(ConfigEditError, match="empty"):
        ed.write(ed.target(URI), "")
    assert fake.updates == 0


def test_inspect_reads_and_writes_nothing(tmp_path: Path) -> None:
    fake = FakeWriter()
    ed, _ = editor(tmp_path, fake)
    result = ed.inspect(ed.target(URI))
    assert (result.dry_run, result.item_exists, result.field_exists) == (True, True, False)
    assert fake.updates == 0
    assert fake.reads == 0


def test_inspect_refuses_a_missing_item(tmp_path: Path) -> None:
    ed, _ = editor(tmp_path, FakeWriter(item_exists=False))
    with pytest.raises(ConfigEditError, match="'app-db' does not exist"):
        ed.inspect(ed.target(URI))


def test_uri_referenced(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "settings.yaml").write_text(
        f"a:\n  - b: {URI}2\n  - c:\n      d: [{URI}]\n", encoding="utf-8"
    )
    assert uri_referenced(tmp_path, URI) is True
    assert uri_referenced(tmp_path, URI + "2") is True
    assert uri_referenced(tmp_path, URI + "3") is False
    (tmp_path / "pkg" / "x.yml").write_text(f"k: {URI}9\n", encoding="utf-8")
    assert uri_referenced(tmp_path, URI + "9") is True


def test_uri_referenced_skips_sops_and_unparsable_files(tmp_path: Path) -> None:
    (tmp_path / "secrets.yaml").write_text(
        f"k: {URI}\nsops:\n  mac: ENC[AES256_GCM,data:x]\n", encoding="utf-8"
    )
    (tmp_path / "bad.yaml").write_text(f"k: [{URI}\n  : :", encoding="utf-8")
    assert uri_referenced(tmp_path, URI) is False
    assert uri_referenced(tmp_path / "missing", URI) is False


def test_close_closes_the_default_resolver(tmp_path: Path) -> None:
    resolver = Mock()
    resolver.get_backend.return_value = FakeWriter()
    with (
        patch(
            "infrafoundry.core.config_edit.backend_secret.build_secret_resolver",
            return_value=resolver,
        ),
        BackendSecretEditor(tmp_path, "test", env_config()) as ed,
    ):
        ed.target(URI)
    resolver.close.assert_called_once()


class FakeCreator(FakeWriter):
    supports_create = True

    def __init__(self, *, item_exists: bool = False, tamper: bool = False) -> None:
        super().__init__(item_exists=item_exists, tamper=tamper)
        self.creates: list[bool] = []

    def update_field(  # type: ignore[override]
        self, key: str, value: str, *, create: bool = False
    ) -> bool:
        self.creates.append(create)
        if not self.item_exists and not create:
            raise SecretNotFoundError("Bitwarden item 'app-db' not found")
        super().update_field(key, value)
        return not self.item_exists

    def describe_field(self, key: str, *, create: bool = False) -> Any:
        self.creates.append(create)
        return super().describe_field(key)


def store_editor(
    tmp_path: Path, backend: object, store: SecretStoreConfig | None
) -> BackendSecretEditor:
    config = env_config()
    config.secret_store = store
    return BackendSecretEditor(tmp_path, "test", config, lambda _name: backend)


def test_create_reaches_the_backend_and_is_reported(tmp_path: Path) -> None:
    fake = FakeCreator()
    ed, _ = editor(tmp_path, fake)
    target = ed.target(URI, create=True)
    dry = ed.inspect(target)
    assert (dry.item_exists, dry.field_exists, dry.created) == (False, False, False)
    assert fake.updates == 0
    result = ed.write(target, SENTINEL)
    assert result.created is True
    assert fake.creates == [True, True]
    assert SENTINEL not in repr(result)


def test_missing_item_without_create_names_the_flag(tmp_path: Path) -> None:
    fake = FakeCreator()
    ed, _ = editor(tmp_path, fake)
    target = ed.target(URI)
    with pytest.raises(ConfigEditError, match=r"'app-db' does not exist.*--create"):
        ed.inspect(target)
    with pytest.raises(ConfigEditError, match=r"'app-db' does not exist.*--create") as exc:
        ed.write(target, SENTINEL)
    assert SENTINEL not in str(exc.value)
    assert fake.values == {}


def test_a_backend_that_cannot_create_is_refused(tmp_path: Path) -> None:
    ed, _ = editor(tmp_path, FakeWriter())
    with pytest.raises(ConfigEditError, match="'bitwarden' cannot create items"):
        ed.target(URI, create=True)


def test_a_reserved_name_is_never_created_but_can_be_edited(tmp_path: Path) -> None:
    uri = "secret://bitwarden/infrafoundry/test/thing/password"
    store = SecretStoreConfig(backend="bitwarden")
    missing = FakeCreator()
    ed = store_editor(tmp_path, missing, store)
    target = ed.target(uri, create=True)
    with pytest.raises(ConfigEditError, match="reserved"):
        ed.inspect(target)
    with pytest.raises(ConfigEditError, match="reserved"):
        ed.write(target, SENTINEL)
    assert missing.creates == [False, False]
    assert missing.values == {}
    existing = FakeCreator(item_exists=True)
    ed = store_editor(tmp_path, existing, store)
    assert ed.write(ed.target(uri, create=True), SENTINEL).created is False


@pytest.mark.parametrize("store", [None, SecretStoreConfig(backend="sops")])
def test_names_are_not_reserved_without_a_backend_store(
    tmp_path: Path, store: SecretStoreConfig | None
) -> None:
    ed = store_editor(tmp_path, FakeCreator(), store)
    uri = "secret://bitwarden/infrafoundry/test/thing/password"
    assert ed.write(ed.target(uri, create=True), SENTINEL).created is True


def test_mismatch_after_a_create_says_the_item_was_created(tmp_path: Path) -> None:
    ed, _ = editor(tmp_path, FakeCreator(tamper=True))
    with pytest.raises(ConfigEditError, match=r"the item was created, but .*differs") as exc:
        ed.write(ed.target(URI, create=True), SENTINEL)
    assert SENTINEL not in str(exc.value)
    assert TAMPERED not in str(exc.value)
