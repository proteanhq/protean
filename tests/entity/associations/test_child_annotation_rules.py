"""The ``field()`` options and the required rule of a child entity field."""

from uuid import uuid4

import pytest

from protean import Aggregate, Entity, Event
from protean.core.aggregate import apply, atomic_change
from protean.core.value_object import BaseValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Dict, Identifier, List, field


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

        assert exc.value.messages["shipment"] == ["is required"]
        assert order.shipment.carrier == "DHL"

    @pytest.mark.parametrize("declared", [(), (field(),)])
    def test_an_optional_annotation_with_no_default_is_required(
        self, test_domain, declared
    ):
        order_cls = declare_order(test_domain, shipment=(Shipment | None, *declared))

        with pytest.raises(ValidationError) as exc:
            order_cls()

        assert exc.value.messages["shipment"] == ["is required"]

    def test_an_optional_child_with_init_false_needs_no_default(self, test_domain):
        order_cls = declare_order(
            test_domain, shipment=(Shipment | None, field(init=False))
        )

        assert order_cls().shipment is None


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
            (
                "shipment",
                Shipment | None,
                field(default=None, min_length=1),
                "min_length",
            ),
            (
                "items",
                list[OrderItem],
                field(default_factory=list, identifier=True),
                "identifier",
            ),
            (
                "items",
                list[OrderItem],
                field(default_factory=list, transitions={"a": ["b"]}),
                "transitions",
            ),
            (
                "items",
                list[OrderItem],
                field(default_factory=list, min_value=1),
                "min_value",
            ),
        ],
        ids=[
            "unique",
            "max_length_on_single",
            "choices",
            "min_length_on_single",
            "identifier",
            "transitions",
            "scalar_bound",
        ],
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

        assert str(exc.value) == (
            "Field `items` of `Order` declares an `error_messages` text under "
            "`frozen`, which names no check the field has. Its checks are none."
        )

    @pytest.mark.parametrize(
        "error_messages",
        [["x"], {"min_length": "{min_length.foo}"}, {"min_length": "{min_length[0]}"}],
        ids=["not_a_dict", "attribute", "index"],
    )
    def test_error_messages_that_do_not_build_a_text_raise(self, error_messages):
        with pytest.raises(IncorrectUsageError) as exc:

            class Order(Aggregate):
                items: list[OrderItem] = field(
                    min_length=1, error_messages=error_messages
                )

        assert "error_messages" in str(exc.value)

    @pytest.mark.parametrize(
        "options",
        [
            {"description": "The ordered items"},
            {"deprecated": "0.19"},
            {"renamed_from": "lines"},
        ],
        ids=["description", "deprecated", "renamed_from"],
    )
    def test_a_documentation_option_is_accepted(self, test_domain, options):
        order_cls = declare_order(
            test_domain, items=(list[OrderItem], field(default_factory=list, **options))
        )

        assert order_cls(items=[OrderItem(sku="A-1")]).items[0].sku == "A-1"


class TestCountsOnEveryEntryPoint:
    @pytest.fixture
    def order_cls(self, test_domain):
        return declare_order(
            test_domain,
            items=(list[OrderItem], field(default_factory=list, max_length=2)),
        )

    def test_the_constructor_checks_the_count(self, order_cls):
        with pytest.raises(ValidationError) as exc:
            order_cls(items=[OrderItem(sku=f"A-{n}") for n in range(3)])

        assert exc.value.messages["items"] == ["should have at most 2 items"]

    def test_assigning_a_whole_list_checks_the_count(self, order_cls):
        order = order_cls(items=[OrderItem(sku="A-1")])

        with pytest.raises(ValidationError) as exc:
            order.items = [OrderItem(sku=f"B-{n}") for n in range(3)]

        assert "items" in exc.value.messages
        assert [item.sku for item in order.items] == ["A-1"]

    def test_from_value_object_checks_the_count(self, test_domain, order_cls):
        class OrderData(BaseValueObject):
            items: List(content_type=Dict)

        test_domain.register(OrderData)
        data = OrderData(items=[{"sku": f"A-{n}"} for n in range(3)])

        with pytest.raises(ValidationError) as exc:
            order_cls.from_value_object(data)

        assert exc.value.messages["items"] == ["should have at most 2 items"]

    def test_the_constructor_runs_the_validators(self, test_domain):
        order_cls = declare_order(
            test_domain,
            items=(
                list[OrderItem],
                field(default_factory=list, validators=[one_gift_at_most]),
            ),
        )

        with pytest.raises(ValidationError) as exc:
            order_cls(
                items=[OrderItem(sku="A-1", gift=True), OrderItem(sku="B-1", gift=True)]
            )

        assert exc.value.messages["items"] == ["An order holds one gift at most"]

    def test_a_single_child_validator_receives_the_child(self, test_domain):
        def ship_with_dhl(shipment):
            if shipment is not None and shipment.carrier != "DHL":
                raise ValueError("Orders ship with DHL")

        order_cls = declare_order(
            test_domain,
            shipment=(Shipment | None, field(default=None, validators=[ship_with_dhl])),
        )
        order = order_cls(shipment=Shipment(carrier="DHL"))

        with pytest.raises(ValidationError) as exc:
            order.shipment = Shipment(carrier="UPS")

        assert exc.value.messages["shipment"] == ["Orders ship with DHL"]
        assert order.shipment.carrier == "DHL"


class TestAtomicChangeExit:
    def test_a_change_that_ends_below_the_minimum_raises_at_exit(self, test_domain):
        order_cls = declare_order(test_domain, items=(list[OrderItem],))
        order = order_cls(items=[OrderItem(sku="A-1")])

        with pytest.raises(ValidationError) as exc:
            with atomic_change(order):
                order.remove_items(order.items[0])

        assert "items" in exc.value.messages


class TestFrozenRefusals:
    def test_a_remove_raises_and_keeps_the_item(self, test_domain):
        order_cls = declare_order(
            test_domain, items=(list[OrderItem], field(frozen=True))
        )
        order = order_cls(items=[OrderItem(sku="A-1"), OrderItem(sku="A-2")])

        with pytest.raises(ValidationError) as exc:
            order.remove_items(order.items[0])

        assert "items" in exc.value.messages
        assert [item.sku for item in order.items] == ["A-1", "A-2"]

    def test_a_frozen_single_child_refuses_an_assignment(self, test_domain):
        order_cls = declare_order(
            test_domain, shipment=(Shipment | None, field(default=None, frozen=True))
        )
        order = order_cls(shipment=Shipment(carrier="DHL"))

        with pytest.raises(ValidationError) as exc:
            order.shipment = Shipment(carrier="UPS")

        assert "shipment" in exc.value.messages
        assert order.shipment.carrier == "DHL"

    def test_an_atomic_change_refuses_the_add_at_the_call(self, test_domain):
        order_cls = declare_order(
            test_domain, items=(list[OrderItem], field(frozen=True))
        )
        order = order_cls(items=[OrderItem(sku="A-1")])

        with atomic_change(order):
            with pytest.raises(ValidationError) as exc:
                order.add_items(OrderItem(sku="B-2"))

        assert "items" in exc.value.messages
        assert [item.sku for item in order.items] == ["A-1"]


class TestCustomTexts:
    @pytest.mark.parametrize(
        ("options", "item_count", "change"),
        [
            ({"min_length": 2}, 2, "remove"),
            ({"default_factory": list, "max_length": 1}, 1, "add"),
            ({"frozen": True}, 1, "add"),
        ],
        ids=["min_length", "max_length", "frozen"],
    )
    def test_an_error_message_replaces_the_text(
        self, test_domain, options, item_count, change
    ):
        key = next(k for k in options if k != "default_factory")
        declaration = field(**options, error_messages={key: "Not allowed here"})
        order_cls = declare_order(test_domain, items=(list[OrderItem], declaration))
        order = order_cls(items=[OrderItem(sku=f"A-{n}") for n in range(item_count)])

        with pytest.raises(ValidationError) as exc:
            if change == "add":
                order.add_items(OrderItem(sku="B-1"))
            else:
                order.remove_items(order.items[0])

        assert exc.value.messages["items"] == ["Not allowed here"]


class TestValidatorsOnEveryChange:
    @pytest.fixture
    def order_cls(self, test_domain):
        return declare_order(
            test_domain,
            items=(
                list[OrderItem],
                field(default_factory=list, validators=[one_gift_at_most]),
            ),
        )

    def test_assigning_a_whole_list_runs_the_validators(self, order_cls):
        order = order_cls(items=[OrderItem(sku="A-1", gift=True)])

        with pytest.raises(ValidationError) as exc:
            order.items = [OrderItem(sku=sku, gift=True) for sku in ("B-1", "B-2")]

        assert exc.value.messages["items"] == ["An order holds one gift at most"]
        assert [item.sku for item in order.items] == ["A-1"]

    def test_a_remove_runs_the_validators(self, test_domain):
        def keeps_a_gift(items):
            if not any(item.gift for item in items):
                raise ValueError("An order keeps its gift")

        order_cls = declare_order(
            test_domain,
            items=(
                list[OrderItem],
                field(default_factory=list, validators=[keeps_a_gift]),
            ),
        )
        order = order_cls(items=[OrderItem(sku="A-1", gift=True)])

        with pytest.raises(ValidationError) as exc:
            order.remove_items(order.items[0])

        assert exc.value.messages["items"] == ["An order keeps its gift"]
        assert [item.sku for item in order.items] == ["A-1"]


def test_min_length_one_names_one_item(test_domain):
    order_cls = declare_order(test_domain, items=(list[OrderItem], field(min_length=1)))

    with pytest.raises(ValidationError) as exc:
        order_cls(items=[])

    assert exc.value.messages["items"] == ["should have at least 1 item"]


class TestRefusedDeclarations:
    @pytest.mark.parametrize(
        ("annotation", "declaration", "text"),
        [
            (list[OrderItem], field(default_factory=tuple), "default factory"),
            (Shipment | None, field(default_factory=list), "other than `None`"),
            (Shipment, None, "does not accept `None`"),
            (list[OrderItem], field(min_length=-1), "whole number"),
            (list[OrderItem], field(min_length=3, max_length=2), "no list fits"),
            (list[OrderItem], field(max_length=0), "at least 1 child"),
            (list[OrderItem], field(min_length=1, validators=["x"]), "not callable"),
            (
                list[OrderItem],
                field(min_length=1, error_messages={"min_length": 1}),
                "A text is a string",
            ),
        ],
        ids=[
            "list_factory",
            "single_factory",
            "none_default_on_required_annotation",
            "negative_count",
            "min_above_max",
            "required_above_max",
            "validator_not_callable",
            "error_message_not_a_string",
        ],
    )
    def test_the_declaration_raises(self, annotation, declaration, text):
        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Order",
                (Aggregate,),
                {
                    "__annotations__": {"items": annotation},
                    "items": declaration,
                    "__module__": __name__,
                },
            )

        assert "items" in str(exc.value)
        assert text in str(exc.value)


class TestValidatorErrors:
    @pytest.mark.parametrize(
        ("messages", "expected"),
        [
            ({"items": ["Too many gifts"]}, ["Too many gifts"]),
            (["Too many gifts"], ["Too many gifts"]),
            ("Too many gifts", ["Too many gifts"]),
        ],
        ids=["dict", "list", "text"],
    )
    def test_a_validation_error_from_a_validator_keys_its_text_by_the_field(
        self, test_domain, messages, expected
    ):
        def refuse(items):
            if items:
                raise ValidationError(messages)

        order_cls = declare_order(
            test_domain,
            items=(list[OrderItem], field(default_factory=list, validators=[refuse])),
        )

        with pytest.raises(ValidationError) as exc:
            order_cls(items=[OrderItem(sku="A-1")])

        assert exc.value.messages["items"] == expected
