"""The per-invocation connect-address registry (#1900, ADR-0056)."""

from __future__ import annotations

import threading
from collections.abc import Iterator

import pytest

from infrafoundry.core.connect_address import (
    connect_address_for,
    connect_addresses,
    parse_connect_addresses,
    poll_until,
    release_connect_address,
    replace_url_host,
    reset_for_tests,
)


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    reset_for_tests()
    yield
    reset_for_tests()


def test_parse_accepts_ontap() -> None:
    assert parse_connect_addresses(["ontap=192.0.2.1"]) == {"ontap": "192.0.2.1"}


def test_parse_accepts_primary_and_instance_and_normalises() -> None:
    parsed = parse_connect_addresses(["opnsense=192.0.2.1", "opnsense@fw-b=2001:DB8:0::1"])
    assert parsed == {"opnsense": "192.0.2.1", "opnsense@fw-b": "2001:db8::1"}


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("opnsense", "expected <provider-id>=<ip>"),
        ("opnsense=fw.example.com", "not an IP address"),
        ("opnsense=300.0.0.1", "not an IP address"),
        ("=192.0.2.1", "expected <provider-id>=<ip>"),
        ("proxmox=192.0.2.1", "#1900"),
    ],
)
def test_parse_rejects_bad_values(value: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_connect_addresses([value])


def test_parse_rejects_duplicate_id() -> None:
    with pytest.raises(ValueError, match="twice"):
        parse_connect_addresses(["opnsense=192.0.2.1", "opnsense=192.0.2.2"])


def test_context_sets_and_restores() -> None:
    with connect_addresses({"opnsense": "192.0.2.1"}):
        assert connect_address_for("opnsense") == "192.0.2.1"
        assert connect_address_for("opnsense@fw-b") is None
    assert connect_address_for("opnsense") is None


def test_context_restores_after_error() -> None:
    with pytest.raises(RuntimeError), connect_addresses({"opnsense": "192.0.2.1"}):
        raise RuntimeError("boom")
    assert connect_address_for("opnsense") is None


def test_release_removes_one_id_only() -> None:
    with connect_addresses({"opnsense": "192.0.2.1", "opnsense@fw-b": "192.0.2.2"}):
        release_connect_address("opnsense")
        assert connect_address_for("opnsense") is None
        assert connect_address_for("opnsense@fw-b") == "192.0.2.2"


def test_value_is_visible_from_a_worker_thread() -> None:
    seen: list[str | None] = []
    with connect_addresses({"opnsense": "192.0.2.1"}):
        worker = threading.Thread(target=lambda: seen.append(connect_address_for("opnsense")))
        worker.start()
        worker.join()
    assert seen == ["192.0.2.1"]


@pytest.mark.parametrize(
    ("url", "host", "expected"),
    [
        ("https://198.51.100.1/api", "192.0.2.1", "https://192.0.2.1/api"),
        ("https://fw.example.com:8443/x?y=1", "192.0.2.1", "https://192.0.2.1:8443/x?y=1"),
        ("https://198.51.100.1:8443", "2001:db8::1", "https://[2001:db8::1]:8443"),
    ],
)
def test_replace_url_host(url: str, host: str, expected: str) -> None:
    assert replace_url_host(url, host) == expected


def test_parse_accepts_mikrotik() -> None:
    assert parse_connect_addresses(["mikrotik=192.0.2.2"]) == {"mikrotik": "192.0.2.2"}


def test_parse_accepts_aiqum() -> None:
    assert parse_connect_addresses(["aiqum=192.0.2.10"]) == {"aiqum": "192.0.2.10"}


def test_parse_accepts_qnap() -> None:
    assert parse_connect_addresses(["qnap=192.0.2.10"]) == {"qnap": "192.0.2.10"}


class _Clock:
    """A fake clock whose ``sleep`` advances it."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_poll_until_true_on_first_probe_never_sleeps() -> None:
    clock = _Clock()
    assert poll_until(
        lambda: True,
        timeout=30,
        interval=5,
        retry_on=(OSError,),
        label="t",
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )
    assert clock.sleeps == []


def test_poll_until_retries_then_succeeds() -> None:
    clock = _Clock()
    answers: Iterator[object] = iter([OSError("down"), False, True])

    def probe() -> bool:
        value = next(answers)
        if isinstance(value, OSError):
            raise value
        return bool(value)

    assert poll_until(
        probe,
        timeout=30,
        interval=5,
        retry_on=(OSError,),
        label="t",
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )
    assert clock.sleeps == [5, 5]


def test_poll_until_returns_false_at_the_deadline() -> None:
    clock = _Clock()
    assert not poll_until(
        lambda: False,
        timeout=12,
        interval=5,
        retry_on=(OSError,),
        label="t",
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )
    assert clock.sleeps == [5, 5, 5]


def test_poll_until_propagates_other_exceptions() -> None:
    def probe() -> bool:
        raise KeyError("x")

    with pytest.raises(KeyError):
        poll_until(probe, timeout=30, interval=5, retry_on=(OSError,), label="t")
