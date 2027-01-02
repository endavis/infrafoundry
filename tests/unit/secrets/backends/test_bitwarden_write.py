"""Write support of the bitwarden backend (items created and edited through ``bw``)."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from infrafoundry.secrets.backends.bitwarden import (
    BitwardenSecretBackend,
    close_bitwarden_sessions,
    register,
)
from infrafoundry.secrets.protocol import SecretBackendError, SecretNotFoundError
from tests.unit.secrets.bw_stub import COL_ID, ORG_ID, SERVER, StubBw, install_stub

pytestmark = pytest.mark.unit

SENTINEL = "key-value-SENTINEL-9f3a"  # a fake


@pytest.fixture(autouse=True)
def _close_sessions() -> Iterator[None]:
    close_bitwarden_sessions()
    yield
    close_bitwarden_sessions()


@pytest.fixture
def stub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> StubBw:
    return install_stub(tmp_path, monkeypatch)


def make(**overrides: Any) -> BitwardenSecretBackend:
    config: dict[str, Any] = {"server": SERVER, "organization": ORG_ID, "collection": COL_ID}
    config.update(overrides)
    return BitwardenSecretBackend(config)


def stored(stub: StubBw, name: str) -> dict[str, Any]:
    items = json.loads(stub.fixture.read_text(encoding="utf-8"))["items"]
    found = [i for i in items if i["name"] == name]
    assert len(found) == 1
    return found[0]  # type: ignore[no-any-return]


def test_write_support_is_signalled_but_secret_uris_stay_read_only() -> None:
    assert BitwardenSecretBackend.supports_write is True
    assert register().read_only is True


def test_write_item_creates_a_scoped_secure_note(stub: StubBw) -> None:
    make().write_item(
        "infrafoundry/prod/x", {"key_pem": SENTINEL, "uri": "u"}, hidden=("key_pem",), notes="n"
    )
    item = stored(stub, "infrafoundry/prod/x")
    assert item["type"] == 2
    assert item["organizationId"] == ORG_ID
    assert item["collectionIds"] == [COL_ID]
    assert item["notes"] == "n"
    types = {f["name"]: f["type"] for f in item["fields"]}
    assert types == {"key_pem": 1, "uri": 0}
    assert "create" in stub.subcommands() and "encode" in stub.subcommands()


def test_write_item_edits_an_existing_item_in_place(stub: StubBw) -> None:
    backend = make()
    backend.write_item("infrafoundry/prod/x", {"a": "1", "b": "2"})
    first_id = stored(stub, "infrafoundry/prod/x")["id"]
    backend.write_item("infrafoundry/prod/x", {"a": "3"})
    item = stored(stub, "infrafoundry/prod/x")
    assert item["id"] == first_id
    assert {f["name"]: f["value"] for f in item["fields"]} == {"a": "3"}
    assert "edit" in stub.subcommands()
    assert item["organizationId"] == ORG_ID


def test_values_reach_bw_only_on_stdin(stub: StubBw, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    make().write_item("infrafoundry/prod/x", {"key_pem": SENTINEL}, hidden=("key_pem",))
    calls = stub.calls()
    assert SENTINEL not in json.dumps(calls)
    assert SENTINEL not in caplog.text
    writes = [c for c in calls if c["argv"][0] in ("encode", "create")]
    assert writes and all(c["stdin_len"] > 0 for c in writes)


def test_a_failed_write_names_only_the_subcommand(
    stub: StubBw, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = make()
    backend.write_item("infrafoundry/prod/seed", {"a": "1"})
    monkeypatch.setenv("STUB_BW_FAIL", "create")
    with pytest.raises(SecretBackendError) as err:
        backend.write_item("infrafoundry/prod/x", {"key_pem": SENTINEL})
    assert str(err.value) == "bw create failed (exit 1)"
    assert SENTINEL not in str(err.value)


def test_a_read_back_mismatch_names_the_field(
    stub: StubBw, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STUB_BW_DROP_FIELD", "uri")
    with pytest.raises(SecretBackendError, match=r"differs after writing in fields: uri") as err:
        make().write_item("infrafoundry/prod/x", {"key_pem": SENTINEL, "uri": "u"})
    assert SENTINEL not in str(err.value)


def test_an_empty_value_round_trips(stub: StubBw) -> None:
    backend = make()
    backend.write_item("infrafoundry/prod/x", {"uri": ""})
    assert backend.read_items("infrafoundry/prod/x") == {"infrafoundry/prod/x": {"uri": ""}}


def test_read_items_filters_by_exact_prefix(stub: StubBw) -> None:
    backend = make()
    backend.write_item("infrafoundry/prod/acme-certificate/a", {"k": "1"})
    backend.write_item("infrafoundry/prod2/acme-certificate/b", {"k": "2"})
    backend.write_item("other/infrafoundry/prod/acme-certificate/c", {"k": "3"})
    assert backend.read_items("infrafoundry/prod/") == {
        "infrafoundry/prod/acme-certificate/a": {"k": "1"}
    }
    assert backend.read_items("nothing/") == {}


def test_read_items_rejects_duplicate_names(stub: StubBw) -> None:
    backend = make()
    backend.write_item("dup/x", {"k": "1"})
    items = json.loads(stub.fixture.read_text(encoding="utf-8"))
    twin = dict(next(i for i in items["items"] if i["name"] == "dup/x"), id="x-twin")
    items["items"].append(twin)
    stub.fixture.write_text(json.dumps(items), encoding="utf-8")
    with pytest.raises(SecretBackendError, match="ambiguous"):
        backend.read_items("dup/")


def test_set_secret_merges_into_existing_fields(stub: StubBw) -> None:
    backend = make()
    backend.write_item("cfg/db", {"user": "u"}, hidden=("user",))
    backend.set_secret("cfg/db/password", SENTINEL)
    item = stored(stub, "cfg/db")
    assert {f["name"]: f["value"] for f in item["fields"]} == {"user": "u", "password": SENTINEL}
    assert {f["name"]: f["type"] for f in item["fields"]} == {"user": 1, "password": 1}
    backend.set_secret("cfg/new/token", "t")
    assert {f["name"] for f in stored(stub, "cfg/new")["fields"]} == {"token"}


@pytest.mark.parametrize("key", ["nofield", "/field", "item/"])
def test_set_secret_rejects_a_bad_key(stub: StubBw, key: str) -> None:
    with pytest.raises(SecretBackendError):
        make().set_secret(key, "v")


# -- update_field / describe_field (secrets set) ------------------------------------------


def test_update_field_sets_the_login_password_only(stub: StubBw) -> None:
    backend = make()
    before = stored(stub, "Router Admin")
    backend.update_field("Router Admin/password", SENTINEL)
    after = stored(stub, "Router Admin")
    assert after["login"]["password"] == SENTINEL
    assert backend.get_secret("Router Admin/password") == SENTINEL
    assert after["login"]["username"] == before["login"]["username"]
    assert after["login"]["uris"] == before["login"]["uris"]
    assert after["fields"] == before["fields"]  # custom 'password' shadow untouched
    assert after["notes"] == before["notes"]
    assert after["id"] == before["id"]


def test_update_field_sets_username_and_notes(stub: StubBw) -> None:
    backend = make()
    backend.update_field("Router Admin/username", "new-user")
    backend.update_field("Router Admin/notes", "new notes")
    item = stored(stub, "Router Admin")
    assert item["login"]["username"] == "new-user"
    assert item["notes"] == "new notes"


def test_update_field_keeps_the_type_of_an_existing_custom_field(stub: StubBw) -> None:
    backend = make()
    backend.update_field("Router Admin/api_key", SENTINEL)
    fields = {f["name"]: f for f in stored(stub, "Router Admin")["fields"]}
    assert fields["api_key"]["value"] == SENTINEL
    assert fields["api_key"]["type"] == 1
    backend.write_item("cfg/app", {"url": "a"})
    backend.update_field("cfg/app/url", "b")
    row = stored(stub, "cfg/app")["fields"][0]
    assert (row["value"], row["type"]) == ("b", 0)


def test_update_field_adds_a_new_custom_field_hidden(stub: StubBw) -> None:
    backend = make()
    backend.update_field("Router Admin Backup/token", SENTINEL)
    item = stored(stub, "Router Admin Backup")
    assert item["fields"] == [{"name": "token", "value": SENTINEL, "type": 1}]
    assert item["login"]["password"] == "fixture-backup-789"


def test_update_field_never_creates_an_item(stub: StubBw) -> None:
    with pytest.raises(SecretNotFoundError, match="Nope"):
        make().update_field("Nope/password", SENTINEL)
    assert "create" not in stub.subcommands()
    assert "edit" not in stub.subcommands()


def test_update_field_refuses_login_fields_on_an_item_without_a_login(stub: StubBw) -> None:
    backend = make()
    backend.write_item("cfg/note", {"a": "1"})
    with pytest.raises(SecretBackendError, match="no login"):
        backend.update_field("cfg/note/password", SENTINEL)
    assert "edit" not in stub.subcommands()


@pytest.mark.parametrize("field", ["totp", "private_key", "public_key", "fingerprint"])
def test_unsettable_fields_are_refused(stub: StubBw, field: str) -> None:
    backend = make()
    with pytest.raises(SecretBackendError, match="cannot be set"):
        backend.update_field(f"Router Admin/{field}", SENTINEL)
    with pytest.raises(SecretBackendError, match="cannot be set"):
        backend.describe_field(f"Router Admin/{field}")
    assert "edit" not in stub.subcommands()


def _set_login(stub: StubBw, name: str, login: dict[str, Any] | None) -> None:
    items = json.loads(stub.fixture.read_text(encoding="utf-8"))
    for item in items["items"]:
        if item["name"] == name:
            if login is None:
                item.pop("login", None)
            else:
                item["login"] = login
    stub.fixture.write_text(json.dumps(items), encoding="utf-8")


def test_update_field_replaces_the_first_uri_keeping_the_rest(stub: StubBw) -> None:
    _set_login(
        stub,
        "Router Admin",
        {
            "username": "admin",
            "password": "p",
            "uris": [
                {"uri": "https://old.example.com", "match": 3},
                {"uri": "https://second.example.com"},
            ],
        },
    )
    backend = make()
    backend.update_field("Router Admin/uri", "https://192.0.2.10")
    login = stored(stub, "Router Admin")["login"]
    assert login["uris"] == [
        {"uri": "https://192.0.2.10", "match": 3},
        {"uri": "https://second.example.com"},
    ]
    assert (login["username"], login["password"]) == ("admin", "p")
    assert backend.get_secret("Router Admin/uri") == "https://192.0.2.10"
    assert tuple(backend.describe_field("Router Admin/uri")) == (True, True)


@pytest.mark.parametrize("login", [{"username": "b"}, {"username": "b", "uris": []}])
def test_update_field_adds_a_uri_when_the_list_is_empty(
    stub: StubBw, login: dict[str, Any]
) -> None:
    _set_login(stub, "Router Admin Backup", login)
    backend = make()
    assert tuple(backend.describe_field("Router Admin Backup/uri")) == (True, False)
    backend.update_field("Router Admin Backup/uri", "https://192.0.2.11")
    uris = stored(stub, "Router Admin Backup")["login"]["uris"]
    assert uris == [{"uri": "https://192.0.2.11", "match": None}]
    assert backend.get_secret("Router Admin Backup/uri") == "https://192.0.2.11"


def test_update_field_refuses_a_uri_on_an_item_without_a_login(stub: StubBw) -> None:
    backend = make()
    backend.write_item("cfg/note", {"a": "1"})
    with pytest.raises(SecretBackendError, match="no login"):
        backend.update_field("cfg/note/uri", "https://192.0.2.12")
    assert "edit" not in stub.subcommands()


def test_update_field_refuses_ambiguous_item_and_duplicate_field(stub: StubBw) -> None:
    backend = make()
    with pytest.raises(SecretBackendError, match="ambiguous"):
        backend.update_field("Twin/password", SENTINEL)
    with pytest.raises(SecretBackendError, match="2 custom fields"):
        backend.update_field("Router Admin/dup", SENTINEL)
    assert "edit" not in stub.subcommands()


def test_update_field_refuses_a_non_text_custom_field(stub: StubBw) -> None:
    items = json.loads(stub.fixture.read_text(encoding="utf-8"))
    for item in items["items"]:
        if item["name"] == "Router Admin Backup":
            item["fields"] = [{"name": "flag", "value": "true", "type": 2}]
    stub.fixture.write_text(json.dumps(items), encoding="utf-8")
    with pytest.raises(SecretBackendError, match="cannot be set"):
        make().update_field("Router Admin Backup/flag", SENTINEL)
    assert "edit" not in stub.subcommands()


def test_update_field_never_leaks_the_value(
    stub: StubBw, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(logging.DEBUG)
    backend = make()
    backend.update_field("Router Admin/password", SENTINEL)
    calls = stub.calls()
    assert SENTINEL not in json.dumps(calls)
    assert all(c["stdin_len"] > 0 for c in calls if c["argv"][0] in ("encode", "edit"))
    assert SENTINEL not in caplog.text
    monkeypatch.setenv("STUB_BW_FAIL", "edit")
    with pytest.raises(SecretBackendError) as exc:
        backend.update_field("Router Admin/password", SENTINEL)
    assert str(exc.value) == "bw edit failed (exit 1)"
    assert SENTINEL not in str(exc.value)


def test_describe_field_reports_existence_without_reading_values(stub: StubBw) -> None:
    backend = make()
    assert tuple(backend.describe_field("Router Admin/password")) == (True, True)
    assert tuple(backend.describe_field("Router Admin/api_key")) == (True, True)
    assert tuple(backend.describe_field("Router Admin Backup/token")) == (True, False)
    assert tuple(backend.describe_field("Nope/password")) == (False, False)


def test_describe_field_refuses_what_update_field_refuses(stub: StubBw) -> None:
    backend = make()
    backend.write_item("cfg/note", {"a": "1"})
    with pytest.raises(SecretBackendError, match="no login"):
        backend.describe_field("cfg/note/password")
    with pytest.raises(SecretBackendError, match="ambiguous"):
        backend.describe_field("Twin/password")
    with pytest.raises(SecretBackendError, match="2 custom fields"):
        backend.describe_field("Router Admin/dup")
    assert "edit" not in stub.subcommands()
    assert "edit" not in stub.subcommands()
    assert not any(c["argv"][:2] == ["get", "totp"] for c in stub.calls())


# -- update_field(create=True) (secrets set --create) --------------------------------------


def _items_named(stub: StubBw, name: str) -> int:
    items = json.loads(stub.fixture.read_text(encoding="utf-8"))["items"]
    return sum(1 for i in items if i["name"] == name)


@pytest.mark.parametrize("field", ["username", "password", "uri", "notes", "secret_key"])
def test_update_field_creates_a_missing_item_as_a_scoped_login(stub: StubBw, field: str) -> None:
    backend = make()
    assert backend.update_field(f"app/{field}", SENTINEL, create=True) is True
    item = stored(stub, "app")
    assert item["type"] == 1
    assert item["organizationId"] == ORG_ID
    assert item["collectionIds"] == [COL_ID]
    assert "secureNote" not in item
    expected = [{"name": field, "value": SENTINEL, "type": 1}] if field == "secret_key" else []
    assert item["fields"] == expected
    assert backend.get_secret(f"app/{field}") == SENTINEL


def test_login_fields_can_be_set_after_creating_with_a_custom_field(stub: StubBw) -> None:
    backend = make()
    assert backend.update_field("app/secret_key", SENTINEL, create=True) is True
    for field in ("username", "password", "uri"):
        assert backend.update_field(f"app/{field}", f"v-{field}", create=True) is False
        assert backend.get_secret(f"app/{field}") == f"v-{field}"
    assert backend.get_secret("app/secret_key") == SENTINEL
    assert _items_named(stub, "app") == 1


def test_create_on_an_existing_item_only_edits_the_named_field(stub: StubBw) -> None:
    before = stored(stub, "Router Admin")
    assert make().update_field("Router Admin/password", SENTINEL, create=True) is False
    after = stored(stub, "Router Admin")
    assert after == {**before, "login": {**before["login"], "password": SENTINEL}}
    assert "create" not in stub.subcommands()


@pytest.mark.parametrize(
    ("key", "match"),
    [
        ("app/totp", "cannot be set"),
        ("app/private_key", "cannot be set"),
        ("app/public_key", "cannot be set"),
        ("app/fingerprint", "cannot be set"),
        ("Twin/password", "ambiguous"),
        ("12345678-1234-4234-8234-123456789012/password", "named by UUID"),
    ],
)
def test_create_creates_nothing_for_a_refused_key(stub: StubBw, key: str, match: str) -> None:
    with pytest.raises(SecretBackendError, match=match):
        make().update_field(key, SENTINEL, create=True)
    assert "create" not in stub.subcommands()
    assert "edit" not in stub.subcommands()


def test_a_failing_lookup_creates_nothing(stub: StubBw, monkeypatch: pytest.MonkeyPatch) -> None:
    backend = make()
    backend.describe_field("Router Admin/password")  # establish the session first
    monkeypatch.setenv("STUB_BW_FAIL", "list")
    with pytest.raises(SecretBackendError):
        backend.update_field("app/password", SENTINEL, create=True)
    assert "create" not in stub.subcommands()


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"collection": None}, "a 'collection' is required"),
        ({"organization": None}, "'organization' is required"),
    ],
)
def test_create_needs_a_complete_scope(stub: StubBw, overrides: dict[str, Any], match: str) -> None:
    backend = make(**overrides)
    with pytest.raises(SecretBackendError, match=match):
        backend.update_field("app/password", SENTINEL, create=True)
    with pytest.raises(SecretBackendError, match=match):
        backend.describe_field("app/password", create=True)
    assert "create" not in stub.subcommands()
    assert backend.update_field("Router Admin/password", SENTINEL, create=True) is False


def test_create_without_any_scope_uses_the_own_vault(stub: StubBw) -> None:
    backend = make(organization=None, collection=None)
    assert backend.update_field("app/password", SENTINEL, create=True) is True
    item = stored(stub, "app")
    assert item["organizationId"] is None
    assert item["collectionIds"] is None


def test_create_never_leaks_the_value(
    stub: StubBw, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(logging.DEBUG)
    backend = make()
    backend.update_field("app/password", SENTINEL, create=True)
    calls = stub.calls()
    assert SENTINEL not in json.dumps(calls)
    assert all(c["stdin_len"] > 0 for c in calls if c["argv"][0] in ("encode", "create"))
    monkeypatch.setenv("STUB_BW_FAIL", "create")
    with pytest.raises(SecretBackendError) as exc:
        backend.update_field("other/password", SENTINEL, create=True)
    assert str(exc.value) == "bw create failed (exit 1)"
    assert SENTINEL not in caplog.text


def test_describe_field_with_create_writes_nothing(stub: StubBw) -> None:
    backend = make()
    assert tuple(backend.describe_field("app/password", create=True)) == (False, False)
    with pytest.raises(SecretBackendError, match="named by UUID"):
        backend.describe_field("12345678-1234-4234-8234-123456789012/password", create=True)
    assert "create" not in stub.subcommands()
    assert "edit" not in stub.subcommands()
