"""A ``Dict`` or ``List`` of value objects named by a string resolves at init.

The value object is registered after the class that holds the field.
"""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.core.value_object import BaseValueObject
from protean.exceptions import ConfigurationError
from protean.fields import Dict, HasMany, List, String, ValueObject
from protean.utils.reflection import fields


# Each factory declares ``Rate`` after the holder, in the same scope, so the
# name is unknown when the holder's class is built. A module-level ``Rate``
# would let Pydantic resolve the string on its own.
def _order_cls(target="Rate"):
    class Order(BaseAggregate):
        rates = Dict(value_type=ValueObject(target))
        history = List(content_type=ValueObject(target))

    class Rate(BaseValueObject):
        amount = String()

    return Order, Rate


def _holder_vo_cls():
    class Holder(BaseValueObject):
        by_key = Dict(value_type=ValueObject("Rate"))
        items = List(content_type=ValueObject("Rate"))

    class Rate(BaseValueObject):
        amount = String()

    return Holder, Rate


class TestAggregateHolder:
    def test_dict_content_type_is_the_class(self, test_domain):
        Order, Rate = _order_cls()
        test_domain.register(Order)
        test_domain.register(Rate, part_of=Order)
        test_domain.init(traverse=False)

        assert fields(Order)["rates"].content_type is Rate

    def test_list_content_type_is_the_class(self, test_domain):
        Order, Rate = _order_cls()
        test_domain.register(Order)
        test_domain.register(Rate, part_of=Order)
        test_domain.init(traverse=False)

        assert fields(Order)["history"].content_type is Rate

    def test_instance_holds_value_objects_and_serializes(self, test_domain):
        Order, Rate = _order_cls()
        test_domain.register(Order)
        test_domain.register(Rate, part_of=Order)
        test_domain.init(traverse=False)

        order = Order(rates={"usd": {"amount": "1"}}, history=[{"amount": "2"}])

        assert order.rates == {"usd": Rate(amount="1")}
        assert order.history == [Rate(amount="2")]
        data = order.to_dict()
        assert data["rates"] == {"usd": {"amount": "1"}}
        assert data["history"] == [{"amount": "2"}]


class TestValueObjectHolder:
    def test_dict_content_type_is_the_class(self, test_domain):
        Holder, Rate = _holder_vo_cls()
        test_domain.register(Holder)
        test_domain.register(Rate)
        test_domain.init(traverse=False)

        assert fields(Holder)["by_key"].content_type is Rate

    def test_list_content_type_is_the_class(self, test_domain):
        Holder, Rate = _holder_vo_cls()
        test_domain.register(Holder)
        test_domain.register(Rate)
        test_domain.init(traverse=False)

        assert fields(Holder)["items"].content_type is Rate

    def test_instance_holds_value_objects(self, test_domain):
        Holder, Rate = _holder_vo_cls()
        test_domain.register(Holder)
        test_domain.register(Rate)
        test_domain.init(traverse=False)

        holder = Holder(by_key={"a": {"amount": "1"}}, items=[{"amount": "2"}])

        assert holder.by_key == {"a": Rate(amount="1")}
        assert holder.items == [Rate(amount="2")]


class TestEntityHolder:
    def test_dict_content_type_is_the_class(self, test_domain):
        class Line(BaseEntity):
            rates = Dict(value_type=ValueObject("Rate"))

        class Rate(BaseValueObject):
            amount = String()

        class Cart(BaseAggregate):
            lines = HasMany(Line)

        test_domain.register(Cart)
        test_domain.register(Line, part_of=Cart)
        test_domain.register(Rate, part_of=Cart)
        test_domain.init(traverse=False)

        assert fields(Line)["rates"].content_type is Rate
        line = Line(rates={"a": {"amount": "1"}})
        assert line.rates == {"a": Rate(amount="1")}


class TestOwnerWithTwoStrings:
    def test_each_field_gets_its_class(self, test_domain):
        class Order(BaseAggregate):
            rates = Dict(value_type=ValueObject("Rate"))
            fees = List(content_type=ValueObject("Fee"))

        class Rate(BaseValueObject):
            amount = String()

        class Fee(BaseValueObject):
            amount = String()

        test_domain.register(Order)
        test_domain.register(Rate)
        test_domain.register(Fee)
        test_domain.init(traverse=False)

        assert fields(Order)["rates"].content_type is Rate
        assert fields(Order)["fees"].content_type is Fee
        order = Order(rates={"a": {"amount": "1"}}, fees=[{"amount": "2"}])
        assert order.rates == {"a": Rate(amount="1")}
        assert order.fees == [Fee(amount="2")]


class TestSubclassedHolder:
    def test_parent_and_subclass_both_resolve(self, test_domain):
        class Holder(BaseValueObject):
            by_key = Dict(value_type=ValueObject("Rate"))

        class SubHolder(Holder):
            label = String()

        class Rate(BaseValueObject):
            amount = String()

        test_domain.register(Holder)
        test_domain.register(SubHolder)
        test_domain.register(Rate)
        test_domain.init(traverse=False)

        assert fields(Holder)["by_key"].content_type is Rate
        assert fields(SubHolder)["by_key"].content_type is Rate
        holder = SubHolder(by_key={"a": {"amount": "1"}}, label="x")
        assert holder.by_key == {"a": Rate(amount="1")}


class TestUnknownName:
    @pytest.mark.parametrize("field_name", ["rates", "history"])
    def test_message_names_the_field(self, test_domain, field_name):
        Order, _ = _order_cls("Missing")
        test_domain.register(Order)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert f"`Order.{field_name}` references `Missing` via ValueObject" in message
        assert "Order.None" not in message
