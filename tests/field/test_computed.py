"""A ``@computed`` method declares a field whose value comes from the live object."""

from datetime import date
from decimal import Decimal

import pytest

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    Projection,
    Query,
    ValueObject,
    apply,
    value_object_from_entity,
)
from protean.exceptions import InvalidOperationError, ValidationError
from protean.fields import ValueObject as ValueObjectField
from protean.fields import auto, computed, field
from protean.utils.reflection import attributes, fields

ZERO = Decimal(0)


class Money(ValueObject):
    amount: Decimal = ZERO
    rate: Decimal = Decimal("0.2")

    @computed
    def with_tax(self) -> Decimal:
        return self.amount * (1 + self.rate)


class OrderItem(Entity, part_of="Order"):
    price: Decimal
    quantity: int = 1

    @computed
    def subtotal(self) -> Decimal:
        return self.price * self.quantity


class Order(Aggregate):
    id: str = auto(identifier=True)
    note: str = field(default="", min_length=0)
    items: list[OrderItem] = field(default_factory=list)
    shipping: Money | None = None

    @computed
    def total(self) -> Decimal:
        """Return the sum of the items."""
        return sum((item.subtotal for item in self.items), ZERO)

    @computed
    def label(self) -> str:
        return self.note.upper()


class PlaceOrder(Command, part_of=Order):
    price: Decimal
    quantity: int

    @computed
    def total(self) -> Decimal:
        return self.price * self.quantity


class OrderSummary(Projection):
    order_id: str = field(identifier=True, max_length=36)
    paid: int = 0
    due: int = 0

    @computed
    def balance(self) -> int:
        return self.due - self.paid


class OrdersOver(Query, part_of=OrderSummary):
    minimum: int

    @computed
    def in_cents(self) -> int:
        return self.minimum * 100


@pytest.fixture(autouse=True)
def register(test_domain):
    for element in (Money, Order, OrderItem, PlaceOrder, OrderSummary, OrdersOver):
        test_domain.register(element)
    test_domain.init(traverse=False)


def _order(*prices: str) -> Order:
    return Order(items=[OrderItem(price=Decimal(price)) for price in prices])


LEGAL_KINDS = {
    "aggregate": (Order, {}, "total"),
    "entity": (OrderItem, {"price": Decimal(2)}, "subtotal"),
    "value_object": (Money, {}, "with_tax"),
    "command": (PlaceOrder, {"price": Decimal(2), "quantity": 3}, "total"),
    "projection": (OrderSummary, {"order_id": "1"}, "balance"),
    "query": (OrdersOver, {"minimum": 5}, "in_cents"),
}
kinds = pytest.mark.parametrize("kind", list(LEGAL_KINDS))


class TestReads:
    def test_the_value_follows_the_child_list(self):
        order = _order("10", "5")
        assert order.total == Decimal(15)

        third = OrderItem(price=Decimal(7))
        order.add_items(third)
        assert order.total == Decimal(22)

        order.remove_items(third)
        assert order.total == Decimal(15)

    def test_the_value_follows_an_assignment(self):
        order = _order("10")
        order.items[0].quantity = 4

        assert order.items[0].subtotal == Decimal(40)
        assert order.total == Decimal(40)

    def test_the_class_attribute_is_the_decorator(self):
        assert isinstance(Order.total, computed)
        assert Order.total.__doc__ == "Return the sum of the items."


class TestFieldMaps:
    @kinds
    def test_only_the_computed_field_is_marked(self, kind):
        cls, _, name = LEGAL_KINDS[kind]
        marked = {key for key, declared in fields(cls).items() if declared.computed}

        expected = {"total", "label"} if cls is Order else {name}
        assert marked == expected
        assert fields(cls)[name].required is False

    def test_attributes_mark_the_columns(self):
        marked = {key for key, column in attributes(Order).items() if column.computed}

        assert marked == {"total", "label", "shipping_with_tax"}
        assert attributes(Order)["shipping_amount"].computed is False


class TestOutput:
    def test_to_dict_of_an_aggregate_and_its_child(self):
        order = _order("10", "5")
        order.shipping = Money(amount=Decimal(5))

        values = order.to_dict()

        assert values["total"] == "15"
        assert [item["subtotal"] for item in values["items"]] == ["10", "5"]
        assert values["shipping"]["with_tax"] == "6.0"

    @pytest.mark.parametrize(
        ("kind", "expected"),
        [
            ("value_object", "0.0"),
            ("command", "6"),
            ("projection", 0),
            ("query", 500),
        ],
    )
    def test_to_dict_of_other_kinds(self, kind, expected):
        cls, values, name = LEGAL_KINDS[kind]

        assert cls(**values).to_dict()[name] == expected

    def test_a_formula_can_return_none(self, test_domain):
        class Parcel(Aggregate):
            weight: int | None = None

            @computed
            def heavy(self) -> bool | None:
                return None if self.weight is None else self.weight > 10

        test_domain.register(Parcel)
        test_domain.init(traverse=False)

        assert Parcel().to_dict()["heavy"] is None
        assert Parcel(weight=11).to_dict()["heavy"] is True

    @pytest.mark.parametrize("base", [Aggregate, ValueObject, Command, Projection])
    def test_a_failing_formula_raises(self, test_domain, base):
        class Broken(base):
            code: str = field(identifier=base is Projection, max_length=10)

            @computed
            def size(self) -> int:
                return self.code.missing

        options = {"part_of": Order} if base is Command else {}
        test_domain.register(Broken, **options)
        test_domain.init(traverse=False)

        with pytest.raises(AttributeError, match="missing"):
            Broken(code="a").to_dict()


class TestWrites:
    @kinds
    def test_the_constructor_refuses_a_value(self, kind):
        cls, values, name = LEGAL_KINDS[kind]

        with pytest.raises(ValidationError) as exc:
            cls(**values, **{name: 5})

        assert list(exc.value.messages) == [name]
        assert "`@computed`" in exc.value.messages[name][0]

    @kinds
    def test_an_assignment_raises(self, kind):
        cls, values, name = LEGAL_KINDS[kind]
        element = cls(**values)

        with pytest.raises(InvalidOperationError, match=f"`{cls.__name__}.{name}`"):
            setattr(element, name, 5)

    @kinds
    def test_a_deletion_raises(self, kind):
        cls, values, name = LEGAL_KINDS[kind]
        element = cls(**values)

        with pytest.raises(InvalidOperationError, match=f"`{cls.__name__}.{name}`"):
            delattr(element, name)


class TestFromDict:
    def test_create_mode_refuses_the_key(self):
        with pytest.raises(ValidationError) as exc:
            Order.from_dict({"items": [], "total": 5})

        assert exc.value.messages == {
            "total": ["is a `@computed` field, and from_dict does not take it"]
        }

    @kinds
    def test_rebuild_mode_ignores_the_stored_value(self, kind):
        cls, values, name = LEGAL_KINDS[kind]
        element = cls(**values)
        stored = {**element.to_dict(), name: 999}

        rebuilt = cls.from_dict(stored, rebuild=True)

        assert getattr(rebuilt, name) == getattr(element, name)

    def test_rebuild_mode_ignores_a_nested_stored_value(self):
        order = _order("10")
        order.shipping = Money(amount=Decimal(5))
        stored = order.to_dict()
        stored["items"][0]["subtotal"] = "999"
        stored["shipping"]["with_tax"] = "999"

        rebuilt = Order.from_dict(stored, rebuild=True)

        assert rebuilt.items[0].subtotal == Decimal(10)
        assert rebuilt.shipping.with_tax == Decimal("6.0")

    def test_the_input_dict_stays_unchanged(self):
        stored = {**_order("10").to_dict(), "total": 999}

        Order.from_dict(stored, rebuild=True)

        assert stored["total"] == 999


class TestValueObjects:
    def test_replace_computes_the_value_again(self):
        changed = Money(amount=Decimal(5)).replace(amount=Decimal(10))

        assert changed.with_tax == Decimal("12.0")

    def test_replace_refuses_a_computed_field(self):
        with pytest.raises(ValidationError) as exc:
            Money(amount=Decimal(5)).replace(with_tax=1)

        assert list(exc.value.messages) == ["with_tax"]

    def test_equality_and_hash_read_the_stored_fields(self):
        class Reading(ValueObject):
            value: int

            @computed
            def fails(self) -> int:
                raise RuntimeError("the comparison ran the formula")

        assert Reading(value=1) == Reading(value=1)
        assert hash(Reading(value=1)) == hash(Reading(value=1))
        assert bool(Reading(value=1)) is True


class TestProjectedEntity:
    def test_the_projected_class_holds_a_plain_field(self):
        projected = value_object_from_entity(OrderItem)

        assert fields(projected)["subtotal"].computed is False
        assert projected.model_fields["subtotal"].annotation is Decimal

    def test_from_value_object_computes_the_value_again(self):
        projected = value_object_from_entity(OrderItem)
        item_vo = projected(price=Decimal(3), quantity=2, subtotal=Decimal(999))

        item = OrderItem.from_value_object(item_vo)

        assert item.subtotal == Decimal(6)

    def test_a_value_object_inside_is_projected_too(self):
        projected = value_object_from_entity(Order)
        money_cls = fields(projected)["shipping"]._python_type.__args__[0]

        assert money_cls is not Money
        assert fields(money_cls)["with_tax"].computed is False
        assert money_cls.model_fields["with_tax"].annotation is Decimal

    def test_a_value_object_that_holds_itself_is_projected(self, test_domain):
        class Section(ValueObject):
            title: str
            parts: "list[Section]" = field(default_factory=list)

            @computed
            def size(self) -> int:
                return 1 + sum(part.size for part in self.parts)

        class Chapter(Entity, part_of=Order):
            body: Section

        test_domain.register(Section)
        test_domain.register(Chapter)
        test_domain.init(traverse=False)

        projected = value_object_from_entity(Chapter)
        section_cls = projected.model_fields["body"].annotation
        body = section_cls(
            title="a", size=2, parts=[section_cls(title="b", size=1, parts=[])]
        )

        assert fields(section_cls)["size"].computed is False
        assert projected(body=body).to_dict()["body"]["parts"][0]["size"] == 1


class TestMessages:
    def test_a_stored_command_takes_the_value_of_the_current_formula(
        self, test_domain, monkeypatch
    ):
        test_domain.process(PlaceOrder(price=Decimal(2), quantity=3), asynchronous=True)
        [message] = test_domain.event_store.read("test::order:command")
        assert message.data["total"] == "6"

        monkeypatch.setattr(PlaceOrder.total, "method", lambda self: self.price)

        assert message.to_domain_object().total == Decimal(2)


class TestInheritance:
    def test_a_plain_mixin_and_an_abstract_base_give_the_field(self, test_domain):
        class Named:
            @computed
            def initials(self) -> str:
                return self.name[:1]

        class Person(Aggregate, abstract=True):
            name: str

            @computed
            def shout(self) -> str:
                return self.name.upper()

        class Customer(Named, Person):
            @computed
            def shout(self) -> str:
                return f"{self.name.upper()}!"

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        customer = Customer(name="Asha")
        values = customer.to_dict()
        assert (values["initials"], values["shout"]) == ("A", "ASHA!")

    def test_a_plain_method_in_a_subclass_replaces_the_field(self, test_domain):
        class Base(Aggregate, abstract=True):
            @computed
            def size(self) -> int:
                return 1

        class Box(Base):
            def size(self) -> int:
                return 2

        test_domain.register(Box)
        test_domain.init(traverse=False)

        assert "size" not in fields(Box)
        assert Box().size() == 2

    def test_a_decorated_class(self, test_domain):
        @test_domain.aggregate
        class Box:
            width: int

            @computed
            def area(self) -> int:
                return self.width**2

        test_domain.init(traverse=False)

        assert Box(width=3).to_dict()["area"] == 9


class TestReturnAnnotations:
    def test_a_method_can_share_a_name_with_its_type(self):
        class Invoice(ValueObject):
            day: int

            @computed
            def date(self) -> date | None:
                return None

        assert fields(Invoice)["date"]._python_type == date | None

    def test_a_string_naming_a_later_value_object_resolves_at_init(self, test_domain):
        class Customer(Aggregate):
            name: str = field(max_length=20)

            @computed
            def tag(self) -> "CustomerTag":
                return CustomerTag(text=self.name)

        class CustomerTag(ValueObject):
            text: str = field(max_length=20)

        test_domain.register(Customer)
        test_domain.register(CustomerTag)
        test_domain.init(traverse=False)

        assert "tag_text" in attributes(Customer)
        assert Customer(name="a").to_dict()["tag"] == {"text": "a"}

    def test_a_field_function_embeds_the_value_object(self, test_domain):
        class Bill(Aggregate):
            price = ValueObjectField(Money)

        test_domain.register(Bill)
        test_domain.init(traverse=False)

        bill = Bill(price=Money(amount=Decimal(5)))
        assert attributes(Bill)["price_with_tax"].computed is True
        assert bill.to_dict()["price"]["with_tax"] == "6.0"


class TestEventSourcing:
    def test_from_events_and_create_new(self, test_domain):
        class Deposited(Event, part_of="Account"):
            account_id: str
            amount: int

        class Account(Aggregate, event_sourced=True):
            id: str = auto(identifier=True)
            balance: int = 0
            cap: int

            @computed
            def room(self) -> int:
                return self.cap - self.balance

            @classmethod
            def open(cls, amount: int) -> "Account":
                account = cls._create_new()
                account.raise_(Deposited(account_id=account.id, amount=amount))
                return account

            @apply
            def deposited(self, event: Deposited) -> None:
                self.id = event.account_id
                self.cap = 100
                self.balance += event.amount

        test_domain.register(Account)
        test_domain.register(Deposited)
        test_domain.init(traverse=False)

        account = Account.open(30)
        assert account.room == 70

        rebuilt = Account.from_events(
            [Deposited(account_id="1", amount=30), Deposited(account_id="1", amount=5)]
        )
        assert rebuilt.room == 65

        repo = test_domain.repository_for(Account)
        repo.add(account)
        assert repo.get(account.id).room == 70
