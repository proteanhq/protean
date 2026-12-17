import datetime
import inspect
import typing
from enum import Enum

import pytest

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
)
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import field
from protean.fields.spec import FieldSpec


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


def now_utc() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


BASES = [
    Aggregate,
    Entity,
    ValueObject,
    Command,
    Event,
    Query,
    Projection,
    ProcessManager,
]


class TestInitParameter:
    def test_field_takes_init_defaulting_to_true(self):
        assert inspect.signature(field).parameters["init"].default is True

    def test_every_overload_takes_init_defaulting_to_true(self):
        overloads = typing.get_overloads(field)
        assert len(overloads) == 2
        for overload in overloads:
            assert inspect.signature(overload).parameters["init"].default is True

    def test_field_without_init_sets_no_init_option(self):
        assert "init" not in field().options

    def test_field_with_init_false_sets_the_option(self):
        assert field(init=False).options["init"] is False

    @pytest.mark.parametrize("value", [None, 0, ""])
    def test_a_falsy_value_other_than_false_sets_no_init_option(self, value):
        assert "init" not in field(init=value).options  # type: ignore[call-overload]

    def test_field_spec_init_defaults_to_true(self):
        assert FieldSpec(str).init is True


class TestInitFalseWithNoValue:
    @pytest.mark.parametrize("base", BASES, ids=lambda b: b.__name__)
    def test_class_creation_raises(self, base):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(base):
                status: OrderStatus = field(init=False)

        message = str(exc.value)
        assert "`status`" in message
        assert "`Order`" in message
        assert "`default_factory`" in message
        assert "`| None`" in message

    def test_a_bad_default_raises_the_default_error_first(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                status: OrderStatus = field(init=False)
                tags: list[str] = field(default=[])

        assert "init=False" not in str(exc.value)
        assert "default_factory=list" in str(exc.value)


class TestInitFalseWithAValue:
    @pytest.mark.parametrize("base", [Aggregate, ValueObject], ids=lambda b: b.__name__)
    def test_optional_and_factory_fields_start_empty(self, test_domain, base):
        class Order(base):
            note: str | None = field(init=False)
            tags: list[str] = field(default_factory=list, init=False)

        test_domain.register(Order)
        test_domain.init(traverse=False)

        order = Order()
        assert order.note is None
        assert order.tags == []

    def test_a_default_gives_the_instance_its_value(self, test_domain):
        class Order(Aggregate):
            status: OrderStatus = field(default=OrderStatus.DRAFT, init=False)

        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert Order().status == OrderStatus.DRAFT

    def test_an_event_takes_a_factory_field(self):
        class OrderPlaced(Event):
            placed_at: datetime.datetime = field(default_factory=now_utc, init=False)

        assert OrderPlaced.__protean_field_meta__["placed_at"].init is False


class TestInheritance:
    def test_a_subclass_inherits_the_flag(self):
        class Order(Aggregate):
            status: OrderStatus = field(default=OrderStatus.DRAFT, init=False)

        class SpecialOrder(Order):
            priority: int = 0

        subclass_meta = SpecialOrder.__protean_field_meta__
        assert subclass_meta is not Order.__protean_field_meta__
        assert "priority" in subclass_meta
        assert subclass_meta["status"].init is False


class TestInitTrueUnchanged:
    def test_a_field_with_no_default_stays_required(self, test_domain):
        class Order(Aggregate):
            status: OrderStatus = field()

        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert Order.__protean_field_meta__["status"].required is True
        with pytest.raises(ValidationError) as exc:
            Order()
        assert "status" in exc.value.messages

    def test_an_optional_field_with_no_default_stays_required(self, test_domain):
        class Order(Aggregate):
            note: str | None = field()

        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert Order.__protean_field_meta__["note"].required is True
        with pytest.raises(ValidationError) as exc:
            Order()
        assert "note" in exc.value.messages
