"""Shared builders and fixtures for the diagnostics tests."""

from protean import Domain, handle
from protean.core.aggregate import apply
from protean.core.process_manager import BaseProcessManager
from protean.fields import Identifier, List, Reference
from protean.fields.simple import Float, String
from protean.ir.builder import IRBuilder
from tests.ir.support import (
    adapter_call_domain,
    deprecated_usage_domain,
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
        "DEPRECATED_OPTION",
        "DEPRECATED_IMPORT",
        "CROSS_AGGREGATE_REFERENCE",
        "ES_AGGREGATE_NO_EVENTS",
        "VALUE_OBJECT_MUTABLE_FIELD",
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


def build_diagnostics_test_domain() -> Domain:
    """Build a domain with unhandled events and unused commands."""
    domain = Domain(name="DiagTest", root_path=".")

    @domain.event(part_of="Order")
    class OrderPlaced:
        order_id = Identifier(identifier=True)

    @domain.event(part_of="Order")
    class OrderCancelled:
        order_id = Identifier(identifier=True)

    @domain.command(part_of="Order")
    class PlaceOrder:
        customer_name = String(required=True)

    @domain.aggregate
    class Order:
        customer_name = String(max_length=100, required=True)
        total = Float(min_value=0.0)

    domain.init(traverse=False)
    return domain


def _build_domain_with_rules(rules: list[str]) -> Domain:
    domain = Domain(name="CustomRuleTest", root_path=".")
    domain.config["lint"] = {"rules": rules}

    @domain.aggregate
    class Widget:
        label = String(max_length=50)

    domain.init(traverse=False)
    return domain


def build_all_categories_domain() -> Domain:
    """Build a domain that emits at least one diagnostic in each built-in category."""
    domain = Domain(name="AllCategories", root_path=".")

    @domain.aggregate(deprecated={"since": "0.15", "removal": "1.0"})
    class Order:  # deprecation + handler_completeness (no command handler)
        name = String(max_length=100)

    @domain.event(part_of=Order)
    class OrderNudged:  # aggregate_design (EVENT_WITHOUT_DATA) + UNHANDLED_EVENT
        pass

    @domain.event(part_of=Order)
    class OrderPlaced:  # versioning (UPCASTER_GAP) + UNHANDLED_EVENT
        __version__ = 2
        name = String()

    domain.init(traverse=False)
    return domain


def _build_aggregate_design_domain() -> Domain:
    """Build a domain that emits the aggregate-design fitness-function codes.

    No aggregate here has an invariant, which emits ``AGGREGATE_NO_INVARIANTS``.
    The shared schema-enrichment assertions then cover each of the emit sites.
    """
    domain = Domain(name="AggregateDesign", root_path=".")

    @domain.aggregate
    class Order:
        total = Float()

    @domain.aggregate
    class Customer:
        name = String()
        order = Reference(Order)  # CROSS_AGGREGATE_REFERENCE

    @domain.aggregate(event_sourced=True)
    class Ledger:  # ES_AGGREGATE_NO_EVENTS — no events declared
        balance = Float()

    @domain.value_object(part_of=Order)
    class ShippingLabel:
        carrier = String()
        tags = List()  # VALUE_OBJECT_MUTABLE_FIELD

        def __post_init__(self):  # POST_INIT_NEVER_CALLED
            pass

    domain.init(traverse=False)
    return domain


def _build_completeness_domain() -> Domain:
    """Build a domain that emits seven built-in codes.

    The codes are UNUSED_COMMAND, PUBLISHED_NO_EXTERNAL_BROKER,
    PROJECTION_WITHOUT_PROJECTOR, AGGREGATE_TOO_LARGE, HANDLER_TOO_BROAD,
    DEPRECATED_FIELD and AGGREGATE_WITHOUT_COMMAND_HANDLER.
    """
    domain = Domain(name="EnrichCompleteness", root_path=".")
    domain.config["lint"] = {"aggregate_size_limit": 1, "handler_breadth_limit": 1}

    @domain.aggregate
    class Order:
        legacy = String(max_length=10, deprecated="0.15")  # DEPRECATED_FIELD

    @domain.entity(part_of=Order)
    class LineItem:  # two entities > size limit 1 → AGGREGATE_TOO_LARGE
        sku = String(max_length=10)

    @domain.entity(part_of=Order)
    class Discount:
        code = String(max_length=10)

    @domain.command(part_of=Order)
    class PlaceOrder:
        name = String(required=True)

    @domain.command(part_of=Order)
    class CancelOrder:
        name = String(required=True)

    @domain.command(part_of=Order)
    class ArchiveOrder:  # no handler → UNUSED_COMMAND
        name = String(required=True)

    @domain.command_handler(part_of=Order)
    class OrderHandler:  # handles 2 > breadth limit 1 → HANDLER_TOO_BROAD
        @handle(PlaceOrder)
        def place(self, command):
            pass

        @handle(CancelOrder)
        def cancel(self, command):
            pass

    @domain.event(part_of=Order, published=True)
    class OrderShipped:  # published, no external broker → PUBLISHED_NO_EXTERNAL_BROKER
        order_id = Identifier(required=True)

    @domain.projection
    class OrderView:  # no projector → PROJECTION_WITHOUT_PROJECTOR
        order_id = Identifier(identifier=True)

    domain.init(traverse=False)
    return domain


def _build_es_domain() -> Domain:
    """Build a domain that emits ES_EVENT_MISSING_APPLY and DEPRECATED_OPTION.

    DEPRECATED_OPTION comes from the ``is_event_sourced`` alias site in
    ``_diagnose_deprecated_options``.
    """
    import warnings

    domain = Domain(name="EnrichEs", root_path=".")

    @domain.event(part_of="Wallet")
    class WalletCreated:
        wallet_id = Identifier(identifier=True)

    @domain.event(part_of="Wallet")
    class FundsAdded:
        amount = Float(required=True)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # `is_event_sourced` alias is deprecated

        @domain.aggregate(is_event_sourced=True)  # alias → DEPRECATED_OPTION
        class Wallet:
            balance = Float(default=0.0)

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

    @domain.aggregate
    class Order:
        name = String(max_length=50)

    @domain.event(part_of=Order)
    class OrderPlaced:
        order_id = Identifier(identifier=True)

    @domain.projection
    class OrderView:
        order_id = Identifier(identifier=True)

    @domain.projector(projector_for=OrderView, aggregates=[Order])
    class OrderViewProjector:
        @handle(OrderPlaced)
        def on_placed(self, event):
            pass

    @domain.query_handler(part_of=OrderView)  # no query → QUERY_HANDLER_WITHOUT_QUERY
    class OrderViewQueryHandler:
        pass

    @domain.process_manager(
        stream_categories=["order"]
    )  # no end → PROCESS_MANAGER_UNCLOSED
    class OrderSaga:
        order_id = Identifier()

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
    That includes the second ``DEPRECATED_OPTION`` site (command
    ``published``), which no other test asserts on.
    """
    import warnings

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

    # A command's ``published`` option emits DEPRECATED_OPTION from its own dict.
    # This dict and the dict for the aggregate's ``is_event_sourced`` alias are
    # both copied by hand, so the enrichment assertions must cover both.
    cmd_domain = Domain(name="EnrichCmdOption", root_path=".")

    @cmd_domain.aggregate
    class Order:
        name = String(max_length=10)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")

        @cmd_domain.command(part_of=Order, published=True)
        class PlaceOrder:
            name = String(required=True)

    cmd_domain.init(traverse=False)
    diagnostics += _diagnostics_of(cmd_domain)

    # DEPRECATED_IMPORT comes from an on-disk scan of a module that uses
    # ``Method``, ``Nested`` and a deprecated ``protean.utils`` plumbing access.
    import_domain = Domain(name="EnrichDeprecatedImport", root_path=".")
    import_domain.register(deprecated_usage_domain.DeprecatedUsageOrder)
    import_domain.init(traverse=False)
    diagnostics += _diagnostics_of(import_domain)

    # Two aggregates that reference each other emit CIRCULAR_CLUSTER_DEPENDENCY.
    cycle_domain = Domain(name="EnrichCycle", root_path=".")

    @cycle_domain.aggregate
    class CycleOrder:
        name = String(max_length=10)
        customer = Reference("CycleCustomer")

    @cycle_domain.aggregate
    class CycleCustomer:
        name = String(max_length=10)
        order = Reference("CycleOrder")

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

    @sub_domain.subscriber(broker="default", stream="payments")
    class PaymentSubscriber:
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

    @xc_domain.aggregate
    class Order:
        name = String(max_length=50)

    @xc_domain.aggregate
    class Shipment:
        name = String(max_length=50)

    @xc_domain.command(part_of=Order)
    class PlaceOrder:
        order_id = Identifier(identifier=True)

    @xc_domain.command(part_of=Shipment)
    class DispatchShipment:
        shipment_id = Identifier(identifier=True)

    @xc_domain.command_handler(part_of=Order)
    class OrderCommandHandler:
        @handle(PlaceOrder)
        def place(self, command):
            pass

    xc_domain.init(traverse=False)
    method = next(iter(OrderCommandHandler._handlers[PlaceOrder.__type__]))
    OrderCommandHandler._handlers[DispatchShipment.__type__] = {method}
    diagnostics += _diagnostics_of(xc_domain)

    # One domain emits all three info-level naming codes.
    naming_domain = Domain(name="EnrichNaming", root_path=".")

    @naming_domain.event(part_of="OrderProcessing")
    class OrderShipping:  # gerund → EVENT_NOT_PAST_TENSE
        order_id = Identifier(identifier=True)

    @naming_domain.command(part_of="OrderProcessing")
    class OrderCommand:  # non-imperative → COMMAND_NOT_IMPERATIVE
        order_id = Identifier(identifier=True)

    @naming_domain.aggregate
    class OrderProcessing:  # gerund → AGGREGATE_NOT_NOUN
        name = String(max_length=50)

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

    @domain.aggregate
    class OrderA:
        name = String(max_length=50)

    @domain.aggregate
    class OrderB:
        name = String(max_length=50)

    @domain.aggregate
    class OrderC:
        name = String(max_length=50)

    @domain.aggregate
    class OrderD:
        name = String(max_length=50)

    @domain.aggregate
    class OrderE:
        name = String(max_length=50)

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
    domain.register(handler_io_domain.IoPlaced, part_of=handler_io_domain.IoOrder)
    for cls in handlers:
        # A process manager is not `part_of` an aggregate; it correlates across
        # several, so it takes no such option.
        if issubclass(cls, BaseProcessManager):
            domain.register(cls)
        else:
            domain.register(cls, part_of=handler_io_domain.IoOrder)
    domain.init(traverse=False)
    return domain


def _build_infra_domain(name: str, lint: dict | None = None, **register_kwargs):
    domain = Domain(name=name, root_path=".")
    if lint is not None:
        domain.config["lint"] = lint
    domain.register(infra_import_domain.Money)
    domain.register(infra_import_domain.InfraOrder, **register_kwargs)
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
