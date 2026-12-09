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
from infrafoundry.secrets.protocol import SecretBackendError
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
    make().write_item("infrafoundry/prod/x", {"uri": ""})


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
