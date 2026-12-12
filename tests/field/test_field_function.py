"""A field declared by its annotation, bare or with ``field()``.

``name: str = field()`` and ``count: int`` build the same ``FieldSpec`` as the
matching factory, so they validate, default and reach the IR the same way.
"""

import datetime
import decimal
import enum
import warnings
from typing import Annotated, ClassVar

import pytest
from pydantic import Field

from protean import Domain
from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.entity import BaseEntity
from protean.core.event import BaseEvent
from protean.core.process_manager import BaseProcessManager
from protean.core.projection import BaseProjection
from protean.core.query import BaseQuery
from protean.core.value_object import BaseValueObject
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
from protean.fields.spec import FieldSpec
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from protean.utils.mixins import handle
from protean.utils.reflection import declared_fields, id_field

from . import deferred_annotation_elements as deferred


def _meta(cls) -> dict[str, FieldSpec]:
    return cls.__protean_field_meta__


def _errors(exc_info) -> dict:
    return exc_info.value.messages


def _ir_fields(test_domain, aggregate_cls) -> dict:
    ir = IRBuilder(test_domain).build()
    return ir["clusters"][fqn(aggregate_cls)]["aggregate"]["fields"]


class Address(BaseValueObject):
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


class TestRequiredAndOptional:
    def test_field_call_declares_a_required_field(self):
        class Customer(BaseAggregate):
            name: str = field()

        assert _meta(Customer)["name"].required is True
        with pytest.raises(ValidationError) as exc_info:
            Customer()
        assert _errors(exc_info)["name"] == ["is required"]

    def test_bare_annotation_declares_a_required_field(self):
        class Customer(BaseAggregate):
            count: int

        with pytest.raises(ValidationError) as exc_info:
            Customer()
        assert _errors(exc_info)["count"] == ["is required"]

    def test_plain_default_fills_a_missing_value(self):
        class Customer(BaseAggregate):
            loyalty: int = 0

        assert _meta(Customer)["loyalty"].default == 0
        assert Customer().loyalty == 0

    def test_field_default_fills_a_missing_value(self):
        class Customer(BaseAggregate):
            level: int = field(default=3)

        assert Customer().level == 3

    def test_optional_annotation_with_field_call_is_required_and_accepts_none(self):
        class Customer(BaseAggregate):
            notes: str | None = field()

        with pytest.raises(ValidationError) as exc_info:
            Customer()
        assert _errors(exc_info)["notes"] == ["is required"]
        assert Customer(notes=None).notes is None

    def test_optional_annotation_with_none_default_is_optional(self):
        class Customer(BaseAggregate):
            remark: str | None = None

        spec = _meta(Customer)["remark"]
        assert spec.required is False
        assert Customer().remark is None

    def test_plain_annotation_refuses_none(self):
        class Customer(BaseAggregate):
            name: str = field()

        with pytest.raises(ValidationError) as exc_info:
            Customer(name=None)
        assert "name" in _errors(exc_info)

    def test_default_factory_gives_each_instance_its_own_object(self):
        class Customer(BaseAggregate):
            tags: list[str] = field(default_factory=list)
            meta: dict[str, int] = field(default_factory=dict)

        first, second = Customer(), Customer()
        first.tags.append("vip")
        first.meta["visits"] = 1

        assert second.tags == []
        assert second.meta == {}

    def test_callable_default_in_field_is_a_value_and_never_called(self):
        calls = []

        def make_name() -> str:
            calls.append(1)
            return "Ann"

        class Customer(BaseAggregate):
            name: str = field(default=make_name)

        with pytest.raises(ValidationError) as exc_info:
            Customer()
        assert "name" in _errors(exc_info)
        assert calls == []

    def test_callable_default_in_a_factory_is_still_called(self):
        numbers = iter(range(10, 20))

        def next_number() -> int:
            return next(numbers)

        class Counter(BaseAggregate):
            value = Integer(default=next_number)

        assert Counter().value == 10
        assert Counter().value == 11


class TestValidationMatchesTheFactories:
    def test_bare_int_refuses_a_bool(self):
        class Customer(BaseAggregate):
            count: int

        with pytest.raises(ValidationError) as exc_info:
            Customer(count=True)
        assert "count" in _errors(exc_info)

    def test_bare_float_refuses_a_bool(self):
        class Customer(BaseAggregate):
            ratio: float

        with pytest.raises(ValidationError) as exc_info:
            Customer(ratio=True)
        assert "ratio" in _errors(exc_info)

    def test_required_str_refuses_an_empty_string(self):
        class Customer(BaseAggregate):
            name: str = field()

        with pytest.raises(ValidationError) as exc_info:
            Customer(name="")
        assert "name" in _errors(exc_info)

    def test_bare_datetime_gets_a_stdlib_time_zone_like_the_factory(self):
        class Bare(BaseAggregate):
            at: datetime.datetime

        class Factory(BaseAggregate):
            at = DateTime(required=True)

        bare = Bare(at="2026-01-01T12:00:00+05:30").at
        factory = Factory(at="2026-01-01T12:00:00+05:30").at

        assert type(bare.tzinfo) is datetime.timezone
        assert bare == factory
        assert bare.utcoffset() == datetime.timedelta(hours=5, minutes=30)

    @pytest.mark.no_test_domain
    def test_bare_str_sanitizes_under_the_domain_default(self):
        class Note(BaseValueObject):
            content: str

        domain = Domain(
            name="BareSanitize", config={"field_defaults": {"sanitize": True}}
        )
        domain.register(Note)
        domain.init(traverse=False)

        with domain.domain_context():
            note = Note(content="an <script>evil()</script> example")
        assert note.content == "an &lt;script&gt;evil()&lt;/script&gt; example"

    def test_bare_str_has_no_max_length_unlike_the_factory(self):
        class Bare(BaseAggregate):
            name: str

        class Factory(BaseAggregate):
            name: String(required=True)

        assert _meta(Bare)["name"].max_length is None
        assert Bare(name="x" * 300).name == "x" * 300
        with pytest.raises(ValidationError) as exc_info:
            Factory(name="x" * 300)
        assert "name" in _errors(exc_info)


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
            (datetime.datetime, datetime.datetime(2026, 1, 1, 12, 0)),
            (list[int], [1, 2]),
            (dict[str, int], {"a": 1}),
        ],
    )
    def test_each_type_builds_a_required_spec(self, annotation, value):
        class Holder(BaseAggregate):
            __annotations__ = {"value": annotation}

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
    def test_each_type_with_none_accepts_none(self, annotation):
        class Holder(BaseAggregate):
            __annotations__ = {"value": annotation | None}
            value = None

        assert _meta(Holder)["value"].required is False
        assert Holder().value is None
        assert Holder(value=None).value is None


class TestElementKinds:
    def test_entity(self, test_domain):
        class Order(BaseAggregate):
            items = HasMany("LineItem")

        class LineItem(BaseEntity):
            sku: str = field()
            quantity: int
            note: str | None = None

        test_domain.register(Order)
        test_domain.register(LineItem, part_of=Order)
        test_domain.init(traverse=False)

        assert {"sku", "quantity", "note"} <= set(_meta(LineItem))
        item = LineItem(sku="A1", quantity=2)
        assert (item.sku, item.quantity, item.note) == ("A1", 2, None)
        with pytest.raises(ValidationError):
            LineItem(sku="A1", quantity=True)

    def test_value_object(self):
        class Money(BaseValueObject):
            currency: str = field()
            amount: float
            rounding: int = 2

        money = Money(currency="USD", amount=1.5)
        assert money.rounding == 2
        with pytest.raises(ValidationError):
            Money(currency="", amount=1.5)

    def test_command(self, test_domain):
        class Customer(BaseAggregate):
            name: str

        class Register(BaseCommand):
            name: str = field()
            count: int
            source: str = "web"

        test_domain.register(Customer)
        test_domain.register(Register, part_of=Customer)
        test_domain.init(traverse=False)

        command = Register(name="Ann", count=1)
        assert command.source == "web"
        with pytest.raises(ValidationError):
            Register(name="Ann")

    def test_event(self, test_domain):
        class Customer(BaseAggregate):
            name: str

        class Registered(BaseEvent):
            name: str = field()
            count: int
            source: str = "web"

        test_domain.register(Customer)
        test_domain.register(Registered, part_of=Customer)
        test_domain.init(traverse=False)

        event = Registered(name="Ann", count=1)
        assert event.source == "web"
        with pytest.raises(ValidationError):
            Registered(name="Ann", count=True)

    def test_projection(self, test_domain):
        class Summary(BaseProjection):
            summary_id = Identifier(identifier=True)
            name: str = field()
            count: int
            visits: int = 0

        test_domain.register(Summary)
        test_domain.init(traverse=False)

        summary = Summary(summary_id="1", name="Ann", count=1)
        assert summary.visits == 0
        with pytest.raises(ValidationError):
            Summary(summary_id="1", name="Ann")

    def test_query(self, test_domain):
        class Summary(BaseProjection):
            summary_id = Identifier(identifier=True)

        class FindSummaries(BaseQuery):
            name: str = field()
            limit: int
            page: int = 1

        test_domain.register(Summary)
        test_domain.register(FindSummaries, part_of=Summary)
        test_domain.init(traverse=False)

        query = FindSummaries(name="Ann", limit=10)
        assert query.page == 1
        with pytest.raises(ValidationError):
            FindSummaries(name="Ann")

    def test_process_manager_base_class(self, test_domain):
        class Order(BaseAggregate):
            name: str

        class OrderPlaced(BaseEvent):
            order_id = Identifier()

        class OrderPM(BaseProcessManager):
            order_id: str = field()
            count: int
            status: str = "new"

            @handle(OrderPlaced, start=True, correlate="order_id")
            def on_placed(self, event: OrderPlaced) -> None:
                self.order_id = event.order_id

        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.register(OrderPM, stream_categories=["test::order"])
        test_domain.init(traverse=False)

        assert {"order_id", "count", "status"} <= set(_meta(OrderPM))
        manager = OrderPM(order_id="1", count=1)
        assert manager.status == "new"
        with pytest.raises(ValidationError):
            OrderPM(order_id="1", count=True)

    def test_process_manager_decorator(self, test_domain):
        class Order(BaseAggregate):
            name: str

        class OrderPlaced(BaseEvent):
            order_id = Identifier()

        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)

        @test_domain.process_manager(stream_categories=["test::order"])
        class OrderPM:
            order_id: str = field()
            count: int
            status: str = "new"

            @handle(OrderPlaced, start=True, correlate="order_id")
            def on_placed(self, event: OrderPlaced) -> None:
                self.order_id = event.order_id

        test_domain.init(traverse=False)

        assert {"order_id", "count", "status"} <= set(_meta(OrderPM))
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

        customer = Customer(name="Ann", count=1)
        assert customer.id
        assert "id" in declared_fields(Customer)
        with pytest.raises(ValidationError):
            Customer(name="Ann", count=True)


class TestExclusions:
    def test_names_that_build_no_spec(self):
        class Customer(BaseAggregate):
            name: str
            _cache: int = 0
            limit: ClassVar[int] = 5
            address: Address | None = None
            md: Annotated[dict, Field(default_factory=dict)]
            code: str = Field(max_length=10)

        meta = _meta(Customer)
        for name in ("_cache", "limit", "address", "md", "code"):
            assert name not in meta
        assert Customer.limit == 5

        customer = Customer(name="Ann", code="X")
        assert customer.md == {}
        with pytest.raises(ValidationError):
            Customer(name="Ann", code="X" * 11)

    @pytest.mark.parametrize(
        "annotation",
        [Address, list[Address], dict[str, Address], Address | None],
    )
    def test_value_object_annotation_builds_no_spec(self, annotation):
        class Customer(BaseAggregate):
            __annotations__ = {"address": annotation}

        assert "address" not in getattr(Customer, "__protean_field_meta__", {})

    def test_bare_id_annotation_keeps_its_identity_behaviour(self):
        class Customer(BaseAggregate):
            id: str
            name: str

        assert _meta(Customer)["id"].identifier is False
        assert id_field(Customer) is None
        with pytest.raises(ValidationError) as exc_info:
            Customer(name="Ann")
        assert _errors(exc_info)["id"] == ["is required"]


class TestFieldCallRefusals:
    def test_no_annotation(self):
        with pytest.raises(IncorrectUsageError) as exc_info:

            class Customer(BaseAggregate):
                name = field()

        assert "`name`" in str(exc_info.value)

    def test_value_object_annotation(self):
        with pytest.raises(IncorrectUsageError) as exc_info:

            class Customer(BaseAggregate):
                address: Address = field()

        message = str(exc_info.value)
        assert "`address`" in message
        assert "Address" in message

    def test_value_object_annotation_in_a_list(self):
        with pytest.raises(IncorrectUsageError, match="`addresses`"):

            class Customer(BaseAggregate):
                addresses: list[Address] = field(default_factory=list)

    def test_classvar_annotation(self):
        with pytest.raises(IncorrectUsageError, match="`limit`"):

            class Customer(BaseAggregate):
                limit: ClassVar[int] = field()

    def test_annotated_annotation(self):
        with pytest.raises(IncorrectUsageError, match="`code`"):

            class Customer(BaseAggregate):
                code: Annotated[str, Field(max_length=10)] = field()

    def test_underscore_name(self):
        with pytest.raises(IncorrectUsageError, match="`_cache`"):

            class Customer(BaseAggregate):
                _cache: int = field()

    def test_field_declaration_annotation(self):
        with pytest.raises(IncorrectUsageError, match="`email`"):

            class Customer(BaseAggregate):
                email: String(max_length=50) = field()


class TestStrEnum:
    def test_field_call_on_a_str_enum(self):
        class Customer(BaseAggregate):
            status: Status = field(default=Status.ACTIVE)

        assert Customer().status == Status.ACTIVE
        assert Customer(status="INACTIVE").status == Status.INACTIVE
        with pytest.raises(ValidationError):
            Customer(status="UNKNOWN")


class TestMixedAndInherited:
    def test_mixed_class_matches_each_style(self):
        class Customer(BaseAggregate):
            name: str = field()
            age = Integer()
            email: String(max_length=50)

        class Reference(BaseAggregate):
            age = Integer()
            email: String(max_length=50)

        meta = _meta(Customer)
        assert {"name", "age", "email"} <= set(meta)
        assert repr(meta["age"]) == repr(_meta(Reference)["age"])
        assert repr(meta["email"]) == repr(_meta(Reference)["email"])

    def test_both_fieldspec_styles_still_warn(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")

            class Customer(BaseAggregate):
                name: String(max_length=10) = String(max_length=20)

        assert any("both assignment and annotation" in str(w.message) for w in caught)
        assert _meta(Customer)["name"].max_length == 20

    def test_plain_annotation_with_an_assigned_spec_does_not_warn(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")

            class Customer(BaseAggregate):
                name: str = String(max_length=20)

        assert not [w for w in caught if "both assignment" in str(w.message)]
        assert _meta(Customer)["name"].max_length == 20

    def test_subclass_bare_annotation_replaces_the_parent_spec(self):
        class Parent(BaseAggregate):
            code = String(max_length=5)
            label = String(max_length=5)

        class Child(Parent):
            code: int

        assert _meta(Child)["code"].python_type is int
        assert _meta(Child)["label"].max_length == 5


class TestIR:
    def test_field_call_ir_entry(self, test_domain):
        class Customer(BaseAggregate):
            name: str = field()

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert _ir_fields(test_domain, Customer)["name"] == {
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
        class ByField(BaseAggregate):
            __annotations__ = {"value": annotation}
            value = field()

        class ByFactory(BaseAggregate):
            value = factory(required=True)

        test_domain.register(ByField)
        test_domain.register(ByFactory)
        test_domain.init(traverse=False)

        assert (
            _ir_fields(test_domain, ByField)["value"]
            == _ir_fields(test_domain, ByFactory)["value"]
        )

    def test_default_factory_ir_entry(self, test_domain):
        class Customer(BaseAggregate):
            tags: list[str] = field(default_factory=list)

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert _ir_fields(test_domain, Customer)["tags"]["default"] == "<callable>"

    def test_optional_none_default_has_no_ir_default(self, test_domain):
        class Customer(BaseAggregate):
            remark: str | None = None

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert "default" not in _ir_fields(test_domain, Customer)["remark"]


class TestDeferredAnnotations:
    def test_field_call_and_bare_annotation_resolve(self):
        meta = _meta(deferred.Customer)

        assert meta["name"].python_type is str
        assert meta["name"].required is True
        assert meta["count"].python_type is int
        assert meta["email"].max_length == 50
        assert meta["email"].required is True

    def test_class_declared_later_in_the_module_still_builds(self):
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


class TestOtherTypes:
    def test_bare_union_without_none_builds_no_spec(self):
        class Customer(BaseAggregate):
            code: int | str

        assert "code" not in getattr(Customer, "__protean_field_meta__", {})
        assert Customer(code="A1").code == "A1"

    def test_field_call_on_a_type_outside_the_factory_list(self):
        class Customer(BaseAggregate):
            badges: set[str] = field(default_factory=set)

        first, second = Customer(), Customer()
        first.badges.add("gold")

        assert _meta(Customer)["badges"].python_type == set[str]
        assert second.badges == set()


class TestRepr:
    def test_callable_value_default_shows_as_its_value(self):
        def make_name() -> str:
            return "Ann"

        class Customer(BaseAggregate):
            name: str = field(default=make_name)

        assert f"default={make_name!r}" in repr(_meta(Customer)["name"])

    def test_callable_factory_default_shows_its_name(self):
        def next_number() -> int:
            return 1

        assert "default=next_number" in repr(Integer(default=next_number))
