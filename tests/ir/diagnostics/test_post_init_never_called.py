import pytest

from protean import (
    Aggregate,
    ApplicationService,
    Command,
    Domain,
    DomainService,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
    handle,
    invariant,
)
from protean.fields import auto
from protean.ir.builder import IRBuilder
from protean.utils import DomainObjects, fqn

CODE = "POST_INIT_NEVER_CALLED"


def _findings(ir: dict) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == CODE]


def _post_init(self):
    raise AssertionError("Pydantic never calls __post_init__")


def _register_aggregate(domain):
    class Order(Aggregate):
        total: float | None = None
        __post_init__ = _post_init

    domain.register(Order)

    return Order, "Aggregate"


def _register_entity(domain):
    class Order(Aggregate):
        total: float | None = None

    domain.register(Order)

    class LineItem(Entity, part_of=Order):
        sku: str | None = None
        __post_init__ = _post_init

    domain.register(LineItem)

    return LineItem, "Entity"


def _register_value_object(domain):
    class EmailAddress(ValueObject):
        address: str | None = None
        __post_init__ = _post_init

    domain.register(EmailAddress)

    return EmailAddress, "Value object"


def _register_command(domain):
    class Order(Aggregate):
        total: float | None = None

    domain.register(Order)

    class PlaceOrder(Command, part_of=Order):
        order_id: str | None = None
        __post_init__ = _post_init

    domain.register(PlaceOrder)

    return PlaceOrder, "Command"


def _register_event(domain):
    class Order(Aggregate):
        total: float | None = None

    domain.register(Order)

    class OrderPlaced(Event, part_of=Order):
        order_id: str | None = None
        __post_init__ = _post_init

    domain.register(OrderPlaced)

    return OrderPlaced, "Event"


def _register_projection(domain):
    class OrderSummary(Projection):
        order_id: str = auto(identifier=True)
        __post_init__ = _post_init

    domain.register(OrderSummary)

    return OrderSummary, "Projection"


def _register_query(domain):
    class OrderSummary(Projection):
        order_id: str = auto(identifier=True)

    domain.register(OrderSummary)

    class FindOrder(Query, part_of=OrderSummary):
        order_id: str | None = None
        __post_init__ = _post_init

    domain.register(FindOrder)

    return FindOrder, "Query"


def _register_process_manager(domain):
    class Order(Aggregate):
        total: float | None = None

    domain.register(Order)

    class OrderPlaced(Event, part_of=Order):
        order_id: str | None = None

    domain.register(OrderPlaced)

    class OrderSaga(ProcessManager, stream_categories=["order"]):
        order_id: str | None = None
        __post_init__ = _post_init

        @handle(OrderPlaced, start=True, end=True, correlate="order_id")
        def on_placed(self, event):
            self.order_id = event.order_id

    domain.register(OrderSaga)

    return OrderSaga, "Process manager"


class BaseOrder(Aggregate, abstract=True):
    total: float | None = None
    __post_init__ = _post_init


class Order(BaseOrder):
    reference: str | None = None


class OrderOverridingPostInit(BaseOrder):
    reference: str | None = None

    def __post_init__(self):
        raise AssertionError("never runs")


class OrderWithClassmethodPostInit(Aggregate):
    total: float | None = None

    @classmethod
    def __post_init__(cls):
        raise AssertionError("never runs")


class AuditMixin:
    def __post_init__(self):
        raise AssertionError("never runs")


class OrderWithAuditMixin(Aggregate, AuditMixin):
    total: float | None = None


class ClassmethodAuditMixin:
    @classmethod
    def __post_init__(cls):
        raise AssertionError("never runs")


class OrderWithClassmethodAuditMixin(Aggregate, ClassmethodAuditMixin):
    total: float | None = None


class OrderWithPostInit(Aggregate):
    total: float | None = None
    __post_init__ = _post_init


class EmailAddress(ValueObject, part_of=OrderWithPostInit):
    address: str | None = None
    __post_init__ = _post_init


class TestPostInitReported:
    @pytest.mark.parametrize(
        "register",
        [
            _register_aggregate,
            _register_entity,
            _register_value_object,
            _register_command,
            _register_event,
            _register_projection,
            _register_query,
            _register_process_manager,
        ],
        ids=[
            "aggregate",
            "entity",
            "value_object",
            "command",
            "event",
            "projection",
            "query",
            "process_manager",
        ],
    )
    def test_element_with_post_init_reported(self, register):
        domain = Domain(name="PostInit", root_path=".")
        cls, label = register(domain)
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        findings = _findings(ir)
        assert len(findings) == 1
        finding = findings[0]
        assert finding["element"] == fqn(cls)
        assert finding["level"] == "warning"
        assert finding["category"] == "aggregate_design"
        assert finding["message"].startswith(
            f"{label} `{cls.__name__}` defines `__post_init__`, which Protean "
            f"never calls."
        )
        assert "@invariant.post" in finding["rule"]["fix"]

    def test_method_from_mixin_reported_with_its_owner(self):
        domain = Domain(name="PostInitMixin", root_path=".")
        try:
            domain.register(OrderWithAuditMixin)

            domain.init(traverse=False)
            findings = _findings(IRBuilder(domain).build())

            assert len(findings) == 1
            assert findings[0]["element"] == fqn(OrderWithAuditMixin)
            assert (
                "Aggregate `OrderWithAuditMixin` has `__post_init__`, inherited "
                "from `AuditMixin`, which Protean never calls."
                in findings[0]["message"]
            )
        finally:
            domain.close()

    def test_abstract_base_reported_on_concrete_subclass_only(self):
        domain = Domain(name="PostInitAbstract", root_path=".")
        try:
            domain.register(BaseOrder, abstract=True)
            domain.register(Order)

            domain.init(traverse=False)
            findings = _findings(IRBuilder(domain).build())

            assert [f["element"] for f in findings] == [fqn(Order)]
            assert (
                "Aggregate `Order` has `__post_init__`, inherited from `BaseOrder`"
                in findings[0]["message"]
            )
        finally:
            domain.close()

    def test_override_of_a_base_method_reported_as_defined(self):
        domain = Domain(name="PostInitOverride", root_path=".")
        try:
            domain.register(BaseOrder, abstract=True)
            domain.register(OrderOverridingPostInit)

            domain.init(traverse=False)
            findings = _findings(IRBuilder(domain).build())

            assert len(findings) == 1
            assert findings[0]["message"] == (
                "Aggregate `OrderOverridingPostInit` defines `__post_init__`, "
                "which Protean never calls."
            )
        finally:
            domain.close()

    def test_classmethod_defined_on_element_reported(self):
        domain = Domain(name="PostInitClassmethod", root_path=".")
        try:
            domain.register(OrderWithClassmethodPostInit)

            domain.init(traverse=False)
            findings = _findings(IRBuilder(domain).build())

            assert len(findings) == 1
            assert findings[0]["message"] == (
                "Aggregate `OrderWithClassmethodPostInit` defines `__post_init__`, "
                "which Protean never calls."
            )
        finally:
            domain.close()

    def test_classmethod_inherited_from_mixin_reported(self):
        domain = Domain(name="PostInitClassmethodMixin", root_path=".")
        try:
            domain.register(OrderWithClassmethodAuditMixin)

            domain.init(traverse=False)
            findings = _findings(IRBuilder(domain).build())

            assert len(findings) == 1
            assert "inherited from `ClassmethodAuditMixin`" in findings[0]["message"]
        finally:
            domain.close()

    def test_owner_with_the_element_name_named_in_full(self):
        domain = Domain(name="PostInitSameName", root_path=".")
        base = _abstract_order()

        class Order(base):
            reference: str | None = None

        try:
            domain.register(base, abstract=True)
            domain.register(Order)

            domain.init(traverse=False)
            findings = _findings(IRBuilder(domain).build())

            assert len(findings) == 1
            assert f"inherited from `{fqn(base)}`" in findings[0]["message"]
        finally:
            domain.close()

    def test_each_offending_element_reported(self):
        domain = Domain(name="PostInitMany", root_path=".")
        try:
            domain.register(OrderWithPostInit)

            domain.register(EmailAddress)

            domain.init(traverse=False)
            findings = _findings(IRBuilder(domain).build())

            assert sorted(f["element"] for f in findings) == sorted(
                [fqn(OrderWithPostInit), fqn(EmailAddress)]
            )
        finally:
            domain.close()


def _abstract_order() -> type:
    class Order(Aggregate, abstract=True):
        total: float | None = None
        __post_init__ = _post_init

    return Order


class OrderWithoutPostInit(Aggregate):
    total: float | None = None


class EmailAddressWithoutPostInit(ValueObject, part_of=OrderWithoutPostInit):
    address: str | None = None


class OrderWithInvariantPost(Aggregate):
    total: float | None = None

    @invariant.post
    def total_is_not_negative(self):
        pass


class EmailAddressWithModelPostInit(ValueObject, part_of=OrderWithInvariantPost):
    address: str | None = None

    def model_post_init(self, context, /):
        super().model_post_init(context)


class Customer(Aggregate):
    name: str | None = None


class OrderService(ApplicationService, part_of=OrderWithoutPostInit):
    def __post_init__(self):
        pass


class Pricing(DomainService, part_of=[OrderWithoutPostInit, Customer]):
    def __post_init__(self):
        pass


class OrderWithPostInitSetToNone(Aggregate):
    total: float | None = None
    __post_init__ = None


class TestPostInitNotReported:
    def test_elements_without_post_init_not_reported(self):
        domain = Domain(name="PostInitNone", root_path=".")
        try:
            domain.register(OrderWithoutPostInit)

            domain.register(EmailAddressWithoutPostInit)

            domain.init(traverse=False)
            assert _findings(IRBuilder(domain).build()) == []
        finally:
            domain.close()

    def test_model_post_init_and_invariant_post_not_reported(self):
        domain = Domain(name="PostInitAlternatives", root_path=".")
        try:
            domain.register(OrderWithInvariantPost)

            domain.register(EmailAddressWithModelPostInit)

            domain.init(traverse=False)
            assert _findings(IRBuilder(domain).build()) == []
        finally:
            domain.close()

    def test_services_with_post_init_not_reported(self):
        domain = Domain(name="PostInitServices", root_path=".")
        try:
            domain.register(OrderWithoutPostInit)

            domain.register(Customer)

            domain.register(OrderService)

            domain.register(Pricing)

            domain.init(traverse=False)
            assert _findings(IRBuilder(domain).build()) == []
        finally:
            domain.close()

    def test_post_init_set_to_none_not_reported(self):
        domain = Domain(name="PostInitNone", root_path=".")
        try:
            domain.register(OrderWithPostInitSetToNone)

            domain.init(traverse=False)
            assert _findings(IRBuilder(domain).build()) == []
        finally:
            domain.close()

    def test_internal_element_not_reported(self):
        domain = Domain(name="PostInitInternal", root_path=".")

        class Marker:
            label: str | None = None
            __post_init__ = _post_init

        domain._register_element(DomainObjects.VALUE_OBJECT, Marker, internal=True)
        domain.init(traverse=False)
        assert _findings(IRBuilder(domain).build()) == []


def _email_domain(lint: dict | None = None, **options) -> Domain:
    domain = Domain(name="PostInitSuppress", root_path=".")

    class EmailAddress(ValueObject, domain=domain, **options):
        address: str | None = None
        __post_init__ = _post_init

    if lint is not None:
        domain.config["lint"] = lint
    domain.init(traverse=False)
    return domain


class TestPostInitSuppression:
    def test_unsuppressed_baseline_reports_the_finding(self):
        assert len(_findings(IRBuilder(_email_domain()).build())) == 1

    def test_suppress_checks_removes_finding(self):
        domain = _email_domain(suppress_checks=[CODE])
        assert _findings(IRBuilder(domain).build()) == []

    def test_lint_suppressions_remove_finding(self):
        domain = _email_domain(lint={"suppressions": {CODE: 1}})
        assert _findings(IRBuilder(domain).build()) == []
