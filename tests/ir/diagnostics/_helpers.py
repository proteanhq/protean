"""Shared builders and fixtures for the diagnostics tests."""

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Projector,
    QueryHandler,
    Subscriber,
    ValueObject,
    handle,
)
from protean.core.aggregate import apply
from protean.fields import Reference, auto, field
from protean.ir.builder import IRBuilder
from tests.ir.support import (
    adapter_call_domain,
    handler_io_domain,
    infra_import_domain,
)

_FIXTURES = "tests.ir.custom_lint_fixtures"

_BUILTIN_CODES = frozenset(
    {
        "UNHANDLED_EVENT",
        "UNUSED_COMMAND",
        "ES_EVENT_MISSING_APPLY",
        "PUBLISHED_NO_EXTERNAL_BROKER",
        "AGGREGATE_WITHOUT_COMMAND_HANDLER",
        "PROJECTION_WITHOUT_PROJECTOR",
        "AGGREGATE_TOO_LARGE",
        "HANDLER_PERSISTS_AND_CALLS_OUT",
        "HANDLER_TOO_BROAD",
        "EVENT_WITHOUT_DATA",
        "UPCASTER_GAP",
        "DEPRECATED_ELEMENT",
        "DEPRECATED_FIELD",
        "CROSS_AGGREGATE_REFERENCE",
        "ES_AGGREGATE_NO_EVENTS",
        "AGGREGATE_NO_INVARIANTS",
        "CIRCULAR_CLUSTER_DEPENDENCY",
        "INFRA_IMPORT_IN_DOMAIN",
        "ADAPTER_CALL_IN_DOMAIN",
        "QUERY_HANDLER_WITHOUT_QUERY",
        "PROJECTOR_HANDLES_ORPHANED_EVENT",
        "COMMAND_HANDLER_CROSS_CLUSTER",
        "SUBSCRIBER_NO_STREAMS",
        "PROCESS_MANAGER_UNCLOSED",
        "EVENT_NOT_PAST_TENSE",
        "COMMAND_NOT_IMPERATIVE",
        "AGGREGATE_NOT_NOUN",
        "POST_INIT_NEVER_CALLED",
    }
)

type CycleOrderId = str
type CycleCustomerId = str


def build_diagnostics_test_domain() -> Domain:
    """Build a domain with unhandled events and unused commands."""
    domain = Domain(name="DiagTest", root_path=".")

    class OrderPlaced(Event, part_of="Order", domain=domain):
        order_id: str = field(identifier=True)

    class OrderCancelled(Event, part_of="Order", domain=domain):
        order_id: str = field(identifier=True)

    class PlaceOrder(Command, part_of="Order", domain=domain):
        customer_name: str

    class Order(Aggregate, domain=domain):
        customer_name: str = field(max_length=100)
        total: float | None = field(min_value=0.0, default=None)

    domain.init(traverse=False)
    return domain


def _build_domain_with_rules(rules: list[str]) -> Domain:
    domain = Domain(name="CustomRuleTest", root_path=".")
    domain.config["lint"] = {"rules": rules}

    class Widget(Aggregate, domain=domain):
        label: str | None = field(max_length=50, default=None)

    domain.init(traverse=False)
    return domain


def build_all_categories_domain() -> Domain:
    """Build a domain that emits at least one diagnostic in each built-in category."""
    domain = Domain(name="AllCategories", root_path=".")

    class Order(
        Aggregate, deprecated={"since": "0.15", "removal": "1.0"}, domain=domain
    ):  # deprecation + handler_completeness (no command handler)
        name: str | None = field(max_length=100, default=None)

    class OrderNudged(
        Event, part_of=Order, domain=domain
    ):  # aggregate_design (EVENT_WITHOUT_DATA) + UNHANDLED_EVENT
        pass

    class OrderPlaced(
        Event, part_of=Order, domain=domain
    ):  # versioning (UPCASTER_GAP) + UNHANDLED_EVENT
        __version__ = 2
        name: str | None = None

    domain.init(traverse=False)
    return domain


def _build_aggregate_design_domain() -> Domain:
    """Build a domain that emits the aggregate-design fitness-function codes.

    No aggregate here has an invariant, which emits ``AGGREGATE_NO_INVARIANTS``.
    The shared schema-enrichment assertions then cover each of the emit sites.
    """
    domain = Domain(name="AggregateDesign", root_path=".")

    class Order(Aggregate, domain=domain):
        total: float | None = None

    class Customer(Aggregate, domain=domain):
        name: str | None = None
        order = Reference(Order)  # CROSS_AGGREGATE_REFERENCE

    class Ledger(
        Aggregate, event_sourced=True, domain=domain
    ):  # ES_AGGREGATE_NO_EVENTS — no events declared
        balance: float | None = None

    class ShippingLabel(ValueObject, part_of=Order, domain=domain):
        carrier: str | None = None

        def __post_init__(self):  # POST_INIT_NEVER_CALLED
            pass

    domain.init(traverse=False)
    return domain


def _build_completeness_domain() -> Domain:
    """Build a domain that emits eight built-in codes.

    The codes are UNUSED_COMMAND, PUBLISHED_NO_EXTERNAL_BROKER,
    PROJECTION_WITHOUT_PROJECTOR, AGGREGATE_TOO_LARGE, HANDLER_TOO_BROAD,
    DEPRECATED_FIELD, AGGREGATE_NO_INVARIANTS and UNRAISED_EVENT.
    """
    domain = Domain(name="EnrichCompleteness", root_path=".")
    domain.config["lint"] = {"aggregate_size_limit": 1, "handler_breadth_limit": 1}

    class Order(Aggregate, domain=domain):
        legacy: str | None = field(
            max_length=10, deprecated="0.15", default=None
        )  # DEPRECATED_FIELD

    class LineItem(
        Entity, part_of=Order, domain=domain
    ):  # two entities > size limit 1 → AGGREGATE_TOO_LARGE
        sku: str | None = field(max_length=10, default=None)

    class Discount(Entity, part_of=Order, domain=domain):
        code: str | None = field(max_length=10, default=None)

    class PlaceOrder(Command, part_of=Order, domain=domain):
        name: str

    class CancelOrder(Command, part_of=Order, domain=domain):
        name: str

    class ArchiveOrder(
        Command, part_of=Order, domain=domain
    ):  # no handler → UNUSED_COMMAND
        name: str

    class OrderHandler(
        CommandHandler, part_of=Order, domain=domain
    ):  # handles 2 > breadth limit 1 → HANDLER_TOO_BROAD
        @handle(PlaceOrder)
        def place(self, command):
            pass

        @handle(CancelOrder)
        def cancel(self, command):
            pass

    class OrderShipped(
        Event, part_of=Order, published=True, domain=domain
    ):  # published, no external broker → PUBLISHED_NO_EXTERNAL_BROKER
        order_id: str

    class OrderView(
        Projection, domain=domain
    ):  # no projector → PROJECTION_WITHOUT_PROJECTOR
        order_id: str = auto(identifier=True)

    domain.init(traverse=False)
    return domain


def _build_es_domain() -> Domain:
    """Build a domain that emits ES_EVENT_MISSING_APPLY."""
    domain = Domain(name="EnrichEs", root_path=".")

    class WalletCreated(Event, part_of="Wallet", domain=domain):
        wallet_id: str = field(identifier=True)

    class FundsAdded(Event, part_of="Wallet", domain=domain):
        amount: float

    class Wallet(Aggregate, event_sourced=True, domain=domain):
        balance: float = 0.0

        @apply
        def created(self, event: WalletCreated) -> None:  # no @apply for FundsAdded
            pass

    domain.init(traverse=False)
    return domain


def _build_flow_fitness_domain() -> Domain:
    """Build a domain that emits the three flow-fitness codes for schema enrichment.

    The codes are QUERY_HANDLER_WITHOUT_QUERY, PROJECTOR_HANDLES_ORPHANED_EVENT
    and PROCESS_MANAGER_UNCLOSED.
    """
    domain = Domain(name="EnrichFlowFitness", root_path=".")

    class Order(Aggregate, domain=domain):
        name: str | None = field(max_length=50, default=None)

    class OrderPlaced(Event, part_of=Order, domain=domain):
        order_id: str = field(identifier=True)

    class OrderView(Projection, domain=domain):
        order_id: str = auto(identifier=True)

    class OrderViewProjector(
        Projector, projector_for=OrderView, aggregates=[Order], domain=domain
    ):
        @handle(OrderPlaced)
        def on_placed(self, event):
            pass

    class OrderViewQueryHandler(QueryHandler, part_of=OrderView, domain=domain):
        pass

    class OrderSaga(ProcessManager, stream_categories=["order"], domain=domain):
        order_id: str | None = None

        @handle(OrderPlaced, start=True, correlate="order_id")
        def on_placed(self, event):
            self.order_id = event.order_id

    domain.init(traverse=False)

    # A projector handler key for a stale ``__type__`` is orphaned. No live
    # domain can register one, so only materialized IR holds it. The key is
    # injected here so the enrichment assertions cover the
    # PROJECTOR_HANDLES_ORPHANED_EVENT emit site.
    method = next(iter(OrderViewProjector._handlers[OrderPlaced.__type__]))
    OrderViewProjector._handlers["EnrichFlowFitness.RemovedEvent.v1"] = {method}

    return domain


def _diagnostics_of(domain: Domain) -> list[dict]:
    """Return the domain's IR diagnostics and close it, so another domain can register its classes."""
    try:
        return IRBuilder(domain).build()["diagnostics"]
    finally:
        domain.close()


def _all_builtin_diagnostics() -> list[dict]:
    """Return diagnostics for every built-in code, merged from small domains.

    Rules interact when one domain holds the setups for every built-in code.
    This helper builds one minimal domain per code or compatible group. The
    schema-enrichment assertions run over the merged list, which covers every
    emit site.
    """
    diagnostics: list[dict] = []
    diagnostics += _diagnostics_of(build_all_categories_domain())
    diagnostics += _diagnostics_of(_build_completeness_domain())
    diagnostics += _diagnostics_of(_build_es_domain())
    diagnostics += _diagnostics_of(_build_aggregate_design_domain())
    # HANDLER_PERSISTS_AND_CALLS_OUT needs a handler whose method body reaches
    # both a repository and an I/O library, which only the on-disk fixture has.
    diagnostics += _diagnostics_of(
        _build_handler_io_domain(
            "EnrichHandlerIo", handler_io_domain.PersistsAndCallsOut
        )
    )

    # Two aggregates that reference each other emit CIRCULAR_CLUSTER_DEPENDENCY.
    cycle_domain = Domain(name="EnrichCycle", root_path=".")

    class CycleOrder(Aggregate, domain=cycle_domain):
        order_id: CycleOrderId = auto(identifier=True)
        customer_id: CycleCustomerId | None = None

    class CycleCustomer(Aggregate, domain=cycle_domain):
        customer_id: CycleCustomerId = auto(identifier=True)
        order_id: CycleOrderId | None = None

    cycle_domain.init(traverse=False)
    diagnostics += _diagnostics_of(cycle_domain)

    # The fixture module imports ``protean.adapters``, for INFRA_IMPORT_IN_DOMAIN.
    infra_domain = Domain(name="EnrichInfra", root_path=".")
    infra_domain.config["lint"] = {"check_infra_imports": True}
    infra_domain.register(infra_import_domain.Money)
    infra_domain.register(infra_import_domain.InfraOrder)
    infra_domain.init(traverse=False)
    diagnostics += _diagnostics_of(infra_domain)

    # The fixture method calls ``protean.adapters``, for ADAPTER_CALL_IN_DOMAIN.
    adapter_domain = Domain(name="EnrichAdapterCall", root_path=".")
    adapter_domain.config["lint"] = {"check_adapter_calls": True}
    adapter_domain.register(adapter_call_domain.AdapterCallOrder)
    adapter_domain.init(traverse=False)
    diagnostics += _diagnostics_of(adapter_domain)

    diagnostics += _diagnostics_of(_build_flow_fitness_domain())

    # The subscriber factory requires a stream, so this helper clears the stream
    # after ``init``. SUBSCRIBER_NO_STREAMS guards that materialized-IR state.
    sub_domain = Domain(name="EnrichSubscriber", root_path=".")

    class PaymentSubscriber(
        Subscriber, broker="default", stream="payments", domain=sub_domain
    ):
        def __call__(self, payload):
            pass

    sub_domain.init(traverse=False)
    PaymentSubscriber.meta_.stream = None
    diagnostics += _diagnostics_of(sub_domain)

    # ``handler_setup`` refuses a handler for another cluster's command, so this
    # helper injects the foreign command type into the handler map. Stored or
    # hand-edited IR can carry that state, which COMMAND_HANDLER_CROSS_CLUSTER
    # guards.
    xc_domain = Domain(name="EnrichCrossCluster", root_path=".")

    class Order(Aggregate, domain=xc_domain):
        name: str | None = field(max_length=50, default=None)

    class Shipment(Aggregate, domain=xc_domain):
        name: str | None = field(max_length=50, default=None)

    class PlaceOrder(Command, part_of=Order, domain=xc_domain):
        order_id: str = field(identifier=True)

    class DispatchShipment(Command, part_of=Shipment, domain=xc_domain):
        shipment_id: str = field(identifier=True)

    class OrderCommandHandler(CommandHandler, part_of=Order, domain=xc_domain):
        @handle(PlaceOrder)
        def place(self, command):
            pass

    xc_domain.init(traverse=False)
    method = next(iter(OrderCommandHandler._handlers[PlaceOrder.__type__]))
    OrderCommandHandler._handlers[DispatchShipment.__type__] = {method}
    diagnostics += _diagnostics_of(xc_domain)

    # One domain emits all three info-level naming codes.
    naming_domain = Domain(name="EnrichNaming", root_path=".")

    class OrderShipping(
        Event, part_of="OrderProcessing", domain=naming_domain
    ):  # gerund → EVENT_NOT_PAST_TENSE
        order_id: str = field(identifier=True)

    class OrderCommand(
        Command, part_of="OrderProcessing", domain=naming_domain
    ):  # non-imperative → COMMAND_NOT_IMPERATIVE
        order_id: str = field(identifier=True)

    class OrderProcessing(
        Aggregate, domain=naming_domain
    ):  # gerund → AGGREGATE_NOT_NOUN
        name: str | None = field(max_length=50, default=None)

    naming_domain.init(traverse=False)
    diagnostics += _diagnostics_of(naming_domain)

    return diagnostics


def _codes_for(ir: dict, element_substr: str) -> list[str]:
    return [
        d["code"] for d in ir["diagnostics"] if element_substr in d.get("element", "")
    ]


def _build_five_finding_domain(suppressions: dict | None = None) -> Domain:
    """Build a domain with five AGGREGATE_WITHOUT_COMMAND_HANDLER findings, one per aggregate.

    The findings that survive suppression then sort by aggregate FQN. The order
    is deterministic and does not depend on the order the rules run in.
    """
    domain = Domain(name="AllowList", root_path=".")

    class OrderA(Aggregate, domain=domain):
        name: str | None = field(max_length=50, default=None)

    class OrderB(Aggregate, domain=domain):
        name: str | None = field(max_length=50, default=None)

    class OrderC(Aggregate, domain=domain):
        name: str | None = field(max_length=50, default=None)

    class OrderD(Aggregate, domain=domain):
        name: str | None = field(max_length=50, default=None)

    class OrderE(Aggregate, domain=domain):
        name: str | None = field(max_length=50, default=None)

    if suppressions is not None:
        domain.config["lint"] = {"suppressions": suppressions}

    domain.init(traverse=False)
    return domain


def _circular_findings(ir: dict) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == "CIRCULAR_CLUSTER_DEPENDENCY"]


def _infra_findings(ir: dict) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == "INFRA_IMPORT_IN_DOMAIN"]


def _adapter_findings(ir: dict) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == "ADAPTER_CALL_IN_DOMAIN"]


def _build_adapter_call_domain(
    name: str, lint: dict | None = None, elements: tuple[type, ...] | None = None
) -> Domain:
    domain = Domain(name=name, root_path=".")
    if lint is not None:
        domain.config["lint"] = lint
    for cls in elements or (adapter_call_domain.AdapterCallOrder,):
        domain.register(cls)
    domain.init(traverse=False)
    return domain


def _build_handler_io_domain(name: str, *handlers: type) -> Domain:
    domain = Domain(name=name, root_path=".")
    domain.register(handler_io_domain.IoOrder)
    domain.register(handler_io_domain.IoPlaced)
    for cls in handlers:
        domain.register(cls)
    domain.init(traverse=False)
    return domain


def _build_infra_domain(
    name: str,
    lint: dict | None = None,
    order: type = infra_import_domain.InfraOrder,
):
    domain = Domain(name=name, root_path=".")
    if lint is not None:
        domain.config["lint"] = lint
    domain.register(infra_import_domain.Money)
    domain.register(order)
    domain.init(traverse=False)
    return domain


def _findings(ir: dict, code: str) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == code]


def _assert_naming_diagnostic_shape(diag: dict) -> None:
    """Assert a naming-convention diagnostic carries the full diagnostic key set."""
    assert diag["category"] == "naming_conventions"
    assert diag["level"] == "info"
    assert diag["element"], "element FQN must be non-empty"
    assert diag["message"], "message must be non-empty"
    assert diag["rule"]["rationale"], "rule.rationale must be non-empty"
    assert diag["rule"]["fix"], "rule.fix must be non-empty"
    assert diag["suggestion"] == diag["rule"]["fix"]
