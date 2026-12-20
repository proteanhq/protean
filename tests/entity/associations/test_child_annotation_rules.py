"""The ``field()`` options and the required rule of a child entity field."""

from uuid import uuid4

import pytest

from protean import Aggregate, Entity, Event
from protean.core.aggregate import apply, atomic_change
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Identifier, field


class OrderItem(Entity, part_of="Order"):
    sku: str
    gift: bool = False


class Shipment(Entity, part_of="Order"):
    carrier: str


def one_gift_at_most(items):
    if sum(1 for item in items if item.gift) > 1:
        raise ValueError("An order holds one gift at most")


def declare_order(test_domain, **annotations_and_values):
    """Register an ``Order`` with the given child fields, and init the domain."""
    namespace: dict = {"__annotations__": {}, "__module__": __name__}
    for name, (annotation, *value) in annotations_and_values.items():
        namespace["__annotations__"][name] = annotation
        if value:
            namespace[name] = value[0]
    order_cls = type("Order", (Aggregate,), namespace)
    test_domain.register(order_cls)
    test_domain.register(OrderItem)
    test_domain.register(Shipment)
    test_domain.init(traverse=False)
    return order_cls


class TestRequiredChildList:
    @pytest.fixture
    def order_cls(self, test_domain):
        return declare_order(test_domain, items=(list[OrderItem],))

    @pytest.mark.parametrize("kwargs", [{}, {"items": []}], ids=["absent", "empty"])
    def test_an_absent_or_empty_list_raises(self, order_cls, kwargs):
        with pytest.raises(ValidationError) as exc:
            order_cls(**kwargs)

        assert "items" in exc.value.messages

    def test_a_list_with_an_item_builds(self, order_cls):
        assert order_cls(items=[OrderItem(sku="A-1")]).items[0].sku == "A-1"

    def test_assigning_an_empty_list_raises_and_keeps_the_item(self, order_cls):
        order = order_cls(items=[OrderItem(sku="A-1")])

        with pytest.raises(ValidationError) as exc:
            order.items = []

        assert "items" in exc.value.messages
        assert [item.sku for item in order.items] == ["A-1"]

    def test_removing_the_only_item_raises_and_keeps_it(self, order_cls):
        order = order_cls(items=[OrderItem(sku="A-1")])

        with pytest.raises(ValidationError) as exc:
            order.remove_items(order.items[0])

        assert "items" in exc.value.messages
        assert [item.sku for item in order.items] == ["A-1"]

    def test_an_atomic_change_checks_the_list_once_at_exit(self, order_cls):
        order = order_cls(items=[OrderItem(sku="A-1")])

        with atomic_change(order):
            order.remove_items(order.items[0])
            order.add_items(OrderItem(sku="B-2"))

        assert [item.sku for item in order.items] == ["B-2"]

    def test_a_list_with_min_length_zero_accepts_empty_and_stays_required(
        self, test_domain
    ):
        order_cls = declare_order(
            test_domain, items=(list[OrderItem], field(min_length=0))
        )

        assert order_cls(items=[]).items == []
        with pytest.raises(ValidationError) as exc:
            order_cls()
        assert "items" in exc.value.messages

    def test_a_list_with_a_default_accepts_empty(self, test_domain):
        order_cls = declare_order(
            test_domain, items=(list[OrderItem], field(default_factory=list))
        )

        assert order_cls().items == []


class TestRequiredChild:
    @pytest.fixture
    def order_cls(self, test_domain):
        return declare_order(test_domain, shipment=(Shipment,))

    def test_an_absent_child_raises(self, order_cls):
        with pytest.raises(ValidationError) as exc:
            order_cls()

        assert "shipment" in exc.value.messages

    def test_assigning_none_raises(self, order_cls):
        order = order_cls(shipment=Shipment(carrier="DHL"))

        with pytest.raises(ValidationError) as exc:
            order.shipment = None

        assert "shipment" in exc.value.messages


class TestCountsAndValidators:
    def test_max_length_refuses_an_add_and_keeps_the_items(self, test_domain):
        order_cls = declare_order(
            test_domain,
            items=(list[OrderItem], field(default_factory=list, max_length=2)),
        )
        order = order_cls(items=[OrderItem(sku="A-1"), OrderItem(sku="A-2")])

        with pytest.raises(ValidationError) as exc:
            order.add_items(OrderItem(sku="A-3"))

        assert "items" in exc.value.messages
        assert len(order.items) == 2

    def test_min_length_refuses_a_remove_and_keeps_the_items(self, test_domain):
        order_cls = declare_order(
            test_domain, items=(list[OrderItem], field(min_length=2))
        )
        order = order_cls(items=[OrderItem(sku="A-1"), OrderItem(sku="A-2")])

        with pytest.raises(ValidationError) as exc:
            order.remove_items(order.items[0])

        assert "items" in exc.value.messages
        assert len(order.items) == 2

    def test_a_validator_refuses_an_add_and_keeps_the_items(self, test_domain):
        order_cls = declare_order(
            test_domain,
            items=(
                list[OrderItem],
                field(default_factory=list, validators=[one_gift_at_most]),
            ),
        )
        order = order_cls(items=[OrderItem(sku="A-1", gift=True)])

        with pytest.raises(ValidationError) as exc:
            order.add_items(OrderItem(sku="B-1", gift=True))

        assert exc.value.messages["items"] == ["An order holds one gift at most"]
        assert len(order.items) == 1


class TestFrozen:
    @pytest.fixture
    def order_cls(self, test_domain):
        return declare_order(test_domain, items=(list[OrderItem], field(frozen=True)))

    def test_an_add_raises_and_keeps_the_item(self, order_cls):
        order = order_cls(items=[OrderItem(sku="A-1")])

        with pytest.raises(ValidationError) as exc:
            order.add_items(OrderItem(sku="B-2"))

        assert "items" in exc.value.messages
        assert [item.sku for item in order.items] == ["A-1"]

    def test_an_assignment_raises_and_keeps_the_item(self, order_cls):
        order = order_cls(items=[OrderItem(sku="A-1")])

        with pytest.raises(ValidationError) as exc:
            order.items = [OrderItem(sku="C-3")]

        assert "items" in exc.value.messages
        assert [item.sku for item in order.items] == ["A-1"]

    def test_a_load_sets_the_frozen_list(self, test_domain, order_cls):
        order = order_cls(items=[OrderItem(sku="A-1")])
        test_domain.repository_for(order_cls).add(order)

        loaded = test_domain.repository_for(order_cls).get(order.id)

        assert [item.sku for item in loaded.items] == ["A-1"]


class InvoiceOpened(Event, part_of="Invoice"):
    invoice_id: Identifier(required=True)


class LineAdded(Event, part_of="Invoice"):
    invoice_id: Identifier(required=True)
    sku: str


class InvoiceLine(Entity, part_of="Invoice"):
    sku: str


class Invoice(Aggregate, event_sourced=True):
    invoice_id: Identifier(identifier=True)
    lines: list[InvoiceLine] = field(default_factory=list, frozen=True)

    @classmethod
    def open(cls, invoice_id):
        invoice = cls._create_new(invoice_id=invoice_id)
        invoice.raise_(InvoiceOpened(invoice_id=invoice_id))
        return invoice

    @apply
    def opened(self, event: InvoiceOpened):
        self.invoice_id = event.invoice_id

    @apply
    def line_added(self, event: LineAdded):
        self.add_lines(InvoiceLine(sku=event.sku))


def test_an_apply_method_and_a_rebuild_set_a_frozen_list(test_domain):
    for element in (Invoice, InvoiceLine, InvoiceOpened, LineAdded):
        test_domain.register(element)
    test_domain.init(traverse=False)
    invoice = Invoice.open(invoice_id=str(uuid4()))

    invoice.raise_(LineAdded(invoice_id=invoice.invoice_id, sku="A-1"))
    rebuilt = Invoice.from_events(list(invoice._events))

    assert [line.sku for line in invoice.lines] == ["A-1"]
    assert [line.sku for line in rebuilt.lines] == ["A-1"]


class TestRefusedOptions:
    @pytest.mark.parametrize(
        ("name", "annotation", "declaration", "keyword"),
        [
            (
                "items",
                list[OrderItem],
                field(default_factory=list, unique=True),
                "unique",
            ),
            (
                "shipment",
                Shipment | None,
                field(default=None, max_length=1),
                "max_length",
            ),
            (
                "items",
                list[OrderItem],
                field(default_factory=list, choices=[1]),
                "choices",
            ),
        ],
        ids=["unique", "max_length_on_single", "choices"],
    )
    def test_an_option_with_no_meaning_for_a_child_raises(
        self, name, annotation, declaration, keyword
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Order",
                (Aggregate,),
                {
                    "__annotations__": {name: annotation},
                    name: declaration,
                    "__module__": __name__,
                },
            )

        assert name in str(exc.value)
        assert keyword in str(exc.value)

    def test_a_mutable_list_default_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                items: list[OrderItem] = []

        assert "field(default_factory=list)" in str(exc.value)

    def test_init_false_needs_a_default(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                items: list[OrderItem] = field(init=False)

        assert "init" in str(exc.value)

    def test_init_false_refuses_the_field_in_the_constructor(self, test_domain):
        order_cls = declare_order(
            test_domain,
            items=(list[OrderItem], field(default_factory=list, init=False)),
        )

        with pytest.raises(TypeError) as exc:
            order_cls(items=[])

        assert "init=False" in str(exc.value)

    def test_an_error_message_replaces_the_required_text(self, test_domain):
        order_cls = declare_order(
            test_domain,
            items=(
                list[OrderItem],
                field(error_messages={"required": "An order needs an item"}),
            ),
        )

        with pytest.raises(ValidationError) as exc:
            order_cls()

        assert exc.value.messages["items"] == ["An order needs an item"]

    def test_an_error_message_for_a_check_the_field_lacks_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                items: list[OrderItem] = field(
                    default_factory=list, error_messages={"frozen": "No change"}
                )

        assert "frozen" in str(exc.value)
