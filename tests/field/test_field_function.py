"""A field declared by its annotation, bare or with ``field()``.

``name: str = field()`` and ``count: int`` build a ``FieldSpec`` with the checks
of the matching factory. A bare ``str`` sets no ``max_length``, and ``String()``
sets it to 255.
"""

import datetime
import decimal
import enum
import typing
import warnings
from typing import Annotated, ClassVar

import pytest
from pydantic import Field

from protean import (
    Aggregate,
    Command,
    Domain,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
)
from protean.core.value_object import value_object_from_entity
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import (
    Boolean,
    Date,
    DateTime,
    Float,
    HasMany,
    Identifier,
    Integer,
    String,
    field,
)
from protean.fields import Decimal as DecimalField
from protean.fields import ValueObject as ValueObjectField
from protean.fields.spec import FieldSpec, resolve_fieldspecs
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from protean.utils.mixins import handle
from protean.utils.reflection import declared_fields, id_field

from . import deferred_annotation_elements as deferred


def _meta(cls) -> dict[str, FieldSpec]:
    return cls.__protean_field_meta__


def _errors(exc_info) -> dict:
    return exc_info.value.messages


def _types_and_required(cls, *names) -> dict[str, tuple]:
    meta = _meta(cls)
    return {name: (meta[name].python_type, meta[name].required) for name in names}


def _ir_fields(test_domain, aggregate_cls) -> dict:
    ir = IRBuilder(test_domain).build()
    return ir["clusters"][fqn(aggregate_cls)]["aggregate"]["fields"]


class Address(ValueObject):
    street: String(max_length=50)


class Status(enum.StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class TestFieldCall:
    def test_field_takes_keyword_arguments_only(self):
        with pytest.raises(TypeError):
            field("x")  # type: ignore[misc]

    def test_field_refuses_an_unknown_argument(self):
        with pytest.raises(TypeError):
            field(bogus=1)  # type: ignore[call-arg]

    def test_field_refuses_both_default_and_default_factory(self):
        with pytest.raises(IncorrectUsageError) as exc_info:
            field(default=[], default_factory=list)

        message = str(exc_info.value)
        assert "`default`" in message
        assert "`default_factory`" in message

    def test_fieldspec_refuses_both_default_and_default_factory(self):
        with pytest.raises(IncorrectUsageError) as exc_info:
            FieldSpec(list, default=[], default_factory=list)

        message = str(exc_info.value)
        assert "`default`" in message
        assert "`default_factory`" in message

    @pytest.mark.parametrize(
        ("factory", "parameter"),
        [
            pytest.param(lambda x: x, "x", id="positional"),
            pytest.param(lambda *, k: 0, "k", id="keyword-only"),
        ],
    )
    def test_field_refuses_a_factory_with_a_required_parameter(
        self, factory, parameter
    ):
        with pytest.raises(IncorrectUsageError) as exc_info:
            field(default_factory=factory)

        assert f"`{parameter}`" in str(exc_info.value)

    def test_a_factory_with_a_required_parameter_raises_in_the_class_body(self):
        with pytest.raises(IncorrectUsageError, match="`x`"):

            class Counter(Aggregate):
                value: int = field(default_factory=lambda x: x)

    @pytest.mark.parametrize(
        "factory",
        [
            pytest.param(dict, id="builtin-without-signature"),
            pytest.param(lambda *args: 0, id="var-positional"),
            pytest.param(lambda **kwargs: 0, id="var-keyword"),
            pytest.param(lambda x=1: x, id="parameter-with-default"),
        ],
    )
    def test_field_accepts_a_factory_callable_with_no_arguments(
        self, test_domain, factory
    ):
        class Holder(Aggregate):
            value: dict | int = field(default_factory=factory)

        test_domain.register(Holder)
        test_domain.init(traverse=False)

        assert Holder().value == factory()

    def test_fieldspec_keeps_accepting_a_factory_with_a_required_parameter(self):
        spec = FieldSpec(int, default_factory=lambda x: x)

        assert spec.default_factory is not None

    def test_field_repr_shows_its_arguments(self):
        assert repr(field()) == "field()"
        assert repr(field(default=3)) == "field(default=3)"
        assert repr(field(default_factory=list)) == "field(default_factory=list)"

    def test_fieldspec_repr_names_the_default_factory(self):
        spec = FieldSpec(list, default_factory=list)

        assert "default_factory=list" in repr(spec)

    def test_required_with_default_factory_warns(self):
        with pytest.warns(UserWarning, match="required=True"):
            FieldSpec(list, required=True, default_factory=list)


class CustomerWithRequiredName(Aggregate):
    name: str = field()


class CustomerWithCount(Aggregate):
    count: int


class CustomerWithLoyalty(Aggregate):
    loyalty: int = 0


class CustomerWithLevel(Aggregate):
    level: int = field(default=3)


class CustomerWithOptionalNotes(Aggregate):
    notes: str | None = field()


class CustomerWithOptionalRemark(Aggregate):
    remark: str | None = None


class CustomerWithTagsAndMeta(Aggregate):
    tags: list[str] = field(default_factory=list)
    meta: dict[str, int] = field(default_factory=dict)


numbers = iter(())


def next_number() -> int:
    return next(numbers)


class Counter(Aggregate):
    value = Integer(default=next_number)


class TestRequiredAndOptional:
    def test_field_call_declares_a_required_field(self):
        assert _types_and_required(CustomerWithRequiredName, "name") == {
            "name": (str, True)
        }
        with pytest.raises(ValidationError) as exc_info:
            CustomerWithRequiredName()
        assert _errors(exc_info)["name"] == ["is required"]

    def test_bare_annotation_declares_a_required_field(self):
        with pytest.raises(ValidationError) as exc_info:
            CustomerWithCount()
        assert _errors(exc_info)["count"] == ["is required"]

    def test_plain_default_fills_a_missing_value(self, test_domain):
        test_domain.register(CustomerWithLoyalty)
        test_domain.init(traverse=False)

        assert _meta(CustomerWithLoyalty)["loyalty"].default == 0
        assert CustomerWithLoyalty().loyalty == 0

    def test_field_default_fills_a_missing_value(self, test_domain):
        test_domain.register(CustomerWithLevel)
        test_domain.init(traverse=False)

        assert CustomerWithLevel().level == 3

    def test_optional_annotation_with_field_call_is_required_and_accepts_none(
        self, test_domain
    ):
        test_domain.register(CustomerWithOptionalNotes)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc_info:
            CustomerWithOptionalNotes()
        assert _errors(exc_info)["notes"] == ["is required"]
        assert CustomerWithOptionalNotes(notes=None).notes is None

    def test_optional_annotation_with_none_default_is_optional(self, test_domain):
        test_domain.register(CustomerWithOptionalRemark)
        test_domain.init(traverse=False)

        spec = _meta(CustomerWithOptionalRemark)["remark"]
        assert spec.required is False
        assert CustomerWithOptionalRemark().remark is None

    def test_plain_annotation_refuses_none(self):
        with pytest.raises(ValidationError) as exc_info:
            CustomerWithRequiredName(name=None)
        assert "name" in _errors(exc_info)

    def test_default_factory_gives_each_instance_its_own_object(self, test_domain):
        test_domain.register(CustomerWithTagsAndMeta)
        test_domain.init(traverse=False)

        first, second = CustomerWithTagsAndMeta(), CustomerWithTagsAndMeta()
        first.tags.append("vip")
        first.meta["visits"] = 1

        assert second.tags == []
        assert second.meta == {}

    def test_callable_default_in_field_raises_and_is_never_called(self):
        calls = []

        def make_name() -> str:
            calls.append(1)
            return "Ann"

        with pytest.raises(IncorrectUsageError, match="default_factory"):

            class Customer(Aggregate):
                name: str = field(default=make_name)

        assert calls == []

    def test_callable_default_in_a_factory_is_still_called(
        self, test_domain, monkeypatch
    ):
        monkeypatch.setitem(globals(), "numbers", iter(range(10, 20)))

        test_domain.register(Counter)
        test_domain.init(traverse=False)

        assert Counter().value == 10
        assert Counter().value == 11


class CustomerWithRatio(Aggregate):
    ratio: float


class CustomerWithBareName(Aggregate):
    name: str


class CustomerWithLabel(Aggregate):
    label: str = "none"


class Color(enum.StrEnum):
    RED = "RED"
    TAG = "<a>"


class Swatch(ValueObject):
    color: Color = field()


class BareDateTimeHolder(Aggregate):
    at: datetime.datetime


class FactoryDateTimeHolder(Aggregate):
    at = DateTime(required=True)


class Note(ValueObject):
    content: str


class BareNameHolder(Aggregate):
    name: str


class FactoryNameHolder(Aggregate):
    name: String(required=True)


class TestValidationMatchesTheFactories:
    def test_bare_int_refuses_a_bool(self):
        with pytest.raises(ValidationError) as exc_info:
            CustomerWithCount(count=True)
        assert "count" in _errors(exc_info)

    def test_bare_float_refuses_a_bool(self):
        with pytest.raises(ValidationError) as exc_info:
            CustomerWithRatio(ratio=True)
        assert "ratio" in _errors(exc_info)

    def test_required_str_refuses_an_empty_string(self):
        with pytest.raises(ValidationError) as exc_info:
            CustomerWithRequiredName(name="")
        assert "name" in _errors(exc_info)

    def test_bare_str_refuses_an_empty_string(self):
        with pytest.raises(ValidationError) as exc_info:
            CustomerWithBareName(name="")
        assert "name" in _errors(exc_info)

    def test_str_with_a_plain_default_accepts_an_empty_string(self, test_domain):
        test_domain.register(CustomerWithLabel)
        test_domain.init(traverse=False)

        assert CustomerWithLabel(label="").label == ""

    @pytest.mark.no_test_domain
    def test_str_enum_keeps_its_type_under_sanitize(self):
        domain = Domain(
            name="StrEnumSanitize", config={"field_defaults": {"sanitize": True}}
        )
        try:
            domain.register(Swatch)
            domain.init(traverse=False)

            with domain.domain_context():
                tagged = Swatch(color=Color.TAG).color
                red = Swatch(color="RED").color
            assert tagged is Color.TAG
            assert red is Color.RED
        finally:
            domain.close()

    def test_bare_datetime_gets_a_stdlib_time_zone_like_the_factory(self, test_domain):
        test_domain.register(BareDateTimeHolder)
        test_domain.register(FactoryDateTimeHolder)
        test_domain.init(traverse=False)

        bare = BareDateTimeHolder(at="2026-01-01T12:00:00+05:30").at
        factory = FactoryDateTimeHolder(at="2026-01-01T12:00:00+05:30").at

        assert type(bare.tzinfo) is datetime.timezone
        assert bare == factory
        assert bare == datetime.datetime(2026, 1, 1, 6, 30, tzinfo=datetime.UTC)
        assert bare.utcoffset() == datetime.timedelta(0)

    @pytest.mark.no_test_domain
    def test_bare_str_sanitizes_under_the_domain_default(self):
        domain = Domain(
            name="BareSanitize", config={"field_defaults": {"sanitize": True}}
        )
        try:
            domain.register(Note)
            domain.init(traverse=False)

            with domain.domain_context():
                note = Note(content="an <script>evil()</script> example")
            assert note.content == "an &lt;script&gt;evil()&lt;/script&gt; example"
        finally:
            domain.close()

    def test_bare_str_has_no_max_length_unlike_the_factory(self, test_domain):
        test_domain.register(BareNameHolder)
        test_domain.register(FactoryNameHolder)
        test_domain.init(traverse=False)

        assert _meta(BareNameHolder)["name"].max_length is None
        assert BareNameHolder(name="x" * 300).name == "x" * 300
        with pytest.raises(ValidationError) as exc_info:
            FactoryNameHolder(name="x" * 300)
        assert "name" in _errors(exc_info)


class CustomerWithEllipsisName(Aggregate):
    name: str = ...


class TestEllipsisDefault:
    def test_ellipsis_declares_a_required_field(self, test_domain):
        test_domain.register(CustomerWithEllipsisName)
        test_domain.init(traverse=False)

        assert "name" not in vars(CustomerWithEllipsisName)
        with pytest.raises(ValidationError) as exc_info:
            CustomerWithEllipsisName()
        assert _errors(exc_info)["name"] == ["is required"]
        with pytest.raises(ValidationError):
            CustomerWithEllipsisName(name="")
        assert _ir_fields(test_domain, CustomerWithEllipsisName)["name"] == {
            "kind": "standard",
            "min_length": 1,
            "required": True,
            "type": "String",
        }


class AccountWithFactEvents(Aggregate, fact_events=True):
    code: Annotated[str, Field(max_length=10)]


class AccountWithTagsAndFactEvents(Aggregate, fact_events=True):
    tags: list[str] = field(default_factory=list)


class OrderWithShortSkuItems(Aggregate):
    items = HasMany("ShortSkuLineItem")


class ShortSkuLineItem(Entity, part_of=OrderWithShortSkuItems):
    sku = String(max_length=5)


class TestGeneratedElements:
    def test_fact_event_keeps_the_source_annotation(self, test_domain):
        test_domain.register(AccountWithFactEvents)

        test_domain.init(traverse=False)

        test_domain.repository_for(AccountWithFactEvents).add(
            AccountWithFactEvents(code="")
        )

        fact_event_cls = AccountWithFactEvents._fact_event_cls
        assert "code" not in getattr(fact_event_cls, "__protean_field_meta__", {})
        assert fact_event_cls(id="1", code="").code == ""

    @pytest.mark.no_test_domain
    def test_fact_event_with_an_outbox_takes_a_list_factory(self):
        domain = Domain(name="Outbox")
        domain.config["enable_outbox"] = True
        domain.config["server"]["default_subscription_type"] = "stream"
        try:
            domain.register(AccountWithTagsAndFactEvents)

            with domain.domain_context():
                domain.init(traverse=False)

                first = AccountWithTagsAndFactEvents()
                second = AccountWithTagsAndFactEvents()
                first.tags.append("vip")

                assert second.tags == []
                fact_event_cls = AccountWithTagsAndFactEvents._fact_event_cls
                assert fact_event_cls(id="1").tags == []
        finally:
            domain.close()

    def test_value_object_from_entity_keeps_the_source_annotation(self, test_domain):
        test_domain.register(OrderWithShortSkuItems)
        test_domain.register(ShortSkuLineItem)
        test_domain.init(traverse=False)

        projected = value_object_from_entity(ShortSkuLineItem)

        assert "sku" not in getattr(projected, "__protean_field_meta__", {})
        assert projected(sku="").sku == ""


class TestEachType:
    @pytest.mark.parametrize(
        "annotation, value",
        [
            (str, "Ann"),
            (int, 3),
            (float, 1.5),
            (bool, True),
            (decimal.Decimal, decimal.Decimal("1.50")),
            (datetime.date, datetime.date(2026, 1, 1)),
            (
                datetime.datetime,
                datetime.datetime(2026, 1, 1, 12, 0, tzinfo=datetime.UTC),
            ),
            (list[int], [1, 2]),
            (dict[str, int], {"a": 1}),
        ],
    )
    def test_each_type_builds_a_required_spec(self, test_domain, annotation, value):
        class Holder(Aggregate):
            __annotations__ = {"value": annotation}

        test_domain.register(Holder)
        test_domain.init(traverse=False)

        assert _meta(Holder)["value"].required is True
        assert Holder(value=value).value == value
        with pytest.raises(ValidationError):
            Holder()

    @pytest.mark.parametrize(
        "annotation",
        [
            str,
            int,
            float,
            bool,
            decimal.Decimal,
            datetime.date,
            datetime.datetime,
            list[int],
            dict[str, int],
        ],
    )
    def test_each_type_with_none_accepts_none(self, test_domain, annotation):
        class Holder(Aggregate):
            __annotations__ = {"value": annotation | None}
            value = None

        test_domain.register(Holder)
        test_domain.init(traverse=False)

        assert _meta(Holder)["value"].required is False
        assert Holder().value is None
        assert Holder(value=None).value is None


class Order(Aggregate):
    items = HasMany("LineItem")


class LineItem(Entity, part_of=Order):
    sku: str = field()
    quantity: int
    note: str | None = None


class Money(ValueObject):
    currency: str = field()
    amount: float
    rounding: int = 2


class Register(Command, part_of=CustomerWithBareName):
    name: str = field()
    count: int
    source: str = "web"


class Registered(Event, part_of=CustomerWithBareName):
    name: str = field()
    count: int
    source: str = "web"


class Summary(Projection):
    summary_id = Identifier(identifier=True)
    name: str = field()
    count: int
    visits: int = 0


class QueriedSummary(Projection):
    summary_id = Identifier(identifier=True)


class FindSummaries(Query, part_of=QueriedSummary):
    name: str = field()
    limit: int
    page: int = 1


class NamedOrder(Aggregate):
    name: str


class OrderPlaced(Event, part_of=NamedOrder):
    order_id = Identifier()


class OrderPM(ProcessManager, stream_categories=["test::order"]):
    order_id: str = field()
    count: int
    status: str = "new"

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id


class CustomerWithNameAndCount(Aggregate):
    name: str = field()
    count: int


class TestElementKinds:
    def test_entity(self, test_domain):
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.init(traverse=False)

        assert _types_and_required(LineItem, "sku", "quantity", "note") == {
            "sku": (str, True),
            "quantity": (int, True),
            "note": (str, False),
        }
        item = LineItem(sku="A1", quantity=2)
        assert (item.sku, item.quantity, item.note) == ("A1", 2, None)
        with pytest.raises(ValidationError):
            LineItem(sku="A1", quantity=True)

    def test_value_object(self):
        assert _types_and_required(Money, "currency", "amount", "rounding") == {
            "currency": (str, True),
            "amount": (float, True),
            "rounding": (int, False),
        }
        money = Money(currency="USD", amount=1.5)
        assert money.rounding == 2
        with pytest.raises(ValidationError):
            Money(currency="", amount=1.5)

    def test_command(self, test_domain):
        test_domain.register(CustomerWithBareName)
        test_domain.register(Register)
        test_domain.init(traverse=False)

        assert _types_and_required(Register, "name", "count", "source") == {
            "name": (str, True),
            "count": (int, True),
            "source": (str, False),
        }
        command = Register(name="Ann", count=1)
        assert command.source == "web"
        with pytest.raises(ValidationError):
            Register(name="Ann")

    def test_event(self, test_domain):
        test_domain.register(CustomerWithBareName)
        test_domain.register(Registered)
        test_domain.init(traverse=False)

        assert _types_and_required(Registered, "name", "count", "source") == {
            "name": (str, True),
            "count": (int, True),
            "source": (str, False),
        }
        event = Registered(name="Ann", count=1)
        assert event.source == "web"
        with pytest.raises(ValidationError):
            Registered(name="Ann", count=True)

    def test_projection(self, test_domain):
        test_domain.register(Summary)
        test_domain.init(traverse=False)

        assert _types_and_required(Summary, "name", "count", "visits") == {
            "name": (str, True),
            "count": (int, True),
            "visits": (int, False),
        }
        summary = Summary(summary_id="1", name="Ann", count=1)
        assert summary.visits == 0
        with pytest.raises(ValidationError):
            Summary(summary_id="1", name="Ann")

    def test_query(self, test_domain):
        test_domain.register(QueriedSummary)
        test_domain.register(FindSummaries)
        test_domain.init(traverse=False)

        assert _types_and_required(FindSummaries, "name", "limit", "page") == {
            "name": (str, True),
            "limit": (int, True),
            "page": (int, False),
        }
        query = FindSummaries(name="Ann", limit=10)
        assert query.page == 1
        with pytest.raises(ValidationError):
            FindSummaries(name="Ann")

    def test_process_manager(self, test_domain):
        test_domain.register(NamedOrder)
        test_domain.register(OrderPlaced)
        test_domain.register(OrderPM)
        test_domain.init(traverse=False)

        assert _types_and_required(OrderPM, "order_id", "count", "status") == {
            "order_id": (str, True),
            "count": (int, True),
            "status": (str, False),
        }
        manager = OrderPM(order_id="1", count=1)
        assert manager.status == "new"
        with pytest.raises(ValidationError):
            OrderPM(order_id="1", count=True)

    def test_aggregate_keeps_its_injected_id(self, test_domain):
        test_domain.register(CustomerWithNameAndCount)

        test_domain.init(traverse=False)

        assert _types_and_required(CustomerWithNameAndCount, "name", "count") == {
            "name": (str, True),
            "count": (int, True),
        }
        customer = CustomerWithNameAndCount(name="Ann", count=1)
        assert customer.id
        assert "id" in declared_fields(CustomerWithNameAndCount)
        with pytest.raises(ValidationError):
            CustomerWithNameAndCount(name="Ann", count=True)

    def test_process_manager_decorator(self, test_domain):
        test_domain.register(NamedOrder)
        test_domain.register(OrderPlaced)

        @test_domain.process_manager(stream_categories=["test::order"])
        class OrderPM:
            order_id: str = field()
            count: int
            status: str = "new"

            @handle(OrderPlaced, start=True, correlate="order_id")
            def on_placed(self, event: OrderPlaced) -> None:
                self.order_id = event.order_id

        test_domain.init(traverse=False)

        assert _types_and_required(OrderPM, "order_id", "count", "status") == {
            "order_id": (str, True),
            "count": (int, True),
            "status": (str, False),
        }
        manager = OrderPM(order_id="1", count=1)
        assert manager.status == "new"
        with pytest.raises(ValidationError):
            OrderPM(order_id="1", count=True)

    def test_aggregate_decorator_keeps_its_injected_id(self, test_domain):
        @test_domain.aggregate
        class Customer:
            name: str = field()
            count: int

        test_domain.init(traverse=False)

        assert _types_and_required(Customer, "name", "count") == {
            "name": (str, True),
            "count": (int, True),
        }
        customer = Customer(name="Ann", count=1)
        assert customer.id
        assert "id" in declared_fields(Customer)
        with pytest.raises(ValidationError):
            Customer(name="Ann", count=True)


class CustomerWithExcludedNames(Aggregate):
    name: str
    _cache: int = 0
    limit: ClassVar[int] = 5
    address: Address | None = None
    md: Annotated[dict, Field(default_factory=dict)]
    code: str = Field(max_length=10)


class CustomerWithBareId(Aggregate):
    id: str
    name: str


class TestExclusions:
    def test_names_that_build_no_spec(self, test_domain):
        test_domain.register(CustomerWithExcludedNames)
        test_domain.init(traverse=False)

        meta = _meta(CustomerWithExcludedNames)
        for name in ("_cache", "limit", "address", "md", "code"):
            assert name not in meta
        assert CustomerWithExcludedNames.limit == 5

        customer = CustomerWithExcludedNames(name="Ann", code="X")
        assert customer.md == {}
        with pytest.raises(ValidationError):
            CustomerWithExcludedNames(name="Ann", code="X" * 11)

    @pytest.mark.parametrize(
        "annotation",
        [Address, list[Address], dict[str, Address], Address | None],
    )
    def test_value_object_annotation_builds_no_spec(self, annotation):
        class Customer(Aggregate):
            __annotations__ = {"address": annotation}

        assert "address" not in getattr(Customer, "__protean_field_meta__", {})

    def test_bare_id_annotation_keeps_its_identity_behaviour(self):
        assert _meta(CustomerWithBareId)["id"].identifier is False
        assert id_field(CustomerWithBareId) is None
        with pytest.raises(ValidationError) as exc_info:
            CustomerWithBareId(name="Ann")
        assert _errors(exc_info)["id"] == ["is required"]


class Account(Aggregate):
    code: str


class TestFieldCallRefusals:
    def test_no_annotation(self):
        with pytest.raises(IncorrectUsageError) as exc_info:

            class Customer(Aggregate):
                name = field()

        assert "`name`" in str(exc_info.value)

    def test_value_object_annotation(self):
        with pytest.raises(IncorrectUsageError) as exc_info:

            class Customer(Aggregate):
                address: Address = field()

        message = str(exc_info.value)
        assert "`address`" in message
        assert "Address" in message

    def test_value_object_annotation_in_a_list(self):
        with pytest.raises(IncorrectUsageError, match="`addresses`"):

            class Customer(Aggregate):
                addresses: list[Address] = field(default_factory=list)

    def test_classvar_annotation(self):
        with pytest.raises(IncorrectUsageError, match="`limit`"):

            class Customer(Aggregate):
                limit: ClassVar[int] = field()

    def test_annotated_annotation(self):
        with pytest.raises(IncorrectUsageError, match="`code`"):

            class Customer(Aggregate):
                code: Annotated[str, Field(max_length=10)] = field()

    def test_underscore_name(self):
        with pytest.raises(IncorrectUsageError, match="`_cache`"):

            class Customer(Aggregate):
                _cache: int = field()

    @pytest.mark.parametrize(
        "annotation", [tuple[Address, ...], set[Address]], ids=["tuple", "set"]
    )
    def test_value_object_annotation_in_a_tuple_or_set(self, annotation):
        with pytest.raises(IncorrectUsageError, match="`addresses`"):

            class Customer(Aggregate):
                __annotations__ = {"addresses": annotation}
                addresses = field()

    def test_aggregate_annotation_names_an_aggregate(self):
        with pytest.raises(IncorrectUsageError, match="an aggregate"):

            class Customer(Aggregate):
                account: Account = field()

    def test_association_annotation(self):
        with pytest.raises(IncorrectUsageError, match="`items`"):

            class Order(Aggregate):
                items: HasMany("LineItem") = field()

    def test_default_factory_that_is_not_callable(self):
        with pytest.raises(IncorrectUsageError, match="default_factory"):
            field(default_factory=1)

    def test_none_default_on_an_annotation_without_none(self):
        with pytest.raises(IncorrectUsageError) as exc_info:

            class Customer(Aggregate):
                nickname: str = field(default=None)

        message = str(exc_info.value)
        assert "`nickname`" in message
        assert "str | None" in message

    def test_field_declaration_annotation(self):
        with pytest.raises(IncorrectUsageError, match="`email`"):

            class Customer(Aggregate):
                email: String(max_length=50) = field()

    @pytest.mark.parametrize(
        "base",
        [Command, Event, Query, ValueObject, Projection],
        ids=["command", "event", "query", "value_object", "projection"],
    )
    def test_value_object_field_annotation_on_each_kind(self, base):
        with pytest.raises(IncorrectUsageError, match="`address`"):

            class Element(base):
                address: ValueObjectField(Address) = field()

    @pytest.mark.parametrize(
        "base",
        [
            Command,
            Event,
            Query,
            ValueObject,
            Projection,
            ProcessManager,
        ],
        ids=["command", "event", "query", "value_object", "projection", "pm"],
    )
    def test_no_annotation_and_underscore_name_on_each_kind(self, base):
        with pytest.raises(IncorrectUsageError, match="`name`"):

            class Unannotated(base):
                name = field()

        with pytest.raises(IncorrectUsageError, match="`_cache`"):

            class Underscored(base):
                _cache: int = field()


class CustomerWithStatus(Aggregate):
    status: Status = field(default=Status.ACTIVE)


class TestStrEnum:
    def test_field_call_on_a_str_enum(self, test_domain):
        test_domain.register(CustomerWithStatus)
        test_domain.init(traverse=False)

        assert CustomerWithStatus().status == Status.ACTIVE
        assert CustomerWithStatus(status="INACTIVE").status == Status.INACTIVE
        with pytest.raises(ValidationError):
            CustomerWithStatus(status="UNKNOWN")


class CustomerWithMixedStyles(Aggregate):
    name: str = field()
    age = Integer()
    email: String(max_length=50)


class Reference(Aggregate):
    age = Integer()
    email: String(max_length=50)


class Parent(Aggregate):
    code = String(max_length=5)
    label = String(max_length=5)


class Child(Parent):
    code: int


class TestMixedAndInherited:
    def test_mixed_class_matches_each_style(self):
        meta = _meta(CustomerWithMixedStyles)
        assert {"name", "age", "email"} <= set(meta)
        assert repr(meta["age"]) == repr(_meta(Reference)["age"])
        assert repr(meta["email"]) == repr(_meta(Reference)["email"])

    def test_both_fieldspec_styles_still_warn(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")

            class Customer(Aggregate):
                name: String(max_length=10) = String(max_length=20)

        assert any("both assignment and annotation" in str(w.message) for w in caught)
        assert _meta(Customer)["name"].max_length == 20

    def test_conflict_warning_points_at_the_caller_of_resolve_fieldspecs(self):
        class Plain:
            name: String(max_length=10) = String(max_length=20)

        with pytest.warns(UserWarning, match="both assignment") as record:
            resolve_fieldspecs(Plain)

        assert record[0].filename == __file__

    def test_plain_annotation_with_an_assigned_spec_does_not_warn(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")

            class Customer(Aggregate):
                name: str = String(max_length=20)

        assert not [w for w in caught if "both assignment" in str(w.message)]
        assert _meta(Customer)["name"].max_length == 20

    def test_subclass_bare_annotation_replaces_the_parent_spec(self):
        assert _meta(Child)["code"].python_type is int
        assert _meta(Child)["label"].max_length == 5


class CustomerWithTags(Aggregate):
    tags: list[str] = field(default_factory=list)


class TestIR:
    def test_field_call_ir_entry(self, test_domain):
        test_domain.register(CustomerWithRequiredName)
        test_domain.init(traverse=False)

        assert _ir_fields(test_domain, CustomerWithRequiredName)["name"] == {
            "kind": "standard",
            "min_length": 1,
            "required": True,
            "type": "String",
        }

    @pytest.mark.parametrize(
        "annotation, factory",
        [
            (int, Integer),
            (float, Float),
            (bool, Boolean),
            (datetime.date, Date),
            (datetime.datetime, DateTime),
            (decimal.Decimal, DecimalField),
        ],
    )
    def test_field_call_ir_matches_the_factory(self, test_domain, annotation, factory):
        class ByField(Aggregate):
            __annotations__ = {"value": annotation}
            value = field()

        class ByFactory(Aggregate):
            value = factory(required=True)

        test_domain.register(ByField)
        test_domain.register(ByFactory)
        test_domain.init(traverse=False)

        assert (
            _ir_fields(test_domain, ByField)["value"]
            == _ir_fields(test_domain, ByFactory)["value"]
        )

    def test_default_factory_ir_entry(self, test_domain):
        test_domain.register(CustomerWithTags)
        test_domain.init(traverse=False)

        assert (
            _ir_fields(test_domain, CustomerWithTags)["tags"]["default"] == "<callable>"
        )

    def test_optional_none_default_has_no_ir_default(self, test_domain):
        test_domain.register(CustomerWithOptionalRemark)
        test_domain.init(traverse=False)

        assert (
            "default"
            not in _ir_fields(test_domain, CustomerWithOptionalRemark)["remark"]
        )


class TestDeferredAnnotations:
    def test_field_call_and_bare_annotation_resolve(self):
        meta = _meta(deferred.Customer)

        assert meta["name"].python_type is str
        assert meta["name"].required is True
        assert meta["count"].python_type is int
        assert meta["email"].max_length == 50
        assert meta["email"].required is True

    def test_class_declared_later_in_the_module_still_builds(self, test_domain):
        test_domain.register(deferred.Customer)
        test_domain.init(traverse=False)

        customer = deferred.Customer(
            name="Ann",
            count=1,
            email="ann@example.com",
            address=deferred.Address(street="Main"),
        )

        assert "address" not in _meta(deferred.Customer)
        assert customer.address.street == "Main"

    def test_field_call_on_an_unknown_name_fails(self):
        with pytest.raises(IncorrectUsageError, match="`owner`"):
            deferred.declare_a_field_of_an_unknown_type()

    def test_quoted_annotation_resolves_to_its_type(self):
        meta = _meta(deferred.Tally)

        assert meta["count"].python_type is int
        assert meta["total"].python_type is int
        with pytest.raises(ValidationError) as exc_info:
            deferred.Tally(count=True, total=True)
        assert set(_errors(exc_info)) == {"count", "total"}

    def test_name_in_the_class_body_resolves(self, test_domain):
        test_domain.register(deferred.Ticket)
        test_domain.init(traverse=False)

        ticket = deferred.Ticket(level="LOW")

        assert _meta(deferred.Ticket)["level"].python_type is deferred.Ticket.Level
        assert ticket.level is deferred.Ticket.Level.LOW

    def test_each_annotation_is_evaluated_once(self):
        deferred.evaluations.clear()

        deferred.declare_a_field_whose_annotation_counts_its_evaluations()

        assert deferred.evaluations == ["int"]

    def test_identifier_in_annotation_position(self):
        assert id_field(deferred.Account).field_name == "code"
        assert "id" not in declared_fields(deferred.Account)

    def test_identifier_in_annotation_position_after_registration(self, test_domain):
        test_domain.register(deferred.Ledger)

        assert id_field(deferred.Ledger).field_name == "code"
        assert "id" not in declared_fields(deferred.Ledger)

    def test_identifier_in_annotation_position_with_the_decorator(self, test_domain):
        ledger_cls = deferred.declare_an_identifier_with_the_decorator(test_domain)

        assert id_field(ledger_cls).field_name == "code"
        assert "id" not in declared_fields(ledger_cls)


class HolderWithIntList(Aggregate):
    tags: list[int]


class HolderWithBareList(Aggregate):
    values: typing.List = field(default_factory=list)  # noqa: UP006 - the bare typing.List is the case under test


class HolderWithDicts(Aggregate):
    names: dict[str, int]
    counts: dict[int, int]


class CustomerWithUnionCode(Aggregate):
    code: int | str


class CustomerWithBadges(Aggregate):
    badges: set[str] = field(default_factory=set)


class TestOtherTypes:
    def test_list_records_its_element_type(self):
        assert _meta(HolderWithIntList)["tags"].content_type is int

    def test_list_without_an_element_type(self, test_domain):
        test_domain.register(HolderWithBareList)
        test_domain.init(traverse=False)

        assert _meta(HolderWithBareList)["values"].content_type is None
        assert HolderWithBareList().values == []

    def test_list_plain_default_raises(self):
        with pytest.raises(IncorrectUsageError, match="default_factory"):

            class Holder(Aggregate):
                tags: list[int] = [1]

    def test_dict_with_keys_other_than_str_builds_no_spec(self):
        assert "names" in _meta(HolderWithDicts)
        assert "counts" not in _meta(HolderWithDicts)

    def test_bare_union_without_none_builds_no_spec(self, test_domain):
        test_domain.register(CustomerWithUnionCode)
        test_domain.init(traverse=False)

        assert "code" not in getattr(
            CustomerWithUnionCode, "__protean_field_meta__", {}
        )
        assert CustomerWithUnionCode(code="A1").code == "A1"

    def test_field_call_on_a_type_outside_the_factory_list(self, test_domain):
        test_domain.register(CustomerWithBadges)
        test_domain.init(traverse=False)

        first, second = CustomerWithBadges(), CustomerWithBadges()
        first.badges.add("gold")

        assert _meta(CustomerWithBadges)["badges"].python_type == set[str]
        assert second.badges == set()


class CustomerWithDefaultName(Aggregate):
    name: str = field(default="Ann")


class TestRepr:
    def test_value_default_shows_as_its_value(self):
        assert "default='Ann'" in repr(_meta(CustomerWithDefaultName)["name"])

    def test_callable_factory_default_shows_its_name(self):
        def next_number() -> int:
            return 1

        assert "default=next_number" in repr(Integer(default=next_number))
