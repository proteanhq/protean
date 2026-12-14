import pytest

from protean import Domain, handle, invariant
from protean.core.aggregate import BaseAggregate
from protean.fields import Identifier
from protean.fields.simple import Float, String
from protean.ir.builder import IRBuilder
from protean.utils import DomainObjects, fqn

CODE = "POST_INIT_NEVER_CALLED"


def _findings(ir: dict) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == CODE]


def _post_init(self):
    raise AssertionError("Pydantic never calls __post_init__")


def _register_aggregate(domain):
    @domain.aggregate
    class Order:
        total = Float()
        __post_init__ = _post_init

    return Order, "Aggregate"


def _register_entity(domain):
    @domain.aggregate
    class Order:
        total = Float()

    @domain.entity(part_of=Order)
    class LineItem:
        sku = String()
        __post_init__ = _post_init

    return LineItem, "Entity"


def _register_value_object(domain):
    @domain.value_object
    class EmailAddress:
        address = String()
        __post_init__ = _post_init

    return EmailAddress, "Value object"


def _register_command(domain):
    @domain.aggregate
    class Order:
        total = Float()

    @domain.command(part_of=Order)
    class PlaceOrder:
        order_id = Identifier()
        __post_init__ = _post_init

    return PlaceOrder, "Command"


def _register_event(domain):
    @domain.aggregate
    class Order:
        total = Float()

    @domain.event(part_of=Order)
    class OrderPlaced:
        order_id = Identifier()
        __post_init__ = _post_init

    return OrderPlaced, "Event"


def _register_projection(domain):
    @domain.projection
    class OrderSummary:
        order_id = Identifier(identifier=True)
        __post_init__ = _post_init

    return OrderSummary, "Projection"


def _register_query(domain):
    @domain.projection
    class OrderSummary:
        order_id = Identifier(identifier=True)

    @domain.query(part_of=OrderSummary)
    class FindOrder:
        order_id = Identifier()
        __post_init__ = _post_init

    return FindOrder, "Query"


def _register_process_manager(domain):
    @domain.aggregate
    class Order:
        total = Float()

    @domain.event(part_of=Order)
    class OrderPlaced:
        order_id = Identifier()

    @domain.process_manager(stream_categories=["order"])
    class OrderSaga:
        order_id = Identifier()
        __post_init__ = _post_init

        @handle(OrderPlaced, start=True, end=True, correlate="order_id")
        def on_placed(self, event):
            self.order_id = event.order_id

    return OrderSaga, "Process manager"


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
        class AuditMixin:
            def __post_init__(self):
                raise AssertionError("never runs")

        domain = Domain(name="PostInitMixin", root_path=".")

        # The decorator keeps a mixin on the MRO only when the class names its
        # Protean base explicitly.
        @domain.aggregate
        class Order(BaseAggregate, AuditMixin):
            total = Float()

        domain.init(traverse=False)
        findings = _findings(IRBuilder(domain).build())

        assert len(findings) == 1
        assert findings[0]["element"] == fqn(Order)
        assert (
            "Aggregate `Order` has `__post_init__`, inherited from "
            "`AuditMixin`, which Protean never calls." in findings[0]["message"]
        )

    def test_abstract_base_reported_on_concrete_subclass_only(self):
        domain = Domain(name="PostInitAbstract", root_path=".")

        @domain.aggregate(abstract=True)
        class BaseOrder:
            total = Float()
            __post_init__ = _post_init

        @domain.aggregate
        class Order(BaseOrder):
            reference = String()

        domain.init(traverse=False)
        findings = _findings(IRBuilder(domain).build())

        assert [f["element"] for f in findings] == [fqn(Order)]
        assert (
            "Aggregate `Order` has `__post_init__`, inherited from `BaseOrder`"
            in findings[0]["message"]
        )

    def test_override_of_a_base_method_reported_as_defined(self):
        domain = Domain(name="PostInitOverride", root_path=".")

        @domain.aggregate(abstract=True)
        class BaseOrder:
            total = Float()
            __post_init__ = _post_init

        @domain.aggregate
        class Order(BaseOrder):
            reference = String()

            def __post_init__(self):
                raise AssertionError("never runs")

        domain.init(traverse=False)
        findings = _findings(IRBuilder(domain).build())

        assert len(findings) == 1
        assert findings[0]["message"] == (
            "Aggregate `Order` defines `__post_init__`, which Protean never calls."
        )

    def test_classmethod_defined_on_element_reported(self):
        domain = Domain(name="PostInitClassmethod", root_path=".")

        @domain.aggregate
        class Order:
            total = Float()

            @classmethod
            def __post_init__(cls):
                raise AssertionError("never runs")

        domain.init(traverse=False)
        findings = _findings(IRBuilder(domain).build())

        assert len(findings) == 1
        assert findings[0]["message"] == (
            "Aggregate `Order` defines `__post_init__`, which Protean never calls."
        )

    def test_classmethod_inherited_from_mixin_reported(self):
        class AuditMixin:
            @classmethod
            def __post_init__(cls):
                raise AssertionError("never runs")

        domain = Domain(name="PostInitClassmethodMixin", root_path=".")

        @domain.aggregate
        class Order(BaseAggregate, AuditMixin):
            total = Float()

        domain.init(traverse=False)
        findings = _findings(IRBuilder(domain).build())

        assert len(findings) == 1
        assert "inherited from `AuditMixin`" in findings[0]["message"]

    def test_owner_with_the_element_name_named_in_full(self):
        domain = Domain(name="PostInitSameName", root_path=".")
        base = _register_abstract_order(domain)

        @domain.aggregate
        class Order(base):
            reference = String()

        domain.init(traverse=False)
        findings = _findings(IRBuilder(domain).build())

        assert len(findings) == 1
        assert f"inherited from `{fqn(base)}`" in findings[0]["message"]

    def test_each_offending_element_reported(self):
        domain = Domain(name="PostInitMany", root_path=".")

        @domain.aggregate
        class Order:
            total = Float()
            __post_init__ = _post_init

        @domain.value_object(part_of=Order)
        class EmailAddress:
            address = String()
            __post_init__ = _post_init

        domain.init(traverse=False)
        findings = _findings(IRBuilder(domain).build())

        assert sorted(f["element"] for f in findings) == sorted(
            [fqn(Order), fqn(EmailAddress)]
        )


def _register_abstract_order(domain):
    @domain.aggregate(abstract=True)
    class Order:
        total = Float()
        __post_init__ = _post_init

    return Order


class TestPostInitNotReported:
    def test_elements_without_post_init_not_reported(self):
        domain = Domain(name="PostInitNone", root_path=".")

        @domain.aggregate
        class Order:
            total = Float()

        @domain.value_object(part_of=Order)
        class EmailAddress:
            address = String()

        domain.init(traverse=False)
        assert _findings(IRBuilder(domain).build()) == []

    def test_model_post_init_and_invariant_post_not_reported(self):
        domain = Domain(name="PostInitAlternatives", root_path=".")

        @domain.aggregate
        class Order:
            total = Float()

            @invariant.post
            def total_is_not_negative(self):
                pass

        @domain.value_object(part_of=Order)
        class EmailAddress:
            address = String()

            def model_post_init(self, context, /):
                super().model_post_init(context)

        domain.init(traverse=False)
        assert _findings(IRBuilder(domain).build()) == []

    def test_services_with_post_init_not_reported(self):
        domain = Domain(name="PostInitServices", root_path=".")

        @domain.aggregate
        class Order:
            total = Float()

        @domain.aggregate
        class Customer:
            name = String()

        @domain.application_service(part_of=Order)
        class OrderService:
            def __post_init__(self):
                pass

        @domain.domain_service(part_of=[Order, Customer])
        class Pricing:
            def __post_init__(self):
                pass

        domain.init(traverse=False)
        assert _findings(IRBuilder(domain).build()) == []

    def test_post_init_set_to_none_not_reported(self):
        domain = Domain(name="PostInitNone", root_path=".")

        @domain.aggregate
        class Order:
            total = Float()
            __post_init__ = None

        domain.init(traverse=False)
        assert _findings(IRBuilder(domain).build()) == []

    def test_internal_element_not_reported(self):
        domain = Domain(name="PostInitInternal", root_path=".")

        class Marker:
            label = String()
            __post_init__ = _post_init

        domain._register_element(DomainObjects.VALUE_OBJECT, Marker, internal=True)
        domain.init(traverse=False)
        assert _findings(IRBuilder(domain).build()) == []


def _email_domain(lint: dict | None = None, **options) -> Domain:
    domain = Domain(name="PostInitSuppress", root_path=".")

    @domain.value_object(**options)
    class EmailAddress:
        address = String()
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
