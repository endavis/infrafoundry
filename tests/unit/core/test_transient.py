"""Unit tests for transient provider instances (#1753)."""

from __future__ import annotations

import errno
import socket
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from infrafoundry.core import transient
from infrafoundry.core.transient import (
    Endpoint,
    TransientOfflineError,
    is_transient,
    offline_reason,
    probe_endpoint,
    provider_offline_reason,
    skipped_line,
    skipped_offline,
    transient_problems,
)

ENDPOINT = Endpoint("198.51.100.2", 22, 5.0)


def _env(openwrt: dict[str, Any]) -> SimpleNamespace:
    settings = {"openwrt": openwrt}
    return SimpleNamespace(
        provider_settings=settings, get_provider_settings=lambda base: settings.get(base)
    )


DEVICES = {
    "primary": "office",
    "devices": {
        "office": {"address": "192.0.2.1"},
        "travel-router": {"address": "198.51.100.2", "transient": True},
    },
}


def _raiser(exc: BaseException) -> Any:
    def connect(*_args: Any, **_kwargs: Any) -> Any:
        raise exc

    return connect


class TestProbe:
    @pytest.mark.parametrize(
        ("exc", "expected"),
        [
            (socket.gaierror(-2, "unknown"), "name does not resolve"),
            (ConnectionRefusedError(), "connection refused"),
            (TimeoutError(), "connection timed out"),
            (OSError(errno.EHOSTUNREACH, "x"), "no route to host"),
            (OSError(errno.ENETUNREACH, "x"), "no route to host"),
            (OSError(errno.EHOSTDOWN, "x"), "no route to host"),
        ],
    )
    def test_offline_errors_give_a_reason(self, exc: BaseException, expected: str) -> None:
        assert probe_endpoint(ENDPOINT, connect=_raiser(exc)) == expected

    def test_other_oserror_is_not_offline(self) -> None:
        assert probe_endpoint(ENDPOINT, connect=_raiser(OSError(errno.EACCES, "x"))) is None

    def test_success_closes_the_socket(self) -> None:
        sock = MagicMock()
        connect = MagicMock(return_value=sock)

        assert probe_endpoint(ENDPOINT, connect=connect) is None
        connect.assert_called_once_with(("198.51.100.2", 22), timeout=5.0)
        sock.close.assert_called_once()


class TestIsTransient:
    def test_true_for_map_entry(self) -> None:
        assert is_transient(_env(DEVICES), "openwrt@travel-router") is True

    def test_false_for_other_entry_and_primary(self) -> None:
        assert is_transient(_env(DEVICES), "openwrt@office") is False
        assert is_transient(_env(DEVICES), "openwrt") is False

    def test_true_for_primary_entry(self) -> None:
        cfg = {"devices": {"travel-router": {"address": "198.51.100.2", "transient": True}}}
        assert is_transient(_env(cfg), "openwrt") is True

    def test_true_for_flat_config(self) -> None:
        assert is_transient(_env({"address": "198.51.100.2", "transient": True}), "openwrt")

    def test_false_when_missing_or_not_true(self) -> None:
        assert is_transient(_env({"address": "198.51.100.2"}), "openwrt") is False
        assert is_transient(_env({"address": "x", "transient": "yes"}), "openwrt") is False

    def test_false_for_unsupported_provider(self) -> None:
        env = SimpleNamespace(
            get_provider_settings=lambda base: {"clusters": {"a": {"transient": True}}}
        )
        assert is_transient(env, "kubernetes@a") is False

    def test_false_for_a_mock_config(self) -> None:
        assert is_transient(MagicMock(), "openwrt") is False


class TestProblems:
    def test_valid_and_empty(self) -> None:
        assert transient_problems({"openwrt": DEVICES}) == []
        assert transient_problems(None) == []

    def test_non_bool(self) -> None:
        cfg = {"devices": {"a": {"address": "x", "transient": "yes"}}}
        problems = transient_problems({"openwrt": cfg})
        assert problems == ["provider_settings.openwrt.devices.a.transient must be true or false"]

    def test_flat_non_bool(self) -> None:
        assert transient_problems({"openwrt": {"address": "x", "transient": 1}})

    def test_beside_devices_map(self) -> None:
        cfg = {"transient": True, "devices": {"a": {"address": "x"}}}
        (problem,) = transient_problems({"openwrt": cfg})
        assert "cannot sit beside 'devices'" in problem

    def test_unsupported_provider(self) -> None:
        problems = transient_problems(
            {
                "kubernetes": {"clusters": {"a": {"transient": True}}},
                "opnsense": {"transient": True},
            }
        )
        assert len(problems) == 2
        assert all("does not support it" in p for p in problems)


class TestOfflineReason:
    def test_not_transient_never_probes(self) -> None:
        endpoint = MagicMock()
        probe = MagicMock()

        assert (
            offline_reason(_env(DEVICES), "openwrt@office", endpoint, strict=False, probe=probe)
            is None
        )
        endpoint.assert_not_called()
        probe.assert_not_called()

    def test_reachable(self) -> None:
        probe = MagicMock(return_value=None)
        env = _env(DEVICES)

        assert (
            offline_reason(
                env, "openwrt@travel-router", lambda: ENDPOINT, strict=False, probe=probe
            )
            is None
        )
        probe.assert_called_once_with(ENDPOINT)

    def test_offline(self) -> None:
        reason = offline_reason(
            _env(DEVICES),
            "openwrt@travel-router",
            lambda: ENDPOINT,
            strict=False,
            probe=lambda _e: "connection timed out",
        )
        assert reason == "connection timed out"

    def test_offline_strict_raises(self) -> None:
        with pytest.raises(TransientOfflineError, match="travel-router"):
            offline_reason(
                _env(DEVICES),
                "openwrt@travel-router",
                lambda: ENDPOINT,
                strict=True,
                probe=lambda _e: "connection refused",
            )

    def test_default_probe_is_looked_up_at_call_time(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(transient, "probe_endpoint", lambda _e: "patched")

        assert (
            offline_reason(_env(DEVICES), "openwrt@travel-router", lambda: ENDPOINT, strict=False)
            == "patched"
        )

    def test_provider_hook(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(transient, "probe_endpoint", lambda _e: "down")
        provider = SimpleNamespace(reachability_endpoint=lambda env: ENDPOINT)

        assert (
            provider_offline_reason(
                provider, "openwrt@travel-router", _env(DEVICES), "lab", strict=False
            )
            == "down"
        )

    def test_provider_without_hook_or_config(self) -> None:
        env = _env(DEVICES)
        assert (
            provider_offline_reason(object(), "openwrt@travel-router", env, "l", strict=False)
            is None
        )
        hooked = SimpleNamespace(reachability_endpoint=lambda env: ENDPOINT)
        assert (
            provider_offline_reason(hooked, "openwrt@travel-router", None, "l", strict=False)
            is None
        )


class TestSkippedHelpers:
    def test_skipped_offline(self) -> None:
        results = {"a": {"skipped": "offline"}, "b": {"resources": 1}, "c": "x"}
        assert skipped_offline(results) == ["a"]

    def test_non_mapping(self) -> None:
        assert skipped_offline(MagicMock()) == []
        assert skipped_offline(None) == []

    def test_line(self) -> None:
        assert skipped_line(["a", "b"]) == "Skipped (offline, not checked): a, b"
