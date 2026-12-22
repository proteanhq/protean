import itertools
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Optional
from uuid import UUID

import pytest

from protean import Aggregate, Command, Entity, Event, Projection, ValueObject
from protean.exceptions import (
    IncorrectUsageError,
    InvalidOperationError,
    ValidationError,
)
from protean.fields import Float, HasMany, Identifier, String, auto, field
from protean.fields import ValueObject as ValueObjectField
from protean.fields.spec import FieldSpec
from protean.utils.reflection import _FIELDS, id_field


class AggregateWithId(Aggregate):
    id = Identifier(identifier=True)
    name = String()


class AggregateWithCustomId(Aggregate):
    custom_id = Identifier(identifier=True)
    name = String()


class TestIdentifierFieldSpec:
    def test_identifier_returns_fieldspec(self):
        identifier = Identifier()
        assert isinstance(identifier, FieldSpec)
        assert identifier.field_kind == "identifier"
        assert identifier.python_type is str

    def test_identifier_with_identifier_flag(self):
        identifier = Identifier(identifier=True)
        assert identifier.identifier is True


class TestIdentifierBehaviorThroughAggregates:
    def test_string_identifier_in_aggregate(self, test_domain):
        test_domain.register(AggregateWithId)

        aggregate = AggregateWithId(id="test-42", name="test")
        assert aggregate.id == "test-42"
        assert isinstance(aggregate.id, str)

    def test_identifier_in_to_dict(self, test_domain):
        test_domain.register(AggregateWithId)

        aggregate = AggregateWithId(id="test-42", name="test")
        result = aggregate.to_dict()
        assert result["id"] == "test-42"


class TestIdentifierImmutability:
    def test_cannot_change_identifier_once_set(self, test_domain):
        test_domain.register(AggregateWithId)

        aggregate = AggregateWithId(id="test-id", name="test")

        with pytest.raises(InvalidOperationError) as exc:
            aggregate.id = "new-id"

        assert "Identifiers cannot be changed once set" in str(exc.value)

    def test_can_set_identifier_to_same_value(self, test_domain):
        test_domain.register(AggregateWithId)

        aggregate = AggregateWithId(id="test-id", name="test")

        aggregate.id = "test-id"
        assert aggregate.id == "test-id"

    def test_can_set_identifier_if_none(self, test_domain):
        """Test that identifier can be set if it's None - covers early return in __set__."""
        test_domain.register(AggregateWithCustomId)

        aggregate = AggregateWithCustomId(custom_id="test-id", name="test")

        aggregate.custom_id = "test-id"
        assert aggregate.custom_id == "test-id"


class TestLegalIdentifierAnnotations:
    @pytest.mark.parametrize(
        ("annotation", "options", "value"),
        [
            (str, {"max_length": 10}, "A-1"),
            (int, {}, 42),
            (UUID, {}, UUID("6e8bc430-9c3a-11d9-9669-0800200c9a66")),
        ],
    )
    def test_a_given_value_builds(self, test_domain, annotation, options, value):
        class Order(Aggregate):
            order_id: annotation = field(identifier=True, **options)

        test_domain.register(Order)

        assert Order(order_id=value).order_id == value
        assert id_field(Order).field_name == "order_id"
        assert "id" not in getattr(Order, _FIELDS)

    @pytest.mark.parametrize(
        ("annotation", "options"),
        [(str, {"max_length": 10}), (int, {}), (UUID, {})],
    )
    def test_a_missing_value_raises_naming_the_field(
        self, test_domain, annotation, options
    ):
        class Order(Aggregate):
            order_id: annotation = field(identifier=True, **options)

        test_domain.register(Order)

        with pytest.raises(ValidationError) as exc:
            Order()

        assert exc.value.messages == {"order_id": ["is required"]}

    def test_a_default_factory_gives_each_object_a_new_identity(self, test_domain):
        counter = itertools.count(1)

        def next_order_id() -> str:
            return f"A-{next(counter)}"

        class Order(Aggregate):
            order_id: str = field(
                identifier=True, default_factory=next_order_id, max_length=50
            )

        test_domain.register(Order)

        assert Order().order_id == "A-1"
        assert Order().order_id == "A-2"
        assert Order(order_id="X-9").order_id == "X-9"


type ShortCode = Annotated[str, field(max_length=8)]


class Address(ValueObject):
    street: str


class Color(StrEnum):
    RED = "red"


class Code(str):
    pass


class TestRefusedIdentifierAnnotations:
    @pytest.mark.parametrize(
        ("annotation", "shown"),
        [
            (float, "float"),
            (bool, "bool"),
            (Decimal, "Decimal"),
            (datetime, "datetime"),
            (Color, "Color"),
            (Address, "Address"),
        ],
    )
    @pytest.mark.parametrize("base", [Aggregate, Entity])
    def test_a_type_other_than_str_int_or_uuid_raises(self, base, annotation, shown):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(base):
                ref: annotation = field(identifier=True)

        message = str(exc.value)
        assert message == (
            f"Field `Order.ref` is the identifier, and its annotation is "
            f"`{shown}`. An identifier is annotated `str`, `int` or `uuid.UUID`."
        )
        assert "Multiple identifier fields" not in message

    def test_a_decorator_registered_aggregate_with_a_decimal_identifier_raises(
        self, test_domain
    ):
        with pytest.raises(IncorrectUsageError) as exc:

            @test_domain.aggregate
            class Order:
                ref: Decimal = field(identifier=True)

        assert str(exc.value) == (
            "Field `Order.ref` is the identifier, and its annotation is "
            "`Decimal`. An identifier is annotated `str`, `int` or `uuid.UUID`."
        )

    def test_a_str_subclass_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                ref: Code = field(identifier=True)

        assert "is annotated `Code`, which is not a legal field type" in str(exc.value)

    def test_an_auto_identifier_on_float_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                code: float = auto(identifier=True)

        assert str(exc.value) == (
            "Field `Order.code` is the identifier, and its annotation is "
            "`float`. An identifier is annotated `str`, `int` or `uuid.UUID`."
        )

    def test_an_optional_float_raises_the_type_error(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                ref: float | None = field(identifier=True)

        assert str(exc.value) == (
            "Field `Order.ref` is the identifier, and its annotation is "
            "`float | None`. An identifier is annotated `str`, `int` or "
            "`uuid.UUID`."
        )

    @pytest.mark.parametrize(
        "annotation",
        [str | None, Optional[str]],  # noqa: UP045 - the old spelling is the case under test
    )
    def test_an_optional_annotation_raises(self, annotation):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                ref: annotation = field(identifier=True)

        assert str(exc.value) == (
            "Field `Order.ref` is the identifier, and its annotation "
            "`str | None` accepts `None`. An identifier cannot be optional. "
            "Annotate it as `str`."
        )

    @pytest.mark.parametrize("default", ["x", None])
    def test_a_default_raises_naming_default_factory(self, default):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                ref: str = field(identifier=True, default=default, max_length=50)

        assert str(exc.value) == (
            "Field `Order.ref` is the identifier, and it has a `default`. "
            "A default gives every object the same identity. Remove the "
            "`default`, or pass a function that returns a new identity as "
            "`default_factory`."
        )

    def test_a_type_alias_of_str_builds(self, test_domain):
        class Order(Aggregate):
            ref: ShortCode = field(identifier=True)

        test_domain.register(Order)

        assert id_field(Order).field_name == "ref"
        assert Order(ref="abc").ref == "abc"
        with pytest.raises(ValidationError):
            Order(ref="abcdefghi")


class TestMissingIdentifierValue:
    def test_an_entity_raises_naming_the_field(self, test_domain):
        class Line(Entity):
            line_id: str = field(identifier=True, max_length=50)

        class Basket(Aggregate):
            lines = HasMany(Line)

        test_domain.register(Basket)
        test_domain.register(Line, part_of=Basket)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Line()

        assert exc.value.messages == {"line_id": ["is required"]}

    def test_a_projection_raises_naming_the_field(self, test_domain):
        class Summary(Projection):
            ref: str = field(identifier=True, max_length=50)

        test_domain.register(Summary)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Summary()

        assert exc.value.messages == {"ref": ["is required"]}

    @pytest.mark.parametrize("base", [Command, Event])
    def test_a_message_raises_naming_the_field(self, test_domain, base):
        class Order(Aggregate):
            name: str

        class CancelOrder(base):
            order_id: str = field(identifier=True, max_length=50)

        test_domain.register(Order)
        test_domain.register(CancelOrder, part_of=Order)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            CancelOrder()

        assert exc.value.messages == {"order_id": ["is required"]}
        assert CancelOrder(order_id="A-1").order_id == "A-1"


class TestValueObjectWithNoIdentifier:
    def test_an_aggregate_gets_the_added_id_and_holds_the_value_object(
        self, test_domain
    ):
        class Site(Aggregate):
            address = ValueObjectField(Address)

        test_domain.register(Site)
        test_domain.init(traverse=False)

        site = Site(address=Address(street="1 Main St"))

        assert id_field(Site).field_name == "id"
        assert site.address == Address(street="1 Main St")


class TestOldFactoryForms:
    def test_a_float_identifier_builds(self, test_domain):
        """``Float(identifier=True)`` builds with a given value, as on ``main``.

        On ``main`` and here, building it with no value raises "is required".
        """

        class Reading(Aggregate):
            ref = Float(identifier=True)

        test_domain.register(Reading)

        assert Reading(ref=1.5).ref == 1.5

    def test_a_string_identifier_with_a_default_gives_every_object_the_default(
        self, test_domain
    ):
        class Singleton(Aggregate):
            ref = String(identifier=True, default="x")

        test_domain.register(Singleton)

        assert [Singleton().ref, Singleton().ref] == ["x", "x"]

    def test_a_command_identifier_gets_a_generated_value(self, test_domain):
        class Order(Aggregate):
            name: str

        class PlaceOrder(Command):
            order_id = Identifier(identifier=True)

        test_domain.register(Order)
        test_domain.register(PlaceOrder, part_of=Order)
        test_domain.init(traverse=False)

        assert PlaceOrder().order_id
