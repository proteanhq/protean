"""The behavioral view parses method source, so the fixtures are in ``tests/ir/support/method_edges_domain.py``.

``raises`` lists the events an aggregate or entity method raises. ``invokes``
lists the element methods a handler method calls.
"""

import copy

import jsonschema
import pytest

from protean import Aggregate, Domain, Event, Projection, Projector, handle
from protean.fields import auto, field
from protean.ir import load_schema
from protean.ir.analysis import BehavioralView
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from tests.ir.support import journal_events as j
from tests.ir.support import method_edges_domain as m
from tests.ir.support import unraised_event_domain as journal
from tests.ir.support.type_namespace import field_namespace

pytestmark = pytest.mark.no_test_domain


def _build_domain() -> Domain:
    domain = Domain(name="MethodEdges", root_path=".")
    domain.register(m.Order)
    domain.register(m.OrderLine)
    domain.register(m.OrderTag)
    for event in (
        m.OrderPlaced,
        m.OrderCancelled,
        m.OrderShipped,
        m.OrderDelivered,
        m.OrderRegistered,
        m.LineAdjusted,
    ):
        domain.register(event)
    domain.register(m.PlaceOrder)
    domain.register(m.TouchOrder)
    domain.register(m.OrderCommandHandler)
    domain.register(m.OrderNotifier)
    domain.register(m.OrderProcess)
    domain.register(m.OrderView)
    domain.register(m.OrderViewProjector)
    domain.register(m.Catalog)
    domain.init(traverse=False)
    return domain


@pytest.fixture
def ir() -> dict:
    domain = _build_domain()
    built = IRBuilder(domain).build()
    domain.close()  # some tests build a second domain of the same classes
    return built


@pytest.fixture(autouse=True)
def _close_domains_built_in_this_module():
    """Close every ``Domain`` this module's tests build, so later tests can reuse the shared classes."""
    created = []
    original_init = Domain.__init__

    def tracking_init(self, *args, **kwargs):
        created.append(self)
        original_init(self, *args, **kwargs)

    Domain.__init__ = tracking_init
    try:
        yield
    finally:
        Domain.__init__ = original_init
        for domain in created:
            domain.close()


def _fq(name: str) -> str:
    return f"tests.ir.support.method_edges_domain.{name}"


class TestRaises:
    """The builder adds a registered event to ``raises`` when a method builds and raises it in one body."""

    def test_self_rooted_raise_records_the_event(self, ir):
        agg = ir["clusters"][_fq("Order")]["aggregate"]
        assert agg["method_edges"]["place"] == {"raises": [_fq("OrderPlaced")]}

    def test_factory_idiom_raise_records_the_event(self, ir):
        # In a classmethod, the view cannot classify the receiver of
        # ``order.raise_(...)``. The builder matches on the called method name,
        # so the raise still counts.
        agg = ir["clusters"][_fq("Order")]["aggregate"]
        assert agg["method_edges"]["register_new"] == {
            "raises": [_fq("OrderRegistered")]
        }

    def test_two_events_built_one_raised_records_both(self, ir):
        # The method builds OrderShipped and OrderDelivered and raises one of
        # them. The IR records both, an over-report the docs describe.
        agg = ir["clusters"][_fq("Order")]["aggregate"]
        assert agg["method_edges"]["split"] == {
            "raises": [_fq("OrderDelivered"), _fq("OrderShipped")]
        }

    def test_value_object_beside_a_raise_is_not_recorded(self, ir):
        # ``annotate`` builds an OrderTag value object next to the raise. Only the
        # registered event goes into ``raises``.
        agg = ir["clusters"][_fq("Order")]["aggregate"]
        assert agg["method_edges"]["annotate"] == {"raises": [_fq("OrderCancelled")]}
        assert _fq("OrderTag") not in agg["method_edges"]["annotate"]["raises"]

    def test_construction_without_raise_records_no_edge(self, ir):
        # ``preview`` constructs an event but never calls ``raise_``.
        agg = ir["clusters"][_fq("Order")]["aggregate"]
        assert "preview" not in agg["method_edges"]

    def test_raise_without_construction_records_no_edge(self, ir):
        # ``escalate`` calls ``raise_`` but builds no event, so co-location
        # finds nothing to record.
        agg = ir["clusters"][_fq("Order")]["aggregate"]
        assert "escalate" not in agg["method_edges"]

    def test_entity_raises_are_recorded(self, ir):
        entity = ir["clusters"][_fq("Order")]["entities"][_fq("OrderLine")]
        assert entity["method_edges"] == {"adjust": {"raises": [_fq("LineAdjusted")]}}

    def test_an_event_imported_inside_the_method_is_recorded(self):
        # Each Journal method imports its event inside its body, with an
        # absolute, a relative or an aliased import. ``flag`` builds its event and
        # never raises it, so it has no edge.
        domain = Domain(name="MethodEdgesLocalImport", root_path=".")
        domain.register(journal.Journal)
        for event in (j.Voided, j.Reversed, j.Archived, j.Flagged):
            domain.register(event)
        domain.init(traverse=False)

        ir = IRBuilder(domain).build()
        edges = ir["clusters"][fqn(journal.Journal)]["aggregate"]["method_edges"]

        assert edges == {
            "void": {"raises": [fqn(j.Voided)]},
            "reverse": {"raises": [fqn(j.Reversed)]},
            "archive": {"raises": [fqn(j.Archived)]},
        }

    def test_a_comprehension_reusing_the_imported_name_keeps_the_edge(self):
        """``tally`` uses ``Tallied`` as a comprehension loop variable before it raises the event."""
        domain = Domain(name="MethodEdgesComprehension", root_path=".")
        domain.register(journal.Journal)
        domain.register(j.Tallied)
        domain.init(traverse=False)

        ir = IRBuilder(domain).build()
        edges = ir["clusters"][fqn(journal.Journal)]["aggregate"]["method_edges"]

        assert edges["tally"] == {"raises": [fqn(j.Tallied)]}


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)

    def place(self):
        self.raise_(OrderPlaced(order_id=self.id))


class OrderPlaced(Event, part_of=Order):
    order_id: str | None = None


class OrderView(Projection):
    order_id: str = auto(identifier=True)


class GhostProjector(Projector, projector_for=OrderView, aggregates=[Order]):
    @handle(OrderPlaced)
    def project(self, event):
        order = Order(name="x")
        order.place()


class TestInvokes:
    def test_command_handler_invokes_unambiguous_method(self, ir):
        handler = ir["clusters"][_fq("Order")]["command_handlers"][
            _fq("OrderCommandHandler")
        ]
        assert handler["method_edges"]["handle_place"] == {
            "invokes": [{"element": _fq("Order"), "method": "place"}]
        }

    def test_invoke_edge_targets_an_entity_method(self, ir):
        # Only the OrderLine entity defines ``adjust``, so the edge names an entity
        # method. Every other positive invoke test resolves to ``Order.place`` on
        # the aggregate.
        handler = ir["clusters"][_fq("Order")]["event_handlers"][_fq("OrderNotifier")]
        assert handler["method_edges"]["on_cancelled"] == {
            "invokes": [{"element": _fq("OrderLine"), "method": "adjust"}]
        }

    def test_ambiguous_name_records_no_invoke(self, ir):
        # ``handle_touch`` calls ``touch``. Order and OrderLine both define
        # ``touch``, so the IR records no edge and leaves the method out.
        #
        # The two asserts below keep this an ambiguity test: ``touch`` resolves
        # to two cluster elements. With either ``touch`` dropped, the call would
        # match one element and record an edge.
        assert "touch" in m.Order.__dict__
        assert "touch" in m.OrderLine.__dict__
        handler = ir["clusters"][_fq("Order")]["command_handlers"][
            _fq("OrderCommandHandler")
        ]
        assert "handle_touch" not in handler["method_edges"]

    def test_computed_callee_records_no_invoke(self, ir):
        # ``handle_touch`` also calls through a subscript. A subscript call has no
        # trailing name to look up. The view check below confirms that one call
        # carries ``method is None``. Without that check, the test could pass
        # because ``touch`` is ambiguous.
        view = BehavioralView(_build_domain())
        facts = view.element_facts(m.OrderCommandHandler)["handle_touch"]
        assert any(call.method is None for call in facts.calls)
        handler = ir["clusters"][_fq("Order")]["command_handlers"][
            _fq("OrderCommandHandler")
        ]
        assert "handle_touch" not in handler["method_edges"]

    def test_event_handler_invokes_through_its_cluster(self, ir):
        handler = ir["clusters"][_fq("Order")]["event_handlers"][_fq("OrderNotifier")]
        assert handler["method_edges"]["on_placed"] == {
            "invokes": [{"element": _fq("Order"), "method": "place"}]
        }

    def test_process_manager_invokes_through_handled_message_clusters(self, ir):
        pm = ir["flows"]["process_managers"][_fq("OrderProcess")]
        assert pm["method_edges"]["on_placed"] == {
            "invokes": [{"element": _fq("Order"), "method": "place"}]
        }

    def test_projector_invokes_through_handled_event_clusters(self, ir):
        projector = ir["projections"][_fq("OrderView")]["projectors"][
            _fq("OrderViewProjector")
        ]
        assert projector["method_edges"]["project_placed"] == {
            "invokes": [{"element": _fq("Order"), "method": "place"}]
        }

    def test_handler_whose_events_are_all_unowned_gets_no_edges(self, monkeypatch):
        # A projector wired only to a stale event type has an empty scope, because
        # no cluster owns that type. Even a call that would otherwise match
        # records nothing.
        domain = Domain(name="OrphanScope", root_path=".")
        try:
            domain.register(Order)

            domain.register(OrderPlaced)

            domain.register(OrderView)

            domain.register(GhostProjector)

            domain.init(traverse=False)

            # Wired to OrderPlaced, whose cluster owns Order, ``project`` resolves the
            # ``place`` call and records the edge. Without this baseline, a projector
            # that never records edges would also pass the check below.
            ir = IRBuilder(domain).build()
            projector = ir["projections"][fqn(OrderView)]["projectors"][
                fqn(GhostProjector)
            ]
            assert projector["method_edges"]["project"] == {
                "invokes": [{"element": fqn(Order), "method": "place"}]
            }

            # Rewire the projector to handle only the stale type of a renamed or
            # removed event. Only this setup gives an empty invoke scope.
            method = next(iter(GhostProjector._handlers[OrderPlaced.__type__]))
            stale = copy.copy(GhostProjector._handlers)
            stale.clear()
            stale["OrphanScope.RemovedEvent.v1"] = {method}
            monkeypatch.setattr(GhostProjector, "_handlers", stale)

            ir = IRBuilder(domain).build()

            projector = ir["projections"][fqn(OrderView)]["projectors"][
                fqn(GhostProjector)
            ]
            assert "method_edges" not in projector
        finally:
            domain.close()


class TestSparsity:
    def test_element_with_no_edged_method_has_no_key(self, ir):
        catalog = ir["clusters"][_fq("Catalog")]["aggregate"]
        assert "method_edges" not in catalog

    def test_only_edged_methods_appear(self, ir):
        agg = ir["clusters"][_fq("Order")]["aggregate"]
        # ``touch`` neither raises nor is a handler method, so it is absent.
        assert "touch" not in agg["method_edges"]
        assert set(agg["method_edges"]) == {
            "annotate",
            "place",
            "register_new",
            "split",
        }


class TestFailOpen:
    def test_unreadable_source_yields_no_edges(self):
        # A dynamically built aggregate has no source file, so the view returns
        # empty facts for it. Its method builds and raises a registered event, as
        # the on-disk ``Order.place`` does. The missing source is then the only
        # reason it gets no edge. The on-disk ``Order`` is a positive control. Its
        # ``place`` edge shows that the builder ran the derivation.
        def _raise_method(self):
            self.raise_(m.OrderPlaced(order_id=self.id))

        Ghost = type(
            "GhostOrder",
            (Aggregate,),
            {
                **field_namespace(
                    {"name": (str | None, field(max_length=20, default=None))}
                ),
                "do_raise": _raise_method,
            },
        )
        domain = Domain(name="GhostEdges", root_path=".")
        domain.register(m.Order)
        domain.register(m.OrderPlaced)
        domain.register(Ghost)
        domain.init(traverse=False)

        ir = IRBuilder(domain).build()

        on_disk = ir["clusters"][_fq("Order")]["aggregate"]
        assert on_disk["method_edges"]["place"] == {"raises": [_fq("OrderPlaced")]}
        cluster = ir["clusters"][fqn(Ghost)]
        assert "method_edges" not in cluster["aggregate"]


class TestSchemaConformance:
    def test_built_ir_validates(self, ir):
        jsonschema.validate(ir, load_schema())

    @pytest.mark.parametrize(
        "method_edges",
        [{}, {"place": {}}],
        ids=["empty-map", "method-with-neither-side"],
    )
    def test_an_empty_edge_map_is_rejected(self, ir, method_edges):
        """The schema rejects an empty edge map, which the builder never writes."""
        ir["clusters"][_fq("Catalog")]["aggregate"]["method_edges"] = method_edges
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(ir, load_schema())
