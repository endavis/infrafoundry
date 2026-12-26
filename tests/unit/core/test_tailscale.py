"""Structural regression tests for the Tailscale cloud-init module constants.

Guards ``TAILSCALE_MODULE_SOURCE`` against the failure mode that motivated
issue #767: the constant was set to ``"tailscale/cloudinit/tailscale"``,
flipping the 2nd and 3rd Terraform Registry path segments. Terraform's
registry source format is ``<namespace>/<name>/<provider>``, and the
canonical Tailscale cloud-init module lives at
``https://registry.terraform.io/modules/tailscale/tailscale/cloudinit``.
The wrong path returns HTTP 404 from the registry; ``terraform init``
fails before any rendered output is consumed.

These tests pin the constant against canonical registry coordinates
without performing any network call.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest
import requests

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.core.tailscale import (
    TAILSCALE_MODULE_SOURCE,
    TailnetDeviceCleanup,
    TailscaleSchemaError,
    create_auth_key,
    describe_destroy_cleanup,
    device_matches,
    device_online,
    ip_forwarding_part,
    plan_tailnet_cleanup,
    process_tailscale_config,
    remove_tailnet_devices,
    request_oauth_token,
)
from tests.helpers.mocks import requests_session_mock


def test_module_source_has_three_segments() -> None:
    """``TAILSCALE_MODULE_SOURCE`` must be a 3-segment slash-separated path.

    Guards against accidental flattening (e.g. ``"tailscale/tailscale-cloudinit"``)
    or an extra segment getting introduced. Terraform Registry sources are
    always exactly ``<namespace>/<name>/<provider>``.
    """
    parts = TAILSCALE_MODULE_SOURCE.split("/")
    assert len(parts) == 3, (
        f"Expected 3 slash-separated segments, got {len(parts)}: {TAILSCALE_MODULE_SOURCE!r}"
    )


def test_module_source_segments_match_canonical_registry_path() -> None:
    """``TAILSCALE_MODULE_SOURCE`` segments must equal the canonical path.

    The canonical Tailscale cloud-init module is published at
    ``https://registry.terraform.io/modules/tailscale/tailscale/cloudinit``.
    Per Terraform Registry conventions, the module-block ``source`` is
    ``<namespace>/<name>/<provider>``. This test would have caught the
    original bug (#767), where the 2nd and 3rd segments were flipped
    to ``"tailscale/cloudinit/tailscale"`` (HTTP 404).
    """
    namespace, name, provider = TAILSCALE_MODULE_SOURCE.split("/")
    assert (namespace, name, provider) == ("tailscale", "tailscale", "cloudinit")


# ---------------------------------------------------------------------------
# OAuth auth mode (issue #1311)
# ---------------------------------------------------------------------------


def _oauth_resource(
    *, tags: Any = ("tag:example",), oauth: dict[str, Any] | None = None
) -> ResourceConfig:
    oauth_block: dict[str, Any] = (
        oauth
        if oauth is not None
        else {
            "client_id_secret": "tailscale.oauth_client_id",
            "client_secret_secret": "tailscale.oauth_client_secret",
        }
    )
    tailscale: dict[str, Any] = {"auth": {"oauth": oauth_block}, "ephemeral": True}
    if tags is not None:
        tailscale["advertise_tags"] = list(tags) if isinstance(tags, tuple) else tags
    return ResourceConfig(
        name="node-a", type="instance", provider="oci", config={"tailscale": tailscale}
    )


class TestOAuthMode:
    def test_client_secret_becomes_auth_key_var(self) -> None:
        resource = _oauth_resource()
        cfg = process_tailscale_config(resource, base64_encode=True)
        assert cfg is not None
        assert cfg["auth_mode"] == "oauth"
        assert cfg["auth_key_var"] == "tailscale_oauth_client_secret"
        assert "oauth_client_id_var" not in cfg
        assert "oauth_client_secret_var" not in cfg

    def test_only_client_secret_ref_added_to_terraform_secrets(self) -> None:
        resource = _oauth_resource()
        process_tailscale_config(resource, base64_encode=True)
        assert resource.config["terraform_secrets"] == ["tailscale.oauth_client_secret"]

    def test_client_id_secret_is_optional(self) -> None:
        resource = _oauth_resource(oauth={"client_secret_secret": "tailscale.oauth_client_secret"})
        cfg = process_tailscale_config(resource, base64_encode=True)
        assert cfg is not None
        assert cfg["auth_key_var"] == "tailscale_oauth_client_secret"

    @pytest.mark.parametrize("bad", ["", 5])
    def test_client_id_secret_invalid_rejected(self, bad: Any) -> None:
        resource = _oauth_resource(
            oauth={
                "client_id_secret": bad,
                "client_secret_secret": "tailscale.oauth_client_secret",
            }
        )
        with pytest.raises(TailscaleSchemaError, match="client_id_secret"):
            process_tailscale_config(resource, base64_encode=True)

    def test_client_secret_secret_required(self) -> None:
        resource = _oauth_resource(oauth={"client_id_secret": "tailscale.oauth_client_id"})
        with pytest.raises(TailscaleSchemaError, match="client_secret_secret"):
            process_tailscale_config(resource, base64_encode=True)

    @pytest.mark.parametrize("tags", [None, []])
    def test_missing_or_empty_tags_rejected(self, tags: Any) -> None:
        resource = _oauth_resource(tags=tags)
        with pytest.raises(TailscaleSchemaError, match="advertise_tags"):
            process_tailscale_config(resource, base64_encode=True)


class TestAuthKeyModeUnchanged:
    def test_auth_key_mode_needs_no_tags(self) -> None:
        resource = ResourceConfig(
            name="node-a",
            type="instance",
            provider="oci",
            config={"tailscale": {"auth": {"auth_key_secret": "tailscale.auth_key"}}},
        )
        cfg = process_tailscale_config(resource, base64_encode=False)
        assert cfg is not None
        assert cfg["auth_mode"] == "auth_key"
        assert cfg["auth_key_var"] == "tailscale_auth_key"
        assert resource.config["terraform_secrets"] == ["tailscale.auth_key"]


# ---------------------------------------------------------------------------
# Tailnet device cleanup on destroy (issue #1401)
# ---------------------------------------------------------------------------

CLIENT_ID = "placeholder-client-id"
CLIENT_SECRET = "placeholder-client-secret"
TOKEN = "placeholder-access-token"
SECRETS: dict[str, Any] = {
    "tailscale": {"oauth_client_id": CLIENT_ID, "oauth_client_secret": CLIENT_SECRET}
}


def _target(hostname: str = "node-a", tags: tuple[str, ...] = ("tag:example",)) -> Any:
    return TailnetDeviceCleanup(
        resource_name=hostname,
        hostname=hostname,
        tags=tags,
        client_id_ref="tailscale.oauth_client_id",
        client_secret_ref="tailscale.oauth_client_secret",
    )


def _resp(status: int = 200, body: Any = None) -> Any:
    return MagicMock(status_code=status, json=lambda: body)


def _session(
    devices: list[dict[str, Any]], delete_status: int = 200, token_status: int = 200
) -> Any:
    session = requests_session_mock()
    session.post.return_value = _resp(token_status, {"access_token": TOKEN})
    session.get.return_value = _resp(200, {"devices": devices})
    session.delete.return_value = _resp(delete_status)
    return session


class TestAdvertiseExitNodeSchema:
    def test_defaults_to_false(self) -> None:
        cfg = process_tailscale_config(_oauth_resource(), base64_encode=False)
        assert cfg is not None
        assert cfg["advertise_exit_node"] is False

    def test_accepts_true(self) -> None:
        resource = _oauth_resource()
        resource.config["tailscale"]["advertise_exit_node"] = True
        cfg = process_tailscale_config(resource, base64_encode=False)
        assert cfg is not None
        assert cfg["advertise_exit_node"] is True

    @pytest.mark.parametrize("value", ["yes", 1])
    def test_rejects_non_bool(self, value: Any) -> None:
        resource = _oauth_resource()
        resource.config["tailscale"]["advertise_exit_node"] = value
        with pytest.raises(TailscaleSchemaError, match="advertise_exit_node"):
            process_tailscale_config(resource, base64_encode=False)


class TestIpForwardingPart:
    """The generated sysctl.d part that persists forwarding across reboots (#1765)."""

    @staticmethod
    def _parts(**fields: Any) -> list[dict[str, Any]]:
        resource = _oauth_resource()
        resource.config["tailscale"].update(fields)
        cfg = process_tailscale_config(resource, base64_encode=False)
        assert cfg is not None
        parts: list[dict[str, Any]] = cfg["additional_parts"]
        return parts

    def test_present_for_exit_node(self) -> None:
        parts = self._parts(advertise_exit_node=True)
        assert parts == [ip_forwarding_part()]
        assert "/etc/sysctl.d/99-tailscale.conf" in parts[0]["content"]
        assert "net.ipv4.ip_forward = 1" in parts[0]["content"]
        assert "net.ipv6.conf.all.forwarding = 1" in parts[0]["content"]
        assert parts[0]["content_type"] == "text/x-shellscript"
        assert "${" not in parts[0]["content"]

    def test_present_for_advertise_routes(self) -> None:
        assert self._parts(advertise_routes=["192.0.2.0/24"]) == [ip_forwarding_part()]

    @pytest.mark.parametrize(
        "extra", [{}, {"advertise_exit_node": False}, {"advertise_routes": []}]
    )
    def test_absent_otherwise(self, extra: dict[str, Any]) -> None:
        assert self._parts(**extra) == []

    def test_comes_after_user_parts(self) -> None:
        user = {"filename": "mine.sh", "content_type": "text/x-shellscript", "content": "#!/bin/sh"}
        parts = self._parts(advertise_exit_node=True, additional_parts=[user])
        assert parts == [user, ip_forwarding_part()]


class TestRemoveOnDestroySchema:
    def test_defaults_to_true(self) -> None:
        cfg = process_tailscale_config(_oauth_resource(), base64_encode=False)
        assert cfg is not None
        assert cfg["remove_on_destroy"] is True

    def test_accepts_false(self) -> None:
        resource = _oauth_resource()
        resource.config["tailscale"]["remove_on_destroy"] = False
        cfg = process_tailscale_config(resource, base64_encode=False)
        assert cfg is not None
        assert cfg["remove_on_destroy"] is False

    @pytest.mark.parametrize("value", ["no", 1])
    def test_rejects_non_bool(self, value: Any) -> None:
        resource = _oauth_resource()
        resource.config["tailscale"]["remove_on_destroy"] = value
        with pytest.raises(TailscaleSchemaError):
            process_tailscale_config(resource, base64_encode=False)

    def test_oauth_auth_info_carries_client_id_ref(self) -> None:
        from infrafoundry.core.tailscale import _validate_auth_block

        with_id = _validate_auth_block(
            "node-a", {"oauth": {"client_id_secret": "a.b", "client_secret_secret": "a.c"}}
        )
        without = _validate_auth_block("node-a", {"oauth": {"client_secret_secret": "a.c"}})
        assert with_id["client_id_ref"] == "a.b"
        assert without["client_id_ref"] is None


class TestPlanTailnetCleanup:
    def test_oauth_resource_becomes_target(self) -> None:
        targets, messages = plan_tailnet_cleanup([_oauth_resource()])
        assert messages == []
        assert targets == [
            TailnetDeviceCleanup(
                resource_name="node-a",
                hostname="node-a",
                tags=("tag:example",),
                client_id_ref="tailscale.oauth_client_id",
                client_secret_ref="tailscale.oauth_client_secret",
            )
        ]

    def test_custom_hostname_honoured(self) -> None:
        resource = _oauth_resource()
        resource.config["tailscale"]["hostname"] = "node-b"
        targets, _ = plan_tailnet_cleanup([resource])
        assert targets[0].hostname == "node-b"

    def test_no_tailscale_block_ignored(self) -> None:
        plain = ResourceConfig(name="x", type="instance", provider="oci", config={})
        assert plan_tailnet_cleanup([plain]) == ([], [])

    def test_remove_on_destroy_false_skipped(self) -> None:
        resource = _oauth_resource()
        resource.config["tailscale"]["remove_on_destroy"] = False
        targets, messages = plan_tailnet_cleanup([resource])
        assert targets == []
        assert "remove_on_destroy" in messages[0]

    def test_auth_key_skipped(self) -> None:
        resource = ResourceConfig(
            name="node-a",
            type="instance",
            provider="oci",
            config={"tailscale": {"auth": {"auth_key_secret": "tailscale.key"}}},
        )
        targets, messages = plan_tailnet_cleanup([resource])
        assert targets == []
        assert "auth key" in messages[0]

    def test_missing_client_id_skipped(self) -> None:
        resource = _oauth_resource(oauth={"client_secret_secret": "tailscale.oauth_client_secret"})
        targets, messages = plan_tailnet_cleanup([resource])
        assert targets == []
        assert "client_id_secret" in messages[0]

    def test_invalid_block_reports_without_raising(self) -> None:
        resource = _oauth_resource(tags=None)
        targets, messages = plan_tailnet_cleanup([resource])
        assert targets == []
        assert len(messages) == 1

    def test_input_not_mutated(self) -> None:
        resource = _oauth_resource()
        plan_tailnet_cleanup([resource])
        assert "terraform_secrets" not in resource.config


class TestDeviceMatches:
    def test_hostname_and_tag(self) -> None:
        assert device_matches(
            {"hostname": "node-a", "tags": ["tag:example"]}, "node-a", ["tag:example"]
        )

    def test_no_shared_tag(self) -> None:
        assert not device_matches(
            {"hostname": "node-a", "tags": ["tag:other"]}, "node-a", ["tag:example"]
        )

    def test_different_hostname(self) -> None:
        assert not device_matches(
            {"hostname": "node-b", "tags": ["tag:example"]}, "node-a", ["tag:example"]
        )

    def test_case_insensitive(self) -> None:
        assert device_matches(
            {"hostname": "NODE-A", "tags": ["tag:example"]}, "node-a", ["tag:Example"]
        )

    def test_no_tags_key(self) -> None:
        assert not device_matches({"hostname": "node-a"}, "node-a", ["tag:example"])


class TestRemoveTailnetDevices:
    def test_happy_path(self) -> None:
        devices = [
            {"id": "100000000001", "hostname": "node-a", "tags": ["tag:example"]},
            {"id": "100000000002", "hostname": "node-a", "tags": ["tag:other"]},
        ]
        session = _session(devices)
        report = remove_tailnet_devices([_target()], SECRETS, session=session)
        session.post.assert_called_once()
        assert session.post.call_args.kwargs["data"] == {
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
        }
        assert session.get.call_args.args[0].endswith("/tailnet/-/devices")
        assert session.get.call_args.kwargs["headers"] == {"Authorization": f"Bearer {TOKEN}"}
        session.delete.assert_called_once()
        assert session.delete.call_args.args[0].endswith("/device/100000000001")
        assert len(report.removed) == 1
        assert report.warnings == []

    def test_offline_collision_copies_all_deleted(self) -> None:
        # Changed for #2053: unreadable state counts as online, so the copies are offline here.
        devices = [
            _device("100000000001", "node-a", "tag:example", connectedToControl=False),
            _device("100000000002", "node-a", "tag:example", connectedToControl=False),
        ]
        session = _session(devices)
        report = remove_tailnet_devices([_target()], SECRETS, session=session, now=NOW)
        assert session.delete.call_count == 2
        assert len(report.removed) == 2

    def test_offline_copies_and_the_only_online_device_deleted(self) -> None:
        devices = [
            _device("1", "node-a", "tag:example", connectedToControl=False),
            _device("2", "node-a", "tag:example", connectedToControl=True),
        ]
        session = _session(devices)
        report = remove_tailnet_devices([_target()], SECRETS, session=session, now=NOW)
        assert session.delete.call_count == 2
        assert report.warnings == []

    def test_several_online_devices_none_deleted_and_listed(self) -> None:
        devices = [
            {**_device("1", "node-a", "tag:example", connectedToControl=True), "name": "n.a"},
            {**_device("2", "node-a", "tag:example", connectedToControl=True), "name": "n.b"},
        ]
        session = _session(devices)
        report = remove_tailnet_devices([_target()], SECRETS, session=session, now=NOW)
        session.delete.assert_not_called()
        assert len(report.warnings) == 1
        assert "'n.a' (device 1)" in report.warnings[0]
        assert "'n.b' (device 2)" in report.warnings[0]
        assert CLIENT_SECRET not in report.warnings[0]

    def test_several_online_still_deletes_the_offline_ones(self) -> None:
        devices = [
            _device("1", "node-a", "tag:example", connectedToControl=True),
            _device("2", "node-a", "tag:example", connectedToControl=True),
            _device("3", "node-a", "tag:example", connectedToControl=False),
        ]
        session = _session(devices)
        report = remove_tailnet_devices([_target()], SECRETS, session=session, now=NOW)
        session.delete.assert_called_once()
        assert session.delete.call_args.args[0].endswith("/device/3")
        assert len(report.warnings) == 1

    def test_unreadable_state_counts_as_online(self) -> None:
        devices = [
            _device("1", "node-a", "tag:example"),
            _device("2", "node-a", "tag:example"),
        ]
        session = _session(devices)
        report = remove_tailnet_devices([_target()], SECRETS, session=session, now=NOW)
        session.delete.assert_not_called()
        assert len(report.warnings) == 1

    def test_last_seen_decides_when_no_connected_flag(self) -> None:
        devices = [
            _device("1", "node-a", "tag:example", lastSeen="2030-01-01T11:00:00Z"),
            _device("2", "node-a", "tag:example", lastSeen="2030-01-01T11:59:00Z"),
            _device("3", "node-a", "tag:example", lastSeen="2030-01-01T11:58:00Z"),
        ]
        session = _session(devices)
        remove_tailnet_devices([_target()], SECRETS, session=session, now=NOW)
        session.delete.assert_called_once()
        assert session.delete.call_args.args[0].endswith("/device/1")

    def test_no_match_skipped(self) -> None:
        session = _session([])
        report = remove_tailnet_devices([_target()], SECRETS, session=session)
        session.delete.assert_not_called()
        assert len(report.skipped) == 1

    def test_shared_credentials_fetch_once(self) -> None:
        session = _session([])
        remove_tailnet_devices([_target("node-a"), _target("node-b")], SECRETS, session=session)
        assert session.post.call_count == 1
        assert session.get.call_count == 1

    def test_token_failure_warns(self) -> None:
        session = _session([], token_status=401)
        report = remove_tailnet_devices([_target()], SECRETS, session=session)
        assert "401" in report.warnings[0]
        session.get.assert_not_called()

    def test_device_list_connection_error_warns(self) -> None:
        session = _session([])
        session.get.side_effect = requests.ConnectionError("boom")
        report = remove_tailnet_devices([_target()], SECRETS, session=session)
        assert len(report.warnings) == 1

    def test_delete_failure_does_not_stop_others(self) -> None:
        devices = [
            _device("100000000001", "node-a", "tag:example", connectedToControl=False),
            _device("100000000002", "node-a", "tag:example", connectedToControl=False),
        ]
        session = _session(devices)
        session.delete.side_effect = [_resp(403), _resp(200)]
        report = remove_tailnet_devices([_target()], SECRETS, session=session)
        assert session.delete.call_count == 2
        assert "403" in report.warnings[0]
        assert len(report.removed) == 1

    @pytest.mark.parametrize("secrets", [None, {"tailscale": {"oauth_client_id": CLIENT_ID}}])
    def test_missing_secret_warns_with_ref(self, secrets: Any) -> None:
        session = _session([])
        report = remove_tailnet_devices([_target()], secrets, session=session)
        assert "tailscale.oauth_client_secret" in report.warnings[0]
        session.post.assert_not_called()

    def test_no_secret_leakage(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.DEBUG)
        for session in (
            _session([], token_status=401),
            _session(
                [{"id": "1", "hostname": "node-a", "tags": ["tag:example"]}], delete_status=500
            ),
        ):
            report = remove_tailnet_devices([_target()], SECRETS, session=session)
            text = " ".join(report.removed + report.skipped + report.warnings) + caplog.text
            assert CLIENT_SECRET not in text
            assert TOKEN not in text


class TestMintHelpers:
    def test_request_oauth_token_returns_token(self) -> None:
        session = requests_session_mock()
        session.post.return_value = _resp(200, {"access_token": "fake-token"})
        assert request_oauth_token(session, "https://api.example.com", "cid", "csec", 5.0) == (
            "fake-token"
        )
        assert session.post.call_args.args[0] == "https://api.example.com/oauth/token"
        assert session.post.call_args.kwargs["data"] == {
            "client_id": "cid",
            "client_secret": "csec",
        }

    def test_request_oauth_token_status_only_error(self) -> None:
        session = requests_session_mock()
        session.post.return_value = _resp(401, {"error": "csec"})
        with pytest.raises(RuntimeError, match="HTTP 401") as info:
            request_oauth_token(session, "https://api.example.com", "cid", "csec", 5.0)
        assert "csec" not in str(info.value)

    def test_request_oauth_token_rejects_non_string(self) -> None:
        session = requests_session_mock()
        session.post.return_value = _resp(200, {"access_token": 5})
        with pytest.raises(TypeError):
            request_oauth_token(session, "https://api.example.com", "cid", "csec", 5.0)

    def _create(self, session: MagicMock) -> str:
        return create_auth_key(
            session,
            "https://api.example.com",
            "fake-token",
            tags=["tag:example"],
            ephemeral=True,
            preauthorized=False,
            expiry_seconds=600,
            description="d",
            timeout=5.0,
        )

    def test_create_auth_key_request_and_result(self) -> None:
        session = requests_session_mock()
        session.post.return_value = _resp(200, {"key": "tskey-auth-fake"})
        assert self._create(session) == "tskey-auth-fake"
        call = session.post.call_args
        assert call.args[0] == "https://api.example.com/tailnet/-/keys"
        assert call.kwargs["headers"] == {"Authorization": "Bearer fake-token"}
        assert call.kwargs["json"] == {
            "capabilities": {
                "devices": {
                    "create": {
                        "reusable": False,
                        "ephemeral": True,
                        "preauthorized": False,
                        "tags": ["tag:example"],
                    }
                }
            },
            "expirySeconds": 600,
            "description": "d",
        }

    def test_create_auth_key_status_only_error(self) -> None:
        session = requests_session_mock()
        session.post.return_value = _resp(403, {"message": "tskey-auth-leak"})
        with pytest.raises(RuntimeError, match="HTTP 403") as info:
            self._create(session)
        assert "leak" not in str(info.value)

    def test_create_auth_key_rejects_non_string_key(self) -> None:
        session = requests_session_mock()
        session.post.return_value = _resp(200, {"key": ["x"]})
        with pytest.raises(TypeError):
            self._create(session)


class TestMintErrorDetail:
    """The API ``message`` is appended to mint errors, redacted and defensive (#1514)."""

    def _token(self, session: MagicMock) -> str:
        return request_oauth_token(session, "https://api.example.com", "cid", "csec-secret", 5.0)

    def _key(self, session: MagicMock) -> str:
        return create_auth_key(
            session,
            "https://api.example.com",
            "tok-secret",
            tags=["tag:example"],
            ephemeral=True,
            preauthorized=False,
            expiry_seconds=600,
            description="d",
            timeout=5.0,
        )

    def test_key_error_includes_message(self) -> None:
        session = requests_session_mock()
        session.post.return_value = _resp(400, {"message": "keys: description had invalid chars"})
        with pytest.raises(RuntimeError) as info:
            self._key(session)
        assert str(info.value) == (
            "auth key request failed with HTTP 400: keys: description had invalid chars"
        )

    def test_token_error_includes_message(self) -> None:
        session = requests_session_mock()
        session.post.return_value = _resp(401, {"message": "invalid client"})
        with pytest.raises(RuntimeError) as info:
            self._token(session)
        assert str(info.value) == "token request failed with HTTP 401: invalid client"

    @pytest.mark.parametrize(
        "body",
        [None, {}, {"message": 5}, {"message": ""}, ["message"], "text"],
    )
    def test_falls_back_to_status_only(self, body: Any) -> None:
        for call, text in ((self._key, "auth key"), (self._token, "token")):
            session = requests_session_mock()
            session.post.return_value = _resp(500, body)
            with pytest.raises(RuntimeError) as info:
                call(session)
            assert str(info.value) == f"{text} request failed with HTTP 500"

    def test_falls_back_when_body_is_not_json(self) -> None:
        def _raise() -> Any:
            raise ValueError("not json")

        for call, text in ((self._key, "auth key"), (self._token, "token")):
            session = requests_session_mock()
            session.post.return_value = MagicMock(status_code=502, json=_raise)
            with pytest.raises(RuntimeError) as info:
                call(session)
            assert str(info.value) == f"{text} request failed with HTTP 502"

    def test_key_like_tokens_in_message_are_redacted(self) -> None:
        session = requests_session_mock()
        session.post.return_value = _resp(400, {"message": "bad tskey-auth-AbC_1-x and tskey-k1"})
        with pytest.raises(RuntimeError) as info:
            self._key(session)
        assert str(info.value) == (
            "auth key request failed with HTTP 400: bad [redacted] and [redacted]"
        )

    def test_passed_in_secrets_never_appear(self) -> None:
        for call in (self._key, self._token):
            session = requests_session_mock()
            session.post.return_value = _resp(403, {"message": "forbidden"})
            with pytest.raises(RuntimeError) as info:
                call(session)
            text = f"{info.value} {info.value!r}"
            assert "csec-secret" not in text
            assert "tok-secret" not in text


# ---------------------------------------------------------------------------
# cleanup_devices (issue #1776)
# ---------------------------------------------------------------------------

NOW = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
EXTRA = {"hostname": "app", "tags": ["tag:k8s"]}


def _resource_with_cleanup(entries: Any = None, **tailscale: Any) -> ResourceConfig:
    resource = _oauth_resource()
    if entries is not None:
        resource.config["tailscale"]["cleanup_devices"] = entries
    resource.config["tailscale"].update(tailscale)
    return resource


class TestCleanupDevicesSchema:
    def test_defaults_to_empty(self) -> None:
        cfg = process_tailscale_config(_oauth_resource(), base64_encode=False)
        assert cfg is not None
        assert cfg["cleanup_devices"] == []

    def test_valid_entries_pass_through(self) -> None:
        cfg = process_tailscale_config(_resource_with_cleanup([EXTRA]), base64_encode=False)
        assert cfg is not None
        assert cfg["cleanup_devices"] == [EXTRA]

    @pytest.mark.parametrize(
        "entries",
        [
            "app",
            ["app"],
            [{"tags": ["tag:k8s"]}],
            [{"hostname": "", "tags": ["tag:k8s"]}],
            [{"hostname": "app"}],
            [{"hostname": "app", "tags": []}],
            [{"hostname": "app", "tags": "tag:k8s"}],
            [{"hostname": "app", "tags": ["k8s"]}],
            [{"hostname": "app", "tags": ["tag:k8s"], "glob": "*"}],
        ],
    )
    def test_rejects_invalid_shapes(self, entries: Any) -> None:
        with pytest.raises(TailscaleSchemaError, match="cleanup_devices"):
            process_tailscale_config(_resource_with_cleanup(entries), base64_encode=False)


class TestPlanCleanupDevices:
    def test_flag_off_ignores_entries(self) -> None:
        targets, _ = plan_tailnet_cleanup([_resource_with_cleanup([EXTRA])])
        assert [t.hostname for t in targets] == ["node-a"]

    def test_flag_on_appends_skip_online_targets(self) -> None:
        targets, _ = plan_tailnet_cleanup(
            [_resource_with_cleanup([EXTRA])], include_cleanup_devices=True
        )
        assert [(t.hostname, t.tags, t.skip_online) for t in targets] == [
            ("node-a", ("tag:example",), False),
            ("app", ("tag:k8s",), True),
        ]
        assert targets[1].client_id_ref == "tailscale.oauth_client_id"

    def test_opt_out_suppresses_entries(self) -> None:
        resource = _resource_with_cleanup([EXTRA], remove_on_destroy=False)
        targets, _ = plan_tailnet_cleanup([resource], include_cleanup_devices=True)
        assert targets == []

    def test_auth_key_suppresses_entries(self) -> None:
        resource = ResourceConfig(
            name="node-a",
            type="instance",
            provider="oci",
            config={
                "tailscale": {
                    "auth": {"auth_key_secret": "tailscale.key"},
                    "cleanup_devices": [EXTRA],
                }
            },
        )
        targets, _ = plan_tailnet_cleanup([resource], include_cleanup_devices=True)
        assert targets == []

    def test_missing_client_id_suppresses_entries(self) -> None:
        resource = _oauth_resource(oauth={"client_secret_secret": "tailscale.oauth_client_secret"})
        resource.config["tailscale"]["cleanup_devices"] = [EXTRA]
        targets, _ = plan_tailnet_cleanup([resource], include_cleanup_devices=True)
        assert targets == []

    def test_duplicates_across_instances_collapse(self) -> None:
        first = _resource_with_cleanup([EXTRA])
        second = _resource_with_cleanup([EXTRA])
        second.name = "node-b"
        second.config["tailscale"]["hostname"] = "node-b"
        targets, _ = plan_tailnet_cleanup([first, second], include_cleanup_devices=True)
        assert sorted(t.hostname for t in targets) == ["app", "node-a", "node-b"]


class TestDeviceOnline:
    def test_connected_flag_wins(self) -> None:
        old = (NOW - timedelta(days=1)).isoformat()
        assert device_online({"connectedToControl": True, "lastSeen": old}, now=NOW) is True
        assert (
            device_online({"connectedToControl": False, "lastSeen": NOW.isoformat()}, now=NOW)
            is False
        )

    def test_recent_last_seen_is_online(self) -> None:
        seen = (NOW - timedelta(minutes=1)).isoformat().replace("+00:00", "Z")
        assert device_online({"lastSeen": seen}, now=NOW) is True

    def test_old_last_seen_is_offline(self) -> None:
        seen = (NOW - timedelta(hours=1)).isoformat()
        assert device_online({"lastSeen": seen}, now=NOW) is False

    @pytest.mark.parametrize("device", [{}, {"lastSeen": "not a date"}, {"lastSeen": 5}])
    def test_unknown(self, device: dict[str, Any]) -> None:
        assert device_online(device, now=NOW) is None


def _extra_target() -> Any:
    return TailnetDeviceCleanup(
        resource_name="node-a",
        hostname="app",
        tags=("tag:k8s",),
        client_id_ref="tailscale.oauth_client_id",
        client_secret_ref="tailscale.oauth_client_secret",
        skip_online=True,
    )


def _device(device_id: str, host: str, tag: str, **extra: Any) -> dict[str, Any]:
    return {"id": device_id, "hostname": host, "tags": [tag], **extra}


class TestRemoveSkipOnline:
    def test_offline_device_deleted(self) -> None:
        session = _session([_device("1", "app", "tag:k8s", connectedToControl=False)])
        report = remove_tailnet_devices([_extra_target()], SECRETS, session=session, now=NOW)
        session.delete.assert_called_once()
        assert len(report.removed) == 1

    def test_online_device_skipped_and_reported(self) -> None:
        session = _session([_device("1", "app", "tag:k8s", connectedToControl=True)])
        report = remove_tailnet_devices([_extra_target()], SECRETS, session=session, now=NOW)
        session.delete.assert_not_called()
        assert "online" in report.skipped[0]

    def test_unknown_state_skipped(self) -> None:
        session = _session([_device("1", "app", "tag:k8s")])
        report = remove_tailnet_devices([_extra_target()], SECRETS, session=session, now=NOW)
        session.delete.assert_not_called()
        assert "unknown" in report.skipped[0]

    def test_instance_own_device_deleted_even_when_online(self) -> None:
        session = _session([_device("1", "node-a", "tag:example", connectedToControl=True)])
        report = remove_tailnet_devices([_target()], SECRETS, session=session, now=NOW)
        session.delete.assert_called_once()
        assert len(report.removed) == 1

    def test_other_hostname_untouched(self) -> None:
        session = _session([_device("1", "other", "tag:k8s", connectedToControl=False)])
        remove_tailnet_devices([_extra_target()], SECRETS, session=session, now=NOW)
        session.delete.assert_not_called()


class TestDescribeDestroyCleanup:
    def test_lists_instance_and_extra_devices_without_http(self, monkeypatch: Any) -> None:
        def _boom(*args: Any, **kwargs: Any) -> None:
            raise AssertionError("HTTP call")

        monkeypatch.setattr(requests.Session, "request", _boom)
        lines = describe_destroy_cleanup([_resource_with_cleanup([EXTRA])])
        assert len(lines) == 2
        assert "'node-a'" in lines[0]
        assert "'app'" in lines[1]
        assert "only if offline" in lines[1]

    def test_no_tailscale_block_gives_nothing(self) -> None:
        plain = ResourceConfig(name="x", type="instance", provider="oci", config={})
        assert describe_destroy_cleanup([plain]) == []
