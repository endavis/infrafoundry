"""Pure diff of management LIFs, with the lock-out and cutover rules."""

from __future__ import annotations

from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.ontap.components.management import (
    ManagementDiff,
    compute_management_diff,
)
from infrafoundry.providers.ontap.management_schema import desired_from_resources

from .conftest import mgmt_lif, mgmt_record, record

pytestmark = pytest.mark.unit

OLD = "192.0.2.1"
NEW = "192.0.2.50"


def _diff(
    resources: list[ResourceConfig],
    rows: list[dict[str, Any]],
    *,
    conn: str | None = OLD,
    target: str | None = OLD,
) -> ManagementDiff:
    return compute_management_diff(
        desired_from_resources(resources),
        rows,
        connection_ip=conn,
        target_ip=target,
        host="cluster1.example.com",
    )


NODE_ROW = mgmt_record("cluster1-01_mgmt1", address="192.0.2.11")


def test_a_converged_cluster_has_no_changes() -> None:
    diff = _diff([mgmt_lif()], [mgmt_record()])
    assert diff.is_empty and not diff.refusals and diff.cutover is None


def test_a_node_address_change_is_an_update() -> None:
    diff = _diff(
        [mgmt_lif(), mgmt_lif("n1", role="node", name="cluster1-01_mgmt1", address="192.0.2.12")],
        [mgmt_record(), NODE_ROW],
    )
    [change] = diff.changes
    assert (change.label, change.changed) == ("node/cluster1-01_mgmt1", ("address",))
    assert not diff.refusals


def test_a_netmask_change_is_an_update() -> None:
    diff = _diff(
        [mgmt_lif("n1", role="node", name="cluster1-01_mgmt1", address="192.0.2.11", netmask=25)],
        [NODE_ROW],
    )
    assert diff.changes[0].changed == ("netmask",)


def test_a_missing_lif_is_refused() -> None:
    diff = _diff([mgmt_lif()], [])
    assert any("never creates them" in r for r in diff.refusals)


def test_undeclared_cluster_rows_and_data_rows_are_ignored() -> None:
    diff = _diff([mgmt_lif()], [mgmt_record(), NODE_ROW, record()])
    assert diff.is_empty and not diff.refusals


def test_without_the_override_the_connection_lif_is_refused_with_the_hint() -> None:
    diff = _diff([mgmt_lif(address=NEW)], [mgmt_record()], target=OLD)
    [refusal] = diff.refusals
    assert "--connect-address ontap=192.0.2.1" in refusal and "renumbering" in refusal


def test_with_the_override_the_cluster_lif_moves_to_the_configured_host() -> None:
    diff = _diff([mgmt_lif(address=NEW)], [mgmt_record()], target=NEW)
    assert not diff.refusals
    assert diff.cutover is not None and diff.cutover.name == "cluster_mgmt"


def test_with_the_override_a_node_lif_carrying_the_connection_is_refused() -> None:
    diff = _diff(
        [mgmt_lif("n1", role="node", name="cluster1-01_mgmt1", address=NEW)],
        [mgmt_record("cluster1-01_mgmt1", address=OLD)],
        target=NEW,
    )
    assert any("only for moving the cluster management LIF" in r for r in diff.refusals)


def test_with_the_override_the_cluster_lif_must_move_to_the_configured_host() -> None:
    diff = _diff([mgmt_lif(address="192.0.2.99")], [mgmt_record()], target=NEW)
    assert any("configured host" in r for r in diff.refusals)


def test_with_the_override_nothing_moving_is_refused() -> None:
    diff = _diff([mgmt_lif(address=OLD)], [mgmt_record()], target=NEW)
    assert any("no declared cluster management LIF moves" in r for r in diff.refusals)


@pytest.mark.parametrize(("conn", "target"), [(None, OLD), (OLD, None)])
def test_an_unresolvable_host_is_refused(conn: str | None, target: str | None) -> None:
    diff = _diff([mgmt_lif(address=NEW)], [mgmt_record()], conn=conn, target=target)
    assert any("cannot resolve the management host" in r for r in diff.refusals)


def test_a_move_out_of_the_subnet_warns_about_routes() -> None:
    diff = _diff([mgmt_lif(address="198.51.100.5")], [mgmt_record()], conn=NEW, target=NEW)
    assert any("outside its current subnet" in w for w in diff.warnings)
    inside = _diff([mgmt_lif(address=NEW)], [mgmt_record()], target=NEW)
    assert not inside.warnings


@pytest.mark.parametrize(("gateway", "warns"), [("198.51.100.1", False), ("203.0.113.1", True)])
def test_a_declared_route_gateway_in_the_new_subnet_silences_the_warning(
    gateway: str, warns: bool
) -> None:
    diff = compute_management_diff(
        desired_from_resources([mgmt_lif(address="198.51.100.5")]),
        [mgmt_record()],
        connection_ip=NEW,
        target_ip=NEW,
        host="cluster1.example.com",
        route_gateways=[gateway],
    )
    assert bool(diff.warnings) is warns
    if warns:
        assert "outside its current subnet" in diff.warnings[0]
        assert "198.51.100.0/24" in diff.warnings[0]
