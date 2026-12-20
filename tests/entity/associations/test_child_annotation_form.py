"""A child entity named in an annotation becomes a ``HasMany`` or ``HasOne`` field."""

from typing import Annotated

import pytest

from protean import Aggregate, Entity
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import HasMany, HasOne, Reference, String, field
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from protean.utils.reflection import fields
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
        order.add_items(OrderItem(sku="B-2"))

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
        @test_domain.aggregate
        class Basket(Aggregate):
            lines: list["Line"] = field(default_factory=list)

        @test_domain.entity(part_of=Basket)
        class Line(Entity):
            sku: str

        test_domain.init(traverse=False)

        assert isinstance(fields(Basket)["lines"], HasMany)
        assert Basket(lines=[Line(sku="A-1")]).lines[0].sku == "A-1"

    def test_a_quoted_child_defined_earlier_resolves_at_domain_init(self, test_domain):
        # Pydantic resolves these names from the defining function when the
        # class is created, so the annotations reach the domain as types.
        class Line(Entity):
            sku: str

        class Parcel(Entity):
            code: str

        class Basket(Aggregate):
            lines: "list[Line]" = field(default_factory=list)
            parcel: "Parcel | None" = None

        test_domain.register(Basket)
        test_domain.register(Line, part_of=Basket)
        test_domain.register(Parcel, part_of=Basket)
        test_domain.init(traverse=False)

        basket = Basket(lines=[Line(sku="A-1")], parcel=Parcel(code="P-1"))

        assert isinstance(fields(Basket)["lines"], HasMany)
        assert isinstance(fields(Basket)["parcel"], HasOne)
        assert basket.lines[0].basket is basket
        assert basket.parcel.basket_id == basket.id

    def test_a_quoted_child_defined_earlier_is_checked_at_domain_init(
        self, test_domain
    ):
        class Line(Entity):
            sku: str

        class Basket(Aggregate):
            lines: "list[Line] | None" = None

        test_domain.register(Basket)
        test_domain.register(Line, part_of=Basket)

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
        @test_domain.aggregate
        class Basket(Aggregate):
            lines: list["Linee"] = field(default_factory=list)  # noqa: F821

        @test_domain.entity(part_of=Basket)
        class Line(Entity):
            sku: str

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert "Basket.lines" in str(exc.value)
        assert "Linee" in str(exc.value)

    def test_an_optional_quoted_child_list_raises_at_domain_init(self, test_domain):
        @test_domain.aggregate
        class Basket(Aggregate):
            lines: list["Line"] | None = None

        @test_domain.entity(part_of=Basket)
        class Line(Entity):
            sku: str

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

        assert "via" in str(exc.value)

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
        @test_domain.aggregate
        class Book(Aggregate):
            isbn = String(identifier=True, max_length=13)
            chapters: list["Chapter"] = field(default_factory=list)

        @test_domain.entity(part_of=Book)
        class Chapter(Entity):
            title: str

        test_domain.init(traverse=False)
        book = Book(isbn="978-0", chapters=[Chapter(title="One")])

        chapter = book.chapters[0]
        assert chapter.book_id == book.isbn
        assert chapter.book is book
        assert not hasattr(Chapter, "book_isbn")

    def test_the_descriptor_form_keeps_parent_and_identifier_name(self, test_domain):
        @test_domain.aggregate
        class Book(Aggregate):
            isbn = String(identifier=True, max_length=13)
            chapters = HasMany("Chapter")

        @test_domain.entity(part_of=Book)
        class Chapter(Entity):
            title: str

        test_domain.init(traverse=False)
        book = Book(isbn="978-0", chapters=[Chapter(title="One")])

        assert book.chapters[0].book_isbn == book.isbn

    def test_via_names_the_link(self, test_domain):
        @test_domain.aggregate
        class Basket(Aggregate):
            lines: list["Line"] = field(default_factory=list, via="basket_ref")

        @test_domain.entity(part_of=Basket)
        class Line(Entity):
            sku: str

        test_domain.init(traverse=False)
        basket = Basket(lines=[Line(sku="A-1")])

        line = basket.lines[0]
        assert line.basket_ref == basket.id
        assert line.basket is basket
        assert not hasattr(Line, "basket_id")

    def test_one_child_type_in_two_lists_links_through_each_via(self, test_domain):
        @test_domain.entity(part_of="Person")
        class Worker(Entity):
            name: str

        @test_domain.aggregate
        class Person(Aggregate):
            employees: list[Worker] = field(default_factory=list, via="employer_id")
            contractors: list[Worker] = field(default_factory=list, via="client_id")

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
        @test_domain.aggregate
        class Warehouse(Aggregate):
            name: str

        if form == "annotation":

            @test_domain.aggregate
            class Basket(Aggregate):
                lines: list["Line"] = field(default_factory=list)

        else:

            @test_domain.aggregate
            class Basket(Aggregate):
                lines = HasMany("Line")

        @test_domain.entity(part_of=Basket)
        class Line(Entity):
            warehouse = Reference(Warehouse)

        test_domain.init(traverse=False)
        basket = Basket(lines=[Line()])

        assert basket.lines[0].basket_id == basket.id
        assert basket.lines[0].basket is basket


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

    def test_a_quoted_child_with_a_field_named_as_the_link_raises(self, test_domain):
        @test_domain.aggregate
        class Basket(Aggregate):
            lines: list["Line"] = field(default_factory=list)

        @test_domain.entity(part_of=Basket)
        class Line(Entity):
            basket_id: str | None = None

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Line" in str(exc.value)
        assert "basket_id" in str(exc.value)
        assert "via" in str(exc.value)

    def test_a_reference_to_the_parent_under_another_name_raises(self, test_domain):
        @test_domain.aggregate
        class Post(Aggregate):
            comments: list["Comment"] = field(default_factory=list)

        @test_domain.entity(part_of=Post)
        class Comment(Entity):
            article = Reference(Post)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Comment.article" in str(exc.value)
        assert "via" in str(exc.value)

    def test_the_descriptor_form_refuses_a_reference_under_another_name(
        self, test_domain
    ):
        @test_domain.aggregate
        class Post(Aggregate):
            comments = HasMany("Comment")

        @test_domain.entity(part_of=Post)
        class Comment(Entity):
            article = Reference(Post)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "Comment.article" in message
        assert "`post`" in message
        assert "post_id" in message

    def test_the_descriptor_form_refuses_a_field_named_as_the_parent(self, test_domain):
        @test_domain.aggregate
        class Basket(Aggregate):
            lines = HasMany("Line")

        @test_domain.entity(part_of=Basket)
        class Line(Entity):
            basket = String()

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Line.basket" in str(exc.value)

    def test_the_descriptor_form_accepts_a_field_named_as_the_link(self, test_domain):
        @test_domain.aggregate
        class Basket(Aggregate):
            lines = HasMany("Line")

        @test_domain.entity(part_of=Basket)
        class Line(Entity):
            basket_id = String()

        test_domain.init(traverse=False)

        assert "basket_id" in fields(Line)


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
        annotated.pop("target")
        described.pop("target")
        assert annotated == described

    def test_a_required_child_list_records_min_length_one(self, test_domain):
        @test_domain.aggregate
        class Basket(Aggregate):
            items: list["Line"]

        @test_domain.entity(part_of=Basket)
        class Line(Entity):
            sku: str

        test_domain.init(traverse=False)

        assert _items_entry(test_domain, Basket)["min_length"] == 1

    @pytest.mark.parametrize(
        "declaration",
        [field(default_factory=list), field(min_length=0)],
        ids=["default", "min_length_zero"],
    )
    def test_an_optional_child_list_records_no_min_length(
        self, test_domain, declaration
    ):
        @test_domain.aggregate
        class Basket(Aggregate):
            items: list["Line"] = declaration

        @test_domain.entity(part_of=Basket)
        class Line(Entity):
            sku: str

        test_domain.init(traverse=False)

        assert "min_length" not in _items_entry(test_domain, Basket)
