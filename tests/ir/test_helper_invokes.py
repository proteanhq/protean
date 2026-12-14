"""``invokes`` edges that a handler method reaches through its helpers.

The fixtures are in ``tests/ir/support/helper_invokes_domain.py`` and
``tests/ir/support/helper_invokes_star.py``.
"""

import ctypes
import threading
from collections.abc import Callable

import pytest

from protean import Domain
from protean.ir import load_schema
from protean.ir.builder import IRBuilder, _ReachedTargets
from protean.utils import fqn
from tests.ir.support import helper_invokes_domain as h
from tests.ir.support import helper_invokes_star as star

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
        h.RebindHelpers,
        h.LocalShadow,
        star.StarProbe,
    ):
        domain.register(command, part_of=h.Shipment)
    for handler in (
        h.ShipmentCommandHandler,
        h.ShadowingCommandHandler,
        h.RebindingCommandHandler,
        h.LocalCommandHandler,
        star.StarCommandHandler,
    ):
        domain.register(handler, part_of=h.Shipment)
    domain.register(h.ShipmentEventHandler, part_of=h.Shipment)
    domain.register(h.Dispatcher)
    domain.register(h.ShipmentView)
    domain.register(
        h.ShipmentViewProjector, projector_for=h.ShipmentView, aggregates=[h.Shipment]
    )
    domain.init(traverse=False)
    return domain


def _build_ir() -> dict:
    domain = _build_domain()
    try:
        return IRBuilder(domain).build()
    finally:
        # A class belongs to one live domain, and some tests build a second one.
        domain.close()


# Seconds a build or walk may take before its test fails. A build here takes
# well under one second.
_DEADLINE = 30


class _Overran(BaseException):
    # A ``BaseException``, so an ``except Exception`` in the builder cannot
    # catch it and keep the thread running.
    pass


def _within[T](seconds: float, work: Callable[[], T]) -> T:
    """Return ``work()``, and fail when it has not ended after ``seconds``.

    The repo runs no pytest timeout, so a walk that never ends would stall the
    run in place of failing it. An exception ``work()`` raises is raised again.
    """
    results: list[T] = []
    errors: list[BaseException] = []

    def run() -> None:
        try:
            results.append(work())
        except BaseException as error:
            errors.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        # Stop the thread, so a walk that never ends does not keep growing
        # its stack for the rest of the run.
        stopped = ctypes.pythonapi.PyThreadState_SetAsyncExc(
            ctypes.c_ulong(thread.ident or 0), ctypes.py_object(_Overran)
        )
        thread.join(seconds)
        pytest.fail(
            f"the work did not end within {seconds} seconds"
            f" (threads stopped: {stopped}, still running: {thread.is_alive()})"
        )
    if errors:
        raise errors[0]
    return results[0]


@pytest.fixture(scope="module")
def ir() -> dict:
    return _within(_DEADLINE, _build_ir)


def _handler_edges(ir: dict, handler: type = h.ShipmentCommandHandler) -> dict:
    cluster = ir["clusters"][SHIPMENT]
    return cluster["command_handlers"][fqn(handler)].get("method_edges", {})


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
        return _handler_edges(ir, h.ShadowingCommandHandler)

    # Each method also calls ``Shipment.track`` directly, so a method left out
    # of the analysis fails its test.

    def test_a_parameter_named_like_a_helper_is_not_followed(self, edges):
        assert _invoked(edges, "handle_parameter") == {"track"}

    def test_a_local_assignment_named_like_a_helper_is_not_followed(self, edges):
        assert _invoked(edges, "handle_assignment") == {"track"}

    def test_a_nested_def_named_like_a_helper_is_not_followed(self, edges):
        assert _invoked(edges, "handle_nested_def") == {"track"}

    def test_a_helper_parameter_named_like_another_helper_is_not_followed(self, edges):
        assert _invoked(edges, "handle_in_helper") == {"track"}

    def test_a_helper_name_the_method_assigns_under_global_is_not_followed(self, edges):
        assert _invoked(edges, "handle_global") == {"track"}

    def test_a_bare_annotation_of_a_helper_name_is_not_followed(self, edges):
        assert _invoked(edges, "handle_annotation") == {"track"}


class TestRebindings:
    """Each method calls ``Shipment.track`` and a helper Python may not reach.

    A followed helper would add ``refund``.
    """

    @pytest.fixture
    def edges(self, ir) -> dict:
        return _handler_edges(ir, h.RebindingCommandHandler)

    @pytest.mark.parametrize(
        "method",
        [
            "handle_deleted",
            "call_looped",
            "call_walrused",
            "call_conditional",
            "call_assigned_later",
            "call_imported_later",
            "call_defaulted",
            "call_rebound_through_global",
        ],
    )
    def test_a_helper_name_another_top_level_statement_binds_is_not_followed(
        self, edges, method
    ):
        assert _invoked(edges, method) == {"track"}

    def test_a_module_with_a_star_import_follows_no_helper(self, ir):
        edges = _handler_edges(ir, star.StarCommandHandler)

        assert _invoked(edges, "handle_star") == {"track"}

    def test_the_last_top_level_definition_is_followed(self, edges):
        assert _invoked(edges, "call_duplicate") == {"audit"}

    def test_a_private_method_defined_twice_is_not_followed(self, edges):
        # The method's own key reports its first definition.
        assert _invoked(edges, "call_private_duplicate") == {"track"}
        assert _invoked(edges, "_cancel_then_audit") == {"cancel"}

    def test_a_global_declaration_alone_still_follows_the_helper(self, edges):
        assert _invoked(edges, "call_declared_global") == {"audit"}

    def test_a_top_level_comprehension_target_does_not_rebind_a_helper(self, edges):
        assert _invoked(edges, "call_comprehended") == {"audit"}

    def test_a_private_method_the_class_body_reassigns_is_not_followed(self, edges):
        assert _invoked(edges, "call_reassigned_private") == {"track"}

    def test_a_dunder_method_on_the_instance_is_not_followed(self, edges):
        assert _invoked(edges, "call_dunder") == {"track"}

    def test_a_module_helper_does_not_follow_a_private_method(self, edges):
        assert _invoked(edges, "call_module_helper_on_self") == {"track"}


class TestReceivers:
    @pytest.fixture
    def edges(self, ir) -> dict:
        return _handler_edges(ir, h.RebindingCommandHandler)

    def test_a_reassigned_receiver_is_not_followed(self, edges):
        assert _invoked(edges, "call_after_rebinding_self") == {"track"}

    def test_a_receiver_a_comprehension_rebinds_is_not_followed(self, edges):
        assert _invoked(edges, "call_in_comprehension") == {"track"}

    def test_a_first_parameter_with_another_name_is_followed(self, edges):
        assert _invoked(edges, "call_through_this") == {"refund"}

    def test_a_static_method_follows_no_private_method(self, edges):
        assert _invoked(edges, "_static_caller") == {"track"}

    def test_a_dotted_static_method_follows_no_private_method(self, edges):
        assert _invoked(edges, "_static_dotted") == {"track"}

    def test_a_class_method_follows_a_private_method_on_its_class(self, edges):
        assert _invoked(edges, "_class_caller") == {"track", "refund"}

    def test_a_method_with_no_positional_parameter_follows_none(self, edges):
        assert _invoked(edges, "_no_instance") == {"track"}


class TestHandlerDefinedInAFunction:
    def test_only_the_private_method_is_followed(self, ir):
        # The function around the class defines its own ``cancel_shipment``.
        edges = _handler_edges(ir, h.LocalCommandHandler)

        assert _invoked(edges, "handle_local") == {"track", "refund"}


class TestOtherHandlerKinds:
    def test_an_event_handler_follows_a_private_method_into_a_helper(self, ir):
        cluster = ir["clusters"][SHIPMENT]
        handler = cluster["event_handlers"][fqn(h.ShipmentEventHandler)]

        assert _invoked(handler["method_edges"], "on_created") == {"cancel"}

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
        again = _within(_DEADLINE, _build_ir)

        assert _handler_edges(again) == _handler_edges(ir)


class TestSchema:
    def test_the_method_edges_description_states_the_follow_rules(self):
        description = load_schema()["$defs"]["method_edges"]["description"]

        assert "own module" in description
        assert "private method" in description
        assert "imported from another module" in description


class TestReachedTargets:
    """``a`` calls ``b``, and ``c`` calls ``d``.

    ``b`` calls ``c``, ``c`` calls ``e`` and ``e`` calls ``b``.
    """

    FOLLOWS = {"a": ["b"], "b": ["c"], "c": ["e", "d"], "d": [], "e": ["b"]}
    EXPECTED = {
        "a": {"a", "b", "c", "d", "e"},
        "b": {"b", "c", "d", "e"},
        "c": {"b", "c", "d", "e"},
        "d": {"d"},
        "e": {"b", "c", "d", "e"},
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
        "order",
        [
            ["a", "b", "c", "d", "e"],
            ["d", "e", "c", "b", "a"],
            ["c", "a", "d", "e", "b"],
        ],
    )
    def test_every_root_gets_its_targets_in_any_order(self, graph, order):
        nodes, reach, _ = graph

        reached = _within(
            _DEADLINE,
            lambda: {
                name: {method for _, method in reach.targets((nodes[name], True))}
                for name in order
            },
        )

        assert reached == self.EXPECTED

    def test_each_function_is_read_once_across_roots(self, graph):
        nodes, reach, reads = graph

        for name in ["a", "b", "c", "d", "e", "a"]:
            _within(_DEADLINE, lambda name=name: reach.targets((nodes[name], True)))

        assert sorted(reads) == ["a", "b", "c", "d", "e"]
