"""A child entity named in an annotation becomes a ``HasMany`` or ``HasOne`` field."""

from typing import Annotated

import pytest

from protean import Aggregate, Command, Entity, ValueObject
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import HasMany, HasOne, Reference, field
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from protean.utils.reflection import attributes, fields
from tests.entity.associations import future_annotation_elements as future


class OrderItem(Entity, part_of="Order"):
    sku: str


class Shipment(Entity, part_of="Order"):
    carrier: str


class Order(Aggregate):
    items: list[OrderItem] = field(default_factory=list)
    shipment: Shipment | None = None


class TestDeclaration:
    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem)
        test_domain.register(Shipment)
        test_domain.init(traverse=False)

    def test_a_child_list_becomes_a_has_many_field(self):
        order = Order(items=[OrderItem(sku="A-1")])
        order.items.append(OrderItem(sku="B-2"))

        assert isinstance(fields(Order)["items"], HasMany)
        assert [item.sku for item in order.items] == ["A-1", "B-2"]

    def test_an_optional_child_becomes_a_has_one_field(self):
        assert isinstance(fields(Order)["shipment"], HasOne)
        assert Order().shipment is None
        assert Order(shipment=Shipment(carrier="DHL")).shipment.carrier == "DHL"

    def test_a_child_links_to_its_parent(self):
        order = Order(items=[OrderItem(sku="A-1")])

        item = order.items[0]
        assert item.order_id == order.id
        assert item.order is order

    def test_a_loaded_child_links_to_the_loaded_parent(self, test_domain):
        order = Order(items=[OrderItem(sku="A-1")])
        test_domain.repository_for(Order).add(order)

        loaded = test_domain.repository_for(Order).get(order.id)

        assert loaded.items[0].order is loaded
        assert loaded.items[0].order_id == loaded.id


class TestQuotedTarget:
    def test_a_quoted_child_resolves_at_domain_init(self, test_domain):
        class Basket(Aggregate):
            lines: list["Line"] = field(default_factory=list)

        test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            sku: str

        test_domain.register(Line)

        test_domain.init(traverse=False)

        assert isinstance(fields(Basket)["lines"], HasMany)
        assert Basket(lines=[Line(sku="A-1")]).lines[0].sku == "A-1"

    def test_a_quoted_child_defined_earlier_resolves_at_domain_init(self, test_domain):
        # Pydantic resolves these names from the defining function when the
        # class is created, so the annotations reach the domain as types.
        class Line(Entity, part_of="Basket"):
            sku: str

        class Parcel(Entity, part_of="Basket"):
            code: str

        class Basket(Aggregate):
            lines: "list[Line]" = field(default_factory=list)
            parcel: "Parcel | None" = None

        test_domain.register(Basket)
        test_domain.register(Line)
        test_domain.register(Parcel)
        test_domain.init(traverse=False)

        basket = Basket(lines=[Line(sku="A-1")], parcel=Parcel(code="P-1"))

        assert isinstance(fields(Basket)["lines"], HasMany)
        assert isinstance(fields(Basket)["parcel"], HasOne)
        assert basket.lines[0].basket is basket
        assert basket.parcel.basket_id == basket.id

    def test_a_quoted_child_defined_earlier_is_checked_at_domain_init(
        self, test_domain
    ):
        class Line(Entity, part_of="Basket"):
            sku: str

        class Basket(Aggregate):
            lines: "list[Line] | None" = None

        test_domain.register(Basket)
        test_domain.register(Line)

        with pytest.raises(
            IncorrectUsageError, match="field\\(default_factory=list\\)"
        ):
            test_domain.init(traverse=False)

    def test_a_module_that_postpones_annotations_resolves_at_domain_init(
        self, test_domain
    ):
        test_domain.register(future.Order)
        test_domain.register(future.OrderItem)
        test_domain.init(traverse=False)

        order = future.Order(items=[future.OrderItem(sku="A-1")])

        assert isinstance(fields(future.Order)["items"], HasMany)
        assert order.items[0].sku == "A-1"

    def test_a_misspelled_child_raises_naming_the_field(self, test_domain):
        class Basket(Aggregate):
            lines: list["Linee"] = field(default_factory=list)  # noqa: F821

        test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            sku: str

        test_domain.register(Line)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert "Basket.lines" in str(exc.value)
        assert "Linee" in str(exc.value)

    def test_an_optional_quoted_child_list_raises_at_domain_init(self, test_domain):
        class Basket(Aggregate):
            lines: list["Line"] | None = None

        test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            sku: str

        test_domain.register(Line)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Basket.lines" in str(exc.value)
        assert "field(default_factory=list)" in str(exc.value)


class TestRefusedShapes:
    def test_an_optional_child_list_raises_at_class_creation(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Basket(Aggregate):
                items: list[OrderItem] | None = None

        assert "field(default_factory=list)" in str(exc.value)

    @pytest.mark.parametrize(
        "annotation",
        [set[OrderItem], dict[str, OrderItem], list[OrderItem | None]],
    )
    def test_a_collection_other_than_a_list_raises(self, annotation):
        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Basket",
                (Aggregate,),
                {"__annotations__": {"items": annotation}, "__module__": __name__},
            )

        assert "list[OrderItem]" in str(exc.value)

    def test_via_on_a_scalar_field_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Basket(Aggregate):
                name: str = field(via="order_ref")

        assert str(exc.value) == (
            "Field `name` of `Basket` declares `via`, and its annotation is "
            "`str`. `via` fits only a child entity field: `list[Child]`, "
            "`Child` or `Child | None`."
        )

    def test_via_on_a_shared_type_raises(self):
        type OrderRef = Annotated[str, field(via="order_ref")]

        with pytest.raises(IncorrectUsageError) as exc:

            class Basket(Aggregate):
                ref: OrderRef

        message = str(exc.value)
        assert "Basket" in message
        assert "ref" in message
        assert "OrderRef" in message
        assert "via" in message


class TestLinkNames:
    def test_a_parent_with_a_named_identifier_links_through_parent_id(
        self, test_domain
    ):
        class Book(Aggregate):
            isbn: str = field(identifier=True, max_length=13)
            chapters: list["Chapter"] = field(default_factory=list)

        test_domain.register(Book)

        class Chapter(Entity, part_of=Book):
            title: str

        test_domain.register(Chapter)

        test_domain.init(traverse=False)
        book = Book(isbn="978-0", chapters=[Chapter(title="One")])

        chapter = book.chapters[0]
        assert chapter.book_id == book.isbn
        assert chapter.book is book
        assert "book_id" in attributes(Chapter)
        assert "book_isbn" not in attributes(Chapter)

    def test_the_descriptor_form_keeps_parent_and_identifier_name(self, test_domain):
        class Book(Aggregate):
            isbn: str = field(identifier=True, max_length=13)
            chapters = HasMany("Chapter")

        test_domain.register(Book)

        class Chapter(Entity, part_of=Book):
            title: str

        test_domain.register(Chapter)

        test_domain.init(traverse=False)
        book = Book(isbn="978-0", chapters=[Chapter(title="One")])

        assert book.chapters[0].book_isbn == book.isbn

    def test_via_names_the_link(self, test_domain):
        class Basket(Aggregate):
            lines: list["Line"] = field(default_factory=list, via="basket_ref")

        test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            sku: str

        test_domain.register(Line)

        test_domain.init(traverse=False)
        basket = Basket(lines=[Line(sku="A-1")])

        line = basket.lines[0]
        assert line.basket_ref == basket.id
        assert line.basket is basket
        assert "basket_ref" in attributes(Line)
        assert "basket_id" not in attributes(Line)

    def test_one_child_type_in_two_lists_links_through_each_via(self, test_domain):
        class Worker(Entity, part_of="Person"):
            name: str

        test_domain.register(Worker)

        class Person(Aggregate):
            employees: list[Worker] = field(default_factory=list, via="employer_id")
            contractors: list[Worker] = field(default_factory=list, via="client_id")

        test_domain.register(Person)

        test_domain.init(traverse=False)
        person = Person(employees=[Worker(name="E")], contractors=[Worker(name="C")])

        employee, contractor = person.employees[0], person.contractors[0]
        assert employee.employer_id == person.id
        assert employee.client_id is None
        assert contractor.client_id == person.id
        assert contractor.employer_id is None
        assert employee.person is person
        assert contractor.person is person

    @pytest.mark.parametrize("form", ["annotation", "descriptor"])
    def test_a_reference_to_another_aggregate_keeps_the_parent_link(
        self, test_domain, form
    ):
        class Warehouse(Aggregate):
            name: str

        test_domain.register(Warehouse)

        if form == "annotation":

            class Basket(Aggregate):
                lines: list["Line"] = field(default_factory=list)

            test_domain.register(Basket)

        else:

            class Basket(Aggregate):
                lines = HasMany("Line")

            test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            warehouse = Reference(Warehouse)

        test_domain.register(Line)

        test_domain.init(traverse=False)
        basket = Basket(lines=[Line()])

        assert basket.lines[0].basket_id == basket.id
        assert basket.lines[0].basket is basket

    @pytest.mark.parametrize("form", ["annotation", "descriptor"])
    def test_a_reference_to_a_same_named_aggregate_keeps_the_parent_link(
        self, test_domain, form
    ):
        other_basket = test_domain.register(
            type("Basket", (Aggregate,), {"__module__": "tests.elsewhere"})
        )
        if form == "annotation":

            class Basket(Aggregate):
                lines: list["Line"] = field(default_factory=list)

            test_domain.register(Basket)

        else:

            class Basket(Aggregate):
                lines = HasMany("Line")

            test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            source = Reference(other_basket)

        test_domain.register(Line)

        test_domain.init(traverse=False)
        basket = Basket(lines=[Line()])

        assert basket.lines[0].basket_id == basket.id
        assert basket.lines[0].basket is basket


class TestReferenceToAnUnregisteredClassNamedLikeTheParent:
    @pytest.fixture
    def other_order(self):
        return type("Order", (Aggregate,), {"__module__": "tests.elsewhere"})

    @pytest.fixture
    def elements(self, test_domain, other_order):
        class Order(Aggregate):
            items = HasMany("OrderItem")
            shipment = HasOne("Shipment")

        test_domain.register(Order)

        class OrderItem(Entity, part_of="Order"):
            sku: str | None = None
            source = Reference(other_order)

        test_domain.register(OrderItem)

        class Shipment(Entity, part_of="Order"):
            sku: str | None = None
            source = Reference(other_order)

        test_domain.register(Shipment)

        test_domain.init(traverse=False)
        return Order, OrderItem, Shipment

    def test_a_has_many_child_links_to_its_parent(self, elements, other_order):
        Order, OrderItem, _ = elements

        reference = fields(OrderItem)["order"]
        assert isinstance(reference, Reference)
        assert reference.to_cls is Order
        assert reference._auto_generated is True
        assert fields(OrderItem)["source"].to_cls is other_order

        order = Order(items=[OrderItem(sku="A1")])
        assert order.items[0].order_id == order.id
        assert order.items[0].order is order

    def test_a_has_one_child_links_to_its_parent(self, elements):
        Order, _, Shipment = elements

        order = Order(shipment=Shipment(sku="A1"))

        assert order.shipment.order_id == order.id
        assert order.shipment.order is order

    @pytest.mark.database
    def test_a_loaded_child_links_to_the_loaded_parent(self, test_domain, elements):
        Order, OrderItem, Shipment = elements
        order = Order(items=[OrderItem(sku="A1")], shipment=Shipment(sku="B2"))
        test_domain.repository_for(Order).add(order)

        loaded = test_domain.repository_for(Order).get(order.id)

        assert [item.sku for item in loaded.items] == ["A1"]
        assert loaded.items[0].order_id == order.id
        assert loaded.items[0].order is loaded
        assert loaded.shipment.order_id == order.id

    def test_a_second_init_keeps_the_parent_reference(self, test_domain, elements):
        _, OrderItem, _ = elements
        before = dict(fields(OrderItem))
        assert "order" in before

        test_domain.init(traverse=False)

        assert fields(OrderItem) == before
        assert fields(OrderItem)["order"] is before["order"]

    def test_a_child_in_two_parent_fields_links_through_each(
        self, test_domain, other_order
    ):
        class OrderItem(Entity, part_of="Order"):
            sku: str | None = None
            source = Reference(other_order)

        test_domain.register(OrderItem)

        class Order(Aggregate):
            items = HasMany(OrderItem)
            extras: list[OrderItem] = field(default_factory=list, via="extra_of")

        test_domain.register(Order)

        test_domain.init(traverse=False)
        order = Order(items=[OrderItem(sku="A1")], extras=[OrderItem(sku="B2")])

        assert order.items[0].order_id == order.id
        assert order.items[0].extra_of is None
        assert order.extras[0].extra_of == order.id
        assert order.extras[0].order_id is None

    def test_a_child_of_an_entity_links_to_its_parent(self, test_domain):
        other_item = type("Item", (Aggregate,), {"__module__": "tests.elsewhere"})

        class Order(Aggregate):
            items = HasMany("Item")

        test_domain.register(Order)

        class Item(Entity, part_of=Order):
            notes = HasMany("Note")

        test_domain.register(Item)

        class Note(Entity, part_of="Item"):
            text: str | None = None
            source = Reference(other_item)

        test_domain.register(Note)

        test_domain.init(traverse=False)
        order = Order(items=[Item(notes=[Note(text="Fragile")])])

        item = order.items[0]
        assert fields(Note)["item"].to_cls is Item
        assert item.notes[0].item_id == item.id

    def test_a_child_that_no_parent_field_holds_gets_the_reference(
        self, test_domain, other_order
    ):
        class Order(Aggregate):
            name: str | None = None

        test_domain.register(Order)

        class OrderItem(Entity, part_of="Order"):
            source = Reference(other_order)

        test_domain.register(OrderItem)

        test_domain.init(traverse=False)

        assert fields(OrderItem)["order"].to_cls is Order
        assert "order_id" in attributes(OrderItem)

    def test_a_reference_to_the_parent_class_adds_no_second_reference(
        self, test_domain, other_order
    ):
        class Order(Aggregate):
            name: str | None = None

        test_domain.register(Order)

        class OrderItem(Entity, part_of="Order"):
            owner = Reference(Order)
            source = Reference(other_order)

        test_domain.register(OrderItem)

        test_domain.init(traverse=False)

        assert fields(OrderItem)["owner"].to_cls is Order
        assert fields(OrderItem)["source"].to_cls is other_order
        assert "order" not in fields(OrderItem)


class TestClashes:
    def test_a_child_field_named_as_the_via_link_raises(self):
        class Line(Entity, part_of="Basket"):
            basket_ref: str | None = None

        with pytest.raises(IncorrectUsageError) as exc:

            class Basket(Aggregate):
                lines: list[Line] = field(default_factory=list, via="basket_ref")

        assert "Line.basket_ref" in str(exc.value)
        assert "via" in str(exc.value)

    def test_a_child_field_named_as_the_link_raises_naming_via(self):
        class Line(Entity, part_of="Basket"):
            basket_id: str | None = None

        with pytest.raises(IncorrectUsageError) as exc:

            class Basket(Aggregate):
                lines: list[Line] = field(default_factory=list)

        assert "Line" in str(exc.value)
        assert "basket_id" in str(exc.value)
        assert "via" in str(exc.value)

    def test_a_child_field_named_as_the_parent_raises(self):
        class Line(Entity, part_of="Basket"):
            basket: str | None = None

        with pytest.raises(IncorrectUsageError) as exc:

            class Basket(Aggregate):
                lines: list[Line] = field(default_factory=list)

        assert "Line.basket" in str(exc.value)

    def test_a_reference_named_as_the_parent_raises_at_class_creation(self):
        class Line(Entity, part_of="Basket"):
            basket = Reference("Basket")

        with pytest.raises(IncorrectUsageError) as exc:

            class Basket(Aggregate):
                lines: list[Line] = field(default_factory=list)

        assert "Line.basket" in str(exc.value)

    def test_a_quoted_child_with_a_field_named_as_the_link_raises(self, test_domain):
        class Basket(Aggregate):
            lines: list["Line"] = field(default_factory=list)

        test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            basket_id: str | None = None

        test_domain.register(Line)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Line" in str(exc.value)
        assert "basket_id" in str(exc.value)
        assert "via" in str(exc.value)

    def test_a_reference_to_the_parent_under_another_name_raises(self, test_domain):
        class Post(Aggregate):
            comments: list["Comment"] = field(default_factory=list)

        test_domain.register(Post)

        class Comment(Entity, part_of=Post):
            article = Reference(Post)

        test_domain.register(Comment)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Comment.article" in str(exc.value)
        assert "via" in str(exc.value)

    def test_the_descriptor_form_refuses_a_reference_under_another_name(
        self, test_domain
    ):
        class Post(Aggregate):
            comments = HasMany("Comment")

        test_domain.register(Post)

        class Comment(Entity, part_of=Post):
            article = Reference(Post)

        test_domain.register(Comment)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "Comment.article" in message
        assert "`post`" in message
        assert "post_id" in message

    def test_the_descriptor_form_refuses_a_field_named_as_the_parent(self, test_domain):
        class Basket(Aggregate):
            lines = HasMany("Line")

        test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            basket: str | None = None

        test_domain.register(Line)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Line.basket" in str(exc.value)

    def test_the_descriptor_form_accepts_a_field_named_as_the_link(self, test_domain):
        class Basket(Aggregate):
            lines = HasMany("Line")

        test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            basket_id: str | None = None

        test_domain.register(Line)

        test_domain.init(traverse=False)
        basket = Basket(lines=[Line(basket_id="x")])

        assert "basket_id" in fields(Line)
        assert basket.lines[0].basket_id == basket.id


def _items_entry(domain, aggregate):
    ir = IRBuilder(domain).build()
    return ir["clusters"][fqn(aggregate)]["aggregate"]["fields"]["items"]


class TestIR:
    def test_both_forms_give_the_same_entry(self, test_domain):
        class DescribedOrder(Aggregate):
            items = HasMany("DescribedItem")

        class DescribedItem(Entity, part_of=DescribedOrder):
            sku: str

        for element in (Order, OrderItem, Shipment, DescribedOrder, DescribedItem):
            test_domain.register(element)
        test_domain.init(traverse=False)

        annotated = _items_entry(test_domain, Order)
        described = _items_entry(test_domain, DescribedOrder)

        assert annotated["kind"] == described["kind"] == "has_many"
        assert annotated.pop("target") == fqn(OrderItem)
        assert described.pop("target") == fqn(DescribedItem)
        assert annotated == described

    def test_a_required_child_list_records_min_length_one(self, test_domain):
        class Basket(Aggregate):
            items: list["Line"]

        test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            sku: str

        test_domain.register(Line)

        test_domain.init(traverse=False)

        assert _items_entry(test_domain, Basket)["min_length"] == 1

    def test_a_child_list_with_a_default_records_no_min_length(self, test_domain):
        class Basket(Aggregate):
            items: list["Line"] = field(default_factory=list)

        test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            sku: str

        test_domain.register(Line)

        test_domain.init(traverse=False)

        assert "min_length" not in _items_entry(test_domain, Basket)


class TestParentObject:
    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem)
        test_domain.register(Shipment)
        test_domain.init(traverse=False)

    def test_an_added_child_links_to_the_parent(self):
        order = Order()
        order.items.append(OrderItem(sku="A-1"))

        assert order.items[0].order is order
        assert order.items[0].order_id == order.id

    def test_an_assigned_list_links_to_the_parent(self):
        order = Order()
        order.items = [OrderItem(sku="A-1")]

        assert order.items[0].order is order
        assert order.items[0].order_id == order.id

    def test_an_assigned_single_child_links_to_the_parent(self):
        order = Order()
        order.shipment = Shipment(carrier="DHL")

        assert order.shipment.order is order
        assert order.shipment.order_id == order.id


class TestSharedChild:
    @pytest.fixture
    def person_cls(self, test_domain):
        class Worker(Entity, part_of="Person"):
            name: str

        test_domain.register(Worker)

        class Person(Aggregate):
            employees: list[Worker] = field(default_factory=list, via="employer_id")
            contractors: list[Worker] = field(default_factory=list, via="client_id")

        test_domain.register(Person)

        test_domain.init(traverse=False)
        return Person

    def test_a_child_moved_to_another_list_keeps_only_the_new_link(
        self, test_domain, person_cls
    ):
        worker_cls = person_cls.__dict__["employees"].to_cls
        person = person_cls(employees=[worker_cls(name="W")])
        test_domain.repository_for(person_cls).add(person)
        person = test_domain.repository_for(person_cls).get(person.id)

        worker = person.employees[0]
        person.employees.remove(worker)
        person.contractors.append(worker)
        test_domain.repository_for(person_cls).add(person)
        loaded = test_domain.repository_for(person_cls).get(person.id)

        assert worker.employer_id is None
        assert worker.client_id == person.id
        assert loaded.employees == []
        assert [w.name for w in loaded.contractors] == ["W"]

    def test_a_load_puts_each_child_in_its_own_list(self, test_domain, person_cls):
        worker_cls = person_cls.__dict__["employees"].to_cls
        person = person_cls(
            employees=[worker_cls(name="E")], contractors=[worker_cls(name="C")]
        )
        person.contractors.append(worker_cls(name="D"))
        person.contractors.remove(person.contractors[0])
        test_domain.repository_for(person_cls).add(person)

        loaded = test_domain.repository_for(person_cls).get(person.id)

        assert [w.name for w in loaded.employees] == ["E"]
        assert [w.name for w in loaded.contractors] == ["D"]


class TestSharedLinkClashes:
    @pytest.mark.parametrize(
        "vias", [(None, None), ("team_ref", "team_ref")], ids=["no_via", "same_via"]
    )
    def test_two_fields_on_one_link_raise_naming_via(self, test_domain, vias):
        def options(via):
            return {"via": via} if via else {}

        class Member(Entity, part_of="Team"):
            name: str

        test_domain.register(Member)

        class Team(Aggregate):
            leads: list[Member] = field(default_factory=list, **options(vias[0]))
            members: list[Member] = field(default_factory=list, **options(vias[1]))

        test_domain.register(Team)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "Team.leads" in message
        assert "Team.members" in message
        assert "via" in message

    @pytest.mark.parametrize(
        ("via", "message"),
        [
            (
                "basket",
                (
                    "Field `lines` of `Basket` names its link `basket` with `via`, "
                    "and `Line.basket` holds the basket object. Name another link "
                    "with `via`."
                ),
            ),
            (
                "id",
                (
                    "Field `lines` of `Basket` names its link `id` with `via`, and "
                    "`Line.id` already exists. Name another link with `via`."
                ),
            ),
        ],
        ids=["parent_object", "id"],
    )
    def test_via_naming_an_attribute_of_the_child_raises(
        self, test_domain, via, message
    ):
        class Basket(Aggregate):
            lines: list["Line"] = field(default_factory=list, via=via)

        test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            sku: str

        test_domain.register(Line)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == message

    def test_an_annotation_field_with_via_sits_beside_a_descriptor(self, test_domain):
        class Worker(Entity, part_of="Person"):
            name: str

        test_domain.register(Worker)

        class Person(Aggregate):
            employees = HasMany(Worker)
            contractors: list[Worker] = field(default_factory=list, via="client_id")

        test_domain.register(Person)

        test_domain.init(traverse=False)
        person = Person(employees=[Worker(name="E")], contractors=[Worker(name="C")])
        test_domain.repository_for(Person).add(person)

        loaded = test_domain.repository_for(Person).get(person.id)

        assert person.employees[0].person_id == person.id
        assert person.contractors[0].client_id == person.id
        assert [w.name for w in loaded.employees] == ["E"]
        assert [w.name for w in loaded.contractors] == ["C"]

    def test_an_annotation_field_on_a_descriptor_link_raises(self, test_domain):
        class Worker(Entity, part_of="Person"):
            name: str

        test_domain.register(Worker)

        class Person(Aggregate):
            employees = HasMany(Worker)
            contractors: list[Worker] = field(default_factory=list)

        test_domain.register(Person)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Person.contractors" in str(exc.value)
        assert "via" in str(exc.value)

    def test_two_descriptor_fields_on_one_link_pass_init(self, test_domain):
        class Worker(Entity, part_of="Person"):
            name: str

        test_domain.register(Worker)

        class Person(Aggregate):
            employees = HasMany(Worker)
            contractors = HasMany(Worker)

        test_domain.register(Person)

        test_domain.init(traverse=False)

        person = Person(employees=[Worker(name="E")])
        assert person.employees[0].person_id == person.id


class TestDescriptorParentReference:
    def test_a_reference_named_as_the_parent_to_another_class_raises(self, test_domain):
        class Warehouse(Aggregate):
            name: str

        test_domain.register(Warehouse)

        class Order(Aggregate):
            items = HasMany("Item")

        test_domain.register(Order)

        class Item(Entity, part_of=Order):
            order = Reference(Warehouse)

        test_domain.register(Item)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Item" in str(exc.value)
        assert "Order" in str(exc.value)
        assert "does not refer" in str(exc.value)

    def test_a_reference_named_as_the_parent_to_a_same_named_class_raises(
        self, test_domain
    ):
        other_order = test_domain.register(
            type("Order", (Aggregate,), {"__module__": "tests.elsewhere"})
        )

        class Order(Aggregate):
            items = HasMany("Item")

        test_domain.register(Order)

        class Item(Entity, part_of=Order):
            order = Reference(other_order)

        test_domain.register(Item)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "does not refer" in str(exc.value)

    @pytest.mark.parametrize(
        "via, link, declares_link, fix",
        [
            (
                "article_id",
                "article_id",
                False,
                (
                    "Remove `Comment.article`, and declare `article_id` as a field "
                    "of `Comment`."
                ),
            ),
            (
                "written_on",
                "written_on",
                True,
                "Remove `Comment.article`.",
            ),
            (None, "post_id", False, "Remove `Comment.article`."),
        ],
        ids=["via", "via_declared_on_the_child", "no_via"],
    )
    def test_a_reference_to_the_parent_under_another_name_raises(
        self, test_domain, via, link, declares_link, fix
    ):
        class Post(Aggregate):
            comments = HasMany("Comment", via=via)

        test_domain.register(Post)

        if declares_link:

            class Comment(Entity, part_of=Post):
                article = Reference(Post)
                written_on: str | None = None

        else:

            class Comment(Entity, part_of=Post):
                article = Reference(Post)

        test_domain.register(Comment)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == (
            "Field `comments` of `Post` cannot link to `Comment.article`, a "
            "`Reference` that holds the link `article_id`. `Comment` links to "
            f"`Post` through a `Reference` named `post` that holds the link `{link}`. "
            f"{fix}"
        )


class TestQuotedTargetRefusals:
    @pytest.mark.parametrize(
        "annotation",
        [set["Line"], dict[str, "Line"], list["Line | None"]],  # noqa: F821
        ids=["set", "dict", "optional_element"],
    )
    def test_a_collection_other_than_a_list_raises_at_domain_init(
        self, test_domain, annotation
    ):
        basket_cls = type(
            "Basket",
            (Aggregate,),
            {"__annotations__": {"lines": annotation}, "__module__": __name__},
        )
        test_domain.register(basket_cls)

        class Line(Entity, part_of=basket_cls):
            sku: str

        test_domain.register(Line)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Field `lines` of `Basket`" in str(exc.value)
        assert "Write `list[Line]`" in str(exc.value)

    def test_an_option_with_no_meaning_for_a_child_raises_at_domain_init(
        self, test_domain
    ):
        class Basket(Aggregate):
            lines: list["Line"] = field(default_factory=list, unique=True)

        test_domain.register(Basket)

        class Line(Entity, part_of=Basket):
            sku: str

        test_domain.register(Line)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "lines" in str(exc.value)
        assert "unique" in str(exc.value)

    def test_a_quoted_aggregate_in_a_field_call_raises_at_domain_init(
        self, test_domain
    ):
        class Basket(Aggregate):
            store: "Store | None" = field(default=None)

        test_domain.register(Basket)

        class Store(Aggregate):
            name: str

        test_domain.register(Store)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Field `store` of `Basket`" in str(exc.value)
        assert "only by its identifier" in str(exc.value)

    def test_a_quoted_entity_on_a_command_raises_at_init(self, test_domain):
        class Basket(Aggregate):
            lines: list["Line"] = field(default_factory=list)

        test_domain.register(Basket)

        class AddLine(Command, part_of=Basket):
            line: "Line | None" = None

        test_domain.register(AddLine)

        class Line(Entity, part_of=Basket):
            sku: str

        test_domain.register(Line)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == (
            "Field `line` of `AddLine` names the entity `Line`. A command holds "
            "no entity or aggregate. Declare a value object with the fields "
            "`AddLine.line` needs, and use it as the type."
        )

    def test_via_with_transitions_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Basket(Aggregate):
                status: str = field(
                    default="open", transitions={"open": ["closed"]}, via="ref"
                )

        assert str(exc.value) == (
            "Field `status` of `Basket` declares `via`, and its annotation is "
            "`str`. `via` fits only a child entity field: `list[Child]`, "
            "`Child` or `Child | None`."
        )


class Warehouse(Aggregate):
    name: str


type SharedItems = Annotated[list[OrderItem], field(max_length=3)]


class TestFieldOnAnEntityOutsideAChildField:
    @pytest.mark.parametrize(
        ("base", "annotation", "declaration", "remedy"),
        [
            (
                Aggregate,
                Warehouse | None,
                field(default=None),
                "holds another aggregate only by its identifier",
            ),
            (
                ValueObject,
                OrderItem | None,
                field(default=None),
                "Declare a value object with the fields `Basket.held` needs",
            ),
            (
                Command,
                list[OrderItem],
                field(default_factory=list),
                "Declare a value object with the fields `Basket.held` needs",
            ),
            (
                Aggregate,
                SharedItems,
                field(default_factory=list),
                "`list[Child]`, `Child` or `Child | None`",
            ),
        ],
        ids=["aggregate", "value_object", "command", "shared_type"],
    )
    def test_the_error_names_the_remedy(self, base, annotation, declaration, remedy):
        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Basket",
                (base,),
                {
                    "__annotations__": {"held": annotation},
                    "held": declaration,
                    "__module__": __name__,
                },
            )

        message = str(exc.value)
        assert "Field `held` of `Basket`" in message
        assert remedy in message
