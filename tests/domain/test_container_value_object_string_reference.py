"""A ``Dict`` or ``List`` of value objects named by a string resolves at init.

The value object is registered after the class that holds the field.
"""

import pytest

from protean import Aggregate, Entity, ValueObject
from protean.exceptions import ConfigurationError, ValidationError
from protean.fields import Dict, List, field
from protean.fields import ValueObject as ValueObjectField
from protean.utils.reflection import fields


# Each factory declares ``Rate`` after the holder, in the same scope, so the
# name is unknown when the holder's class is built. A module-level ``Rate``
# would let Pydantic resolve the string on its own.
def _order_cls():
    class Order(Aggregate):
        rates: dict[str, "Rate"] = field(default_factory=dict)
        history: list["Rate"] = field(default_factory=list)

    class Rate(ValueObject, part_of=Order):
        amount: str | None = None

    return Order, Rate


def _holder_vo_cls():
    class Holder(ValueObject):
        by_key: dict[str, "Rate"] = field(default_factory=dict)
        items: list["Rate"] = field(default_factory=list)

    class Rate(ValueObject):
        amount: str | None = None

    return Holder, Rate


class TestAggregateHolder:
    def test_dict_content_type_is_the_class(self, test_domain):
        Order, Rate = _order_cls()
        test_domain.register(Order)
        test_domain.register(Rate)
        test_domain.init(traverse=False)

        assert fields(Order)["rates"].content_type is Rate

    def test_list_content_type_is_the_class(self, test_domain):
        Order, Rate = _order_cls()
        test_domain.register(Order)
        test_domain.register(Rate)
        test_domain.init(traverse=False)

        assert fields(Order)["history"].content_type is Rate

    def test_instance_holds_value_objects_and_serializes(self, test_domain):
        Order, Rate = _order_cls()
        test_domain.register(Order)
        test_domain.register(Rate)
        test_domain.init(traverse=False)

        order = Order.from_dict(
            {"rates": {"usd": {"amount": "1"}}, "history": [{"amount": "2"}]}
        )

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

        holder = Holder.from_dict(
            {"by_key": {"a": {"amount": "1"}}, "items": [{"amount": "2"}]}
        )

        assert holder.by_key == {"a": Rate(amount="1")}
        assert holder.items == [Rate(amount="2")]


class TestEntityHolder:
    def test_dict_content_type_is_the_class(self, test_domain):
        class Line(Entity, part_of="Cart"):
            rates: dict[str, "Rate"] = field(default_factory=dict)

        class Cart(Aggregate):
            lines: list[Line] = field(default_factory=list)

        class Rate(ValueObject, part_of=Cart):
            amount: str | None = None

        test_domain.register(Cart)
        test_domain.register(Line)
        test_domain.register(Rate)
        test_domain.init(traverse=False)

        assert fields(Line)["rates"].content_type is Rate
        line = Line.from_dict({"rates": {"a": {"amount": "1"}}})
        assert line.rates == {"a": Rate(amount="1")}

    def test_list_content_type_is_the_class(self, test_domain):
        class Line(Entity, part_of="Cart"):
            history: list["Rate"] = field(default_factory=list)

        class Cart(Aggregate):
            lines: list[Line] = field(default_factory=list)

        class Rate(ValueObject, part_of=Cart):
            amount: str | None = None

        test_domain.register(Cart)
        test_domain.register(Line)
        test_domain.register(Rate)
        test_domain.init(traverse=False)

        assert fields(Line)["history"].content_type is Rate
        line = Line.from_dict({"history": [{"amount": "1"}]})
        assert line.history == [Rate(amount="1")]


def _rate_in_module(module):
    return type(
        "Rate",
        (ValueObject,),
        {
            "__module__": module,
            "__annotations__": {"amount": str | None},
            "amount": None,
        },
    )


class TestFullyQualifiedName:
    def test_dotted_name_resolves_to_the_class(self, test_domain):
        class Order(Aggregate):
            rates = Dict(value_type=ValueObjectField("money.Rate"))
            history = List(content_type=ValueObjectField("money.Rate"))

        Rate = _rate_in_module("money")
        test_domain.register(Order)
        test_domain.register(Rate)
        test_domain.init(traverse=False)

        assert fields(Order)["rates"].content_type is Rate
        assert fields(Order)["history"].content_type is Rate
        order = Order.from_dict(
            {"rates": {"a": {"amount": "1"}}, "history": [{"amount": "2"}]}
        )
        assert order.rates == {"a": Rate(amount="1")}
        assert order.history == [Rate(amount="2")]


class TestTwoValueObjectsWithOneName:
    def test_each_field_keeps_its_own_class(self, test_domain):
        rate_a = _rate_in_module("mod_a")
        rate_b = type(
            "Rate",
            (ValueObject,),
            {
                "__module__": "mod_b",
                "__annotations__": {"code": str | None},
                "code": None,
            },
        )

        # ``b`` names its value object by a string and is declared before
        # ``a``, which passes the other ``Rate`` as a class.
        class Order(Aggregate):
            b = Dict(value_type=ValueObjectField("mod_b.Rate"))
            a: dict[str, rate_a] = field(default_factory=dict)

        test_domain.register(Order)
        test_domain.register(rate_b)
        test_domain.init(traverse=False)

        assert fields(Order)["b"].content_type is rate_b
        assert fields(Order)["a"].content_type is rate_a
        order = Order.from_dict(
            {"b": {"k": {"code": "x"}}, "a": {"k": {"amount": "1"}}}
        )
        assert order.b == {"k": rate_b(code="x")}
        assert order.a == {"k": rate_a(amount="1")}


class TestOwnerWithTwoStrings:
    def test_each_field_gets_its_class(self, test_domain):
        class Order(Aggregate):
            rates: dict[str, "Rate"] = field(default_factory=dict)
            fees: list["Fee"] = field(default_factory=list)

        class Rate(ValueObject):
            amount: str | None = None

        class Fee(ValueObject):
            amount: str | None = None

        test_domain.register(Order)
        test_domain.register(Rate)
        test_domain.register(Fee)
        test_domain.init(traverse=False)

        assert fields(Order)["rates"].content_type is Rate
        assert fields(Order)["fees"].content_type is Fee
        order = Order.from_dict(
            {"rates": {"a": {"amount": "1"}}, "fees": [{"amount": "2"}]}
        )
        assert order.rates == {"a": Rate(amount="1")}
        assert order.fees == [Fee(amount="2")]


class TestSubclassedHolder:
    def test_parent_and_subclass_both_resolve(self, test_domain):
        class Holder(ValueObject):
            by_key: dict[str, "Rate"] = field(default_factory=dict)

        class SubHolder(Holder):
            label: str | None = None

        class Rate(ValueObject):
            amount: str | None = None

        test_domain.register(Holder)
        test_domain.register(SubHolder)
        test_domain.register(Rate)
        test_domain.init(traverse=False)

        assert fields(Holder)["by_key"].content_type is Rate
        assert fields(SubHolder)["by_key"].content_type is Rate
        holder = SubHolder.from_dict({"by_key": {"a": {"amount": "1"}}, "label": "x"})
        assert holder.by_key == {"a": Rate(amount="1")}

    def test_subclass_override_keeps_its_own_type(self, test_domain):
        class Holder(ValueObject):
            by_key: dict[str, "Rate"] = field(default_factory=dict)

        class SubHolder(Holder):
            by_key: str = "fixed"

        class Rate(ValueObject):
            amount: str | None = None

        test_domain.register(Holder)
        test_domain.register(SubHolder)
        test_domain.register(Rate)
        test_domain.init(traverse=False)

        assert fields(Holder)["by_key"].content_type is Rate
        assert SubHolder.model_fields["by_key"].annotation is str
        assert SubHolder().by_key == "fixed"
        assert SubHolder(by_key="other").by_key == "other"
        with pytest.raises(ValidationError):
            SubHolder(by_key={"a": {"amount": "1"}})


class TestUnknownName:
    @pytest.mark.parametrize("field_name", ["rates", "history"])
    def test_message_names_the_field(self, test_domain, field_name):
        class Order(Aggregate):
            rates = Dict(value_type=ValueObjectField("Missing"))
            history = List(content_type=ValueObjectField("Missing"))

        test_domain.register(Order)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert f"`Order.{field_name}` references `Missing` via ValueObject" in message
        assert "Order.None" not in message

    def test_unknown_name_beside_a_resolved_one_names_only_the_unknown(
        self, test_domain
    ):
        class Order(Aggregate):
            rates: dict[str, "Rate"] = field(default_factory=dict)
            fees = List(content_type=ValueObjectField("Missing"))

        class Rate(ValueObject):
            amount: str | None = None

        test_domain.register(Order)
        test_domain.register(Rate)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "`Order.fees` references `Missing` via ValueObject" in message
        assert "Order.rates" not in message
        assert fields(Order)["rates"].content_type is Rate
