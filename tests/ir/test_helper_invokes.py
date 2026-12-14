"""``invokes`` edges that a handler method reaches through its helpers.

The fixtures are in ``tests/ir/support/helper_invokes_domain.py``.
"""

import pytest

from protean import Domain
from protean.ir import load_schema
from protean.ir.builder import IRBuilder, _ReachedTargets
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
        h.ShadowByParameter,
        h.ShadowByAssignment,
        h.ShadowByNestedDef,
        h.ShadowInHelper,
        h.ShadowByGlobal,
    ):
        domain.register(command, part_of=h.Shipment)
    domain.register(h.ShipmentCommandHandler, part_of=h.Shipment)
    domain.register(h.ShadowingCommandHandler, part_of=h.Shipment)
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

    def test_each_private_method_in_a_cycle_records_the_whole_cycle(self, ir):
        edges = _handler_edges(ir)

        assert _invoked(edges, "_loop_back") == {"release"}
        assert _invoked(edges, "_loop_again") == {"release"}


class TestCallsNotFollowed:
    def test_only_the_async_helper_is_followed_from_the_probe(self, ir):
        # A public method on ``self``, a private method on another receiver, a
        # class of the module, two rebound helper names and a nested function
        # are all left unfollowed.
        assert _invoked(_handler_edges(ir), "handle_probe") == {"audit"}

    def test_the_unfollowed_methods_keep_their_own_edges(self, ir):
        edges = _handler_edges(ir)

        assert _invoked(edges, "archive_publicly") == {"archive"}
        assert _invoked(edges, "_refund_privately") == {"refund"}


class TestShadowedHelperNames:
    # ``handle_cancel`` calls ``cancel_shipment`` and ``reserve_outer`` with no
    # shadowing name and records their edges.

    @pytest.fixture
    def edges(self, ir) -> dict:
        cluster = ir["clusters"][SHIPMENT]
        handler = cluster["command_handlers"][fqn(h.ShadowingCommandHandler)]
        return handler.get("method_edges", {})

    def test_a_parameter_named_like_a_helper_is_not_followed(self, edges):
        assert "handle_parameter" not in edges

    def test_a_local_assignment_named_like_a_helper_is_not_followed(self, edges):
        assert "handle_assignment" not in edges

    def test_a_nested_def_named_like_a_helper_is_not_followed(self, edges):
        assert "handle_nested_def" not in edges

    def test_a_helper_parameter_named_like_another_helper_is_not_followed(self, edges):
        assert "handle_in_helper" not in edges

    def test_a_global_declaration_of_a_helper_name_is_not_followed(self, edges):
        assert "handle_global" not in edges

    def test_an_unshadowed_handler_still_follows_two_of_the_helpers(self, ir):
        assert _invoked(_handler_edges(ir), "handle_cancel") == {"cancel", "reserve"}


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


class TestReachedTargets:
    """``a`` calls ``b``. ``b`` and ``c`` call each other, and ``c`` calls ``d``."""

    FOLLOWS = {"a": ["b"], "b": ["c"], "c": ["b", "d"], "d": []}
    EXPECTED = {
        "a": {"a", "b", "c", "d"},
        "b": {"b", "c", "d"},
        "c": {"b", "c", "d"},
        "d": {"d"},
    }

    @pytest.fixture
    def graph(self):
        nodes = {name: type(name, (), {})() for name in self.FOLLOWS}
        names = {id(node): name for name, node in nodes.items()}
        reads: list[str] = []

        def direct(function):
            name = names[id(function[0])]
            reads.append(name)
            own = {("Shipment", name)}
            return own, [(nodes[n], False) for n in self.FOLLOWS[name]]

        return nodes, _ReachedTargets(direct), reads

    @pytest.mark.parametrize(
        "order", [["a", "b", "c", "d"], ["d", "c", "b", "a"], ["c", "a", "d", "b"]]
    )
    def test_every_root_gets_its_targets_in_any_order(self, graph, order):
        nodes, reach, _ = graph

        reached = {
            name: {method for _, method in reach.targets((nodes[name], True))}
            for name in order
        }

        assert reached == self.EXPECTED

    def test_each_function_is_read_once_across_roots(self, graph):
        nodes, reach, reads = graph

        for name in ["a", "b", "c", "d", "a"]:
            reach.targets((nodes[name], True))

        assert sorted(reads) == ["a", "b", "c", "d"]
