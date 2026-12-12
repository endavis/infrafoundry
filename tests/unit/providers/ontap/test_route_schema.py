"""Route schema: findings, identity, API kwargs and the live view (#1923)."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.ontap import route_schema

from .conftest import route, route_record

pytestmark = pytest.mark.unit


def _messages(*resources: ResourceConfig) -> list[str]:
    return [f.message for f in route_schema.check_resources(list(resources))]


def test_valid_routes_have_no_findings_and_their_keys() -> None:
    cluster = route("a")
    svm = route("b", svm="svm1", gateway="198.51.100.1")
    assert _messages(cluster, svm) == []
    keys = [d.key for d in route_schema.desired_from_resources([cluster, svm])]
    assert keys == [("", "0.0.0.0/0", "192.0.2.254"), ("svm1", "0.0.0.0/0", "198.51.100.1")]


@pytest.mark.parametrize(
    "config",
    [
        {"destination": "192.0.2.5/24"},
        {"destination": "192.0.2.0"},
        {"destination": "not-a-network"},
        {"gateway": "not-an-ip"},
        {"gateway": "2001:db8::1"},
        {"svm": 5},
        {"vlan": 3},
        {"destination": None},
        {"gateway": None},
    ],
)
def test_bad_routes_are_findings(config: dict[str, Any]) -> None:
    assert len(_messages(route("r", **config))) == 1


def test_a_duplicate_key_is_a_finding() -> None:
    [message] = _messages(route("a"), route("b"))
    assert "duplicate route" in message


def test_the_name_the_loader_copies_into_config_is_accepted() -> None:
    # The resource loader puts the resource name into ``config``; it is not a route field.
    resource = route("a", name="a")
    assert _messages(resource) == []
    assert route_schema.desired_from_resources([resource])[0].key == (
        "",
        "0.0.0.0/0",
        "192.0.2.254",
    )


def test_an_absent_route_needs_its_identity_and_allows_nothing_else() -> None:
    assert _messages(route("a", absent=True)) == []
    assert len(_messages(route("a", absent=True, gateway=None))) == 1
    assert len(_messages(route("a", absent=True, metric=20))) == 1


def test_to_api_kwargs_omits_svm_for_cluster_scope() -> None:
    [cluster, svm] = route_schema.desired_from_resources(
        [route("a"), route("b", svm="svm1", destination="198.51.100.0/24")]
    )
    assert route_schema.to_api_kwargs(cluster) == {
        "destination.address": "0.0.0.0",
        "destination.netmask": "0",
        "gateway": "192.0.2.254",
    }
    assert route_schema.to_api_kwargs(svm) == {
        "destination.address": "198.51.100.0",
        "destination.netmask": "24",
        "gateway": "192.0.2.254",
        "svm.name": "svm1",
    }


def test_live_view_normalizes_the_destination_and_scope() -> None:
    dotted = route_record("198.51.100.0/24", svm="svm1")
    dotted["destination"]["netmask"] = "255.255.255.0"
    view = route_schema.live_view(dotted)
    assert (view["svm"], view["destination"]) == ("svm1", "198.51.100.0/24")
    cluster = route_schema.live_view(route_record())
    assert (cluster["svm"], cluster["destination"], cluster["gateway"]) == (
        "",
        "0.0.0.0/0",
        "192.0.2.254",
    )


def test_route_label() -> None:
    assert route_schema.route_label(("", "0.0.0.0/0", "192.0.2.254")) == (
        "cluster:0.0.0.0/0 via 192.0.2.254"
    )
    assert route_schema.route_label(("svm1", "0.0.0.0/0", "192.0.2.254")).startswith("svm1:")
