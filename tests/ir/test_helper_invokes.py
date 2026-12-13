"""``invokes`` edges that a handler method reaches through its helpers.

The fixtures are in ``tests/ir/support/helper_invokes_domain.py``.
"""

import pytest

from protean import Domain
from protean.ir import load_schema
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from tests.ir.support import helper_invokes_domain as h

pytestmark = pytest.mark.no_test_domain

SHIPMENT = fqn(h.Shipment)


def _build_domain() -> Domain:
    domain = Domain(name="HelperInvokes", root_path=".")
    domain.register(h.Shipment)
    domain.register(h.Parcel, part_of=h.Shipment)
    domain.register(h.ShipmentCreated, part_of=h.Shipment)
    for command in (
        h.CancelShipment,
        h.ReserveShipment,
        h.HoldShipment,
        h.InspectShipment,
        h.ReleaseShipment,
        h.DispatchShipment,
        h.ProbeShipment,
    ):
        domain.register(command, part_of=h.Shipment)
    domain.register(h.ShipmentCommandHandler, part_of=h.Shipment)
    domain.register(h.Dispatcher)
    domain.register(h.ShipmentView)
    domain.register(
        h.ShipmentViewProjector, projector_for=h.ShipmentView, aggregates=[h.Shipment]
    )
    domain.init(traverse=False)
    return domain


@pytest.fixture(scope="module")
def ir() -> dict:
    return IRBuilder(_build_domain()).build()


def _handler_edges(ir: dict) -> dict:
    cluster = ir["clusters"][SHIPMENT]
    return cluster["command_handlers"][fqn(h.ShipmentCommandHandler)]["method_edges"]


def _invoked(edges: dict, method: str) -> set[str]:
    entry = edges.get(method)
    if entry is None:
        return set()
    assert all(edge["element"] == SHIPMENT for edge in entry["invokes"])
    return {edge["method"] for edge in entry["invokes"]}


class TestModuleHelpers:
    def test_a_same_module_helper_at_any_depth_records_the_edge(self, ir):
        assert _invoked(_handler_edges(ir), "handle_cancel") == {"cancel", "reserve"}

    def test_recursive_helpers_end_and_record_each_edge_once(self, ir):
        invokes = _handler_edges(ir)["handle_hold"]["invokes"]

        assert invokes == [
            {"element": SHIPMENT, "method": "hold"},
            {"element": SHIPMENT, "method": "release"},
            {"element": SHIPMENT, "method": "track"},
        ]

    def test_an_ambiguous_name_reached_through_a_helper_records_no_edge(self, ir):
        assert "handle_inspect" not in _handler_edges(ir)

    def test_an_imported_helper_is_not_followed(self, ir):
        assert "handle_dispatch" not in _handler_edges(ir)


class TestPrivateMethods:
    def test_a_private_method_on_self_records_the_edge_under_both_keys(self, ir):
        edges = _handler_edges(ir)

        assert _invoked(edges, "handle_release") == {"release"}
        assert _invoked(edges, "_release") == {"release"}


class TestCallsNotFollowed:
    def test_only_the_async_helper_is_followed_from_the_probe(self, ir):
        # A public method on ``self``, a private method on another receiver, a
        # class of the module and a nested function are all left unfollowed.
        assert _invoked(_handler_edges(ir), "handle_probe") == {"audit"}

    def test_the_unfollowed_methods_keep_their_own_edges(self, ir):
        edges = _handler_edges(ir)

        assert _invoked(edges, "archive_publicly") == {"archive"}
        assert _invoked(edges, "_refund_privately") == {"refund"}


class TestOtherHandlerKinds:
    def test_a_process_manager_follows_a_module_helper(self, ir):
        pm = ir["flows"]["process_managers"][fqn(h.Dispatcher)]

        assert _invoked(pm["method_edges"], "on_created") == {"cancel"}

    def test_a_projector_follows_a_private_method_into_a_helper(self, ir):
        projector_fqn = fqn(h.ShipmentViewProjector)
        projector = next(
            group["projectors"][projector_fqn]
            for group in ir["projections"].values()
            if projector_fqn in group["projectors"]
        )

        assert _invoked(projector["method_edges"], "project_created") == {"reserve"}


class TestStability:
    def test_two_builds_record_the_same_edges(self, ir):
        again = IRBuilder(_build_domain()).build()

        assert _handler_edges(again) == _handler_edges(ir)


class TestSchema:
    def test_the_method_edges_description_states_the_follow_rules(self):
        description = load_schema()["$defs"]["method_edges"]["description"]

        assert "same module" in description
        assert "private method" in description
        assert "imported from another module" in description
