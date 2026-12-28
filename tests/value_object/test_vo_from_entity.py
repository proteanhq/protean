import json
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from typing import Annotated
from uuid import UUID

import pytest

from protean import Aggregate, Command, Entity, ValueObject, value_object_from_entity
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import (
    Date,
    DateTime,
    Float,
    HasMany,
    HasOne,
    Identifier,
    Integer,
    List,
    Status,
    String,
    ValueObjectFromEntity,
    field,
)
from protean.fields import Decimal as DecimalField
from protean.fields import ValueObject as ValueObjectField


class LineItem(Entity, part_of="Cart"):
    product_id: Identifier(required=True)
    price: Float(required=True)
    quantity: Integer(required=True)


class Address(ValueObject):
    street: String(required=True)
    city: String(required=True)


class ShippingDetail(Entity, part_of="Cart"):
    tracking_number: String(required=True)
    address: ValueObjectField(Address, required=True)


class Delivery(Entity):
    destination: String(required=True)
    address: ValueObjectField(Address)


class Invoice(Entity, part_of="Cart"):
    invoice_number: String(identifier=True)
    amount: Float(required=True)
    note: String()


class TimestampedEntity(Entity):
    label: String(required=True)
    created_at: DateTime(default=lambda: datetime.now(UTC))


class Cart(Aggregate):
    customer_id: Identifier(required=True)
    items = HasMany(LineItem)
    shipping = HasOne(ShippingDetail)


ManualLineItemValueObject = value_object_from_entity(LineItem)


class CreateCart(Command, part_of=Cart):
    cart_id: Identifier(identifier=True)
    items: List(content_type=ValueObjectFromEntity(LineItem))


class CmdA(Command, part_of=Cart):
    items: List(content_type=ValueObjectField(ManualLineItemValueObject))


class CmdB(Command, part_of=Cart):
    items: List(content_type=ValueObjectFromEntity(LineItem))


class Notebook(Aggregate):
    title: String()
    note = HasOne("Note")


class Article(Aggregate):
    title: String()
    tags = HasMany("Tag")


class Journal(Aggregate):
    title: String()
    entry = HasOne("Entry")


class Shelf(Entity):
    label: String()
    books = HasMany("Book")


class Library(Aggregate):
    name: String()
    shelf = HasOne(Shelf)


class Warehouse(Aggregate):
    name: String()
    address = ValueObjectField("Address")


class Diary(Aggregate):
    title: String()
    page = HasOne("Page")


class Ledger(Aggregate):
    title: String()
    memo = HasOne("Memo")
    lines = HasMany("LedgerLine")


class Memo(Entity, part_of=Ledger):
    text: String()


class LedgerLine(Entity, part_of=Ledger):
    amount: Float()


class Product(Aggregate, fact_events=True):
    name: String(required=True)
    price: Float(required=True)
    tags = HasMany("Tag")


class Tag(Entity, part_of=Product):
    label: String(required=True)


class Order(Aggregate, fact_events=True):
    customer_id: Identifier(required=True)
    total: Float(required=True)
    ordered_at: DateTime(default=lambda: datetime.now(UTC))


class TestValueObjectFromEntity:
    def test_basic_conversion(self):
        VO = value_object_from_entity(LineItem)

        assert issubclass(VO, ValueObject)
        assert VO.__name__ == "LineItemValueObject"

        vo = VO(product_id="P1", price=9.99, quantity=2)
        assert vo.product_id == "P1"
        assert vo.price == 9.99
        assert vo.quantity == 2

    def test_custom_name(self):
        VO = value_object_from_entity(LineItem, name="LineItemPayload")
        assert VO.__name__ == "LineItemPayload"

    def test_exclude_fields(self):
        VO = value_object_from_entity(LineItem, exclude={"quantity"})

        vo = VO(product_id="P1", price=9.99)
        assert vo.product_id == "P1"
        assert vo.price == 9.99
        assert not hasattr(vo, "quantity") or "quantity" not in VO.model_fields

    def test_identifier_fields_become_optional(self):
        VO = value_object_from_entity(Invoice)

        vo = VO(amount=100.0)
        assert vo.invoice_number is None
        assert vo.amount == 100.0

        vo2 = VO(invoice_number="INV-001", amount=200.0)
        assert vo2.invoice_number == "INV-001"

    def test_reference_fields_excluded(self, test_domain):
        test_domain.register(Cart)
        test_domain.register(LineItem)
        test_domain.register(ShippingDetail)
        test_domain.init(traverse=False)

        # Registering LineItem, which is part of Cart, adds a cart_id reference field.
        VO = value_object_from_entity(LineItem)
        vo_field_names = set(VO.model_fields.keys())

        assert "cart_id" not in vo_field_names
        assert "product_id" in vo_field_names
        assert "price" in vo_field_names

    def test_vo_is_immutable(self):
        VO = value_object_from_entity(LineItem)
        vo = VO(product_id="P1", price=9.99, quantity=2)

        with pytest.raises(Exception):
            vo.price = 20.0

    def test_to_dict_round_trip(self):
        VO = value_object_from_entity(LineItem)
        vo = VO(product_id="P1", price=9.99, quantity=2)
        d = vo.to_dict()

        assert d["product_id"] == "P1"
        assert d["price"] == 9.99
        assert d["quantity"] == 2

    def test_optional_fields_preserved(self):
        VO = value_object_from_entity(Invoice)
        vo = VO(amount=50.0)
        assert vo.note is None

    def test_required_vo_field_preserved(self, test_domain):
        test_domain.register(Cart)
        test_domain.register(LineItem)
        test_domain.register(ShippingDetail)
        test_domain.init(traverse=False)

        VO = value_object_from_entity(ShippingDetail)

        field_info = VO.model_fields["address"]
        assert field_info.is_required()

        vo = VO.from_dict(
            {"tracking_number": "T1", "address": {"street": "1st Ave", "city": "NYC"}}
        )
        assert vo.address.street == "1st Ave"

    def test_optional_vo_field_preserved(self, test_domain):
        test_domain.register(Cart)
        test_domain.register(LineItem)
        test_domain.register(ShippingDetail)
        test_domain.init(traverse=False)

        VO = value_object_from_entity(Delivery)

        vo = VO(destination="Warehouse")
        assert vo.address is None

    def test_field_with_callable_default(self):
        VO = value_object_from_entity(TimestampedEntity)

        vo = VO(label="test")
        assert vo.label == "test"
        assert vo.created_at is not None

    def test_recursive_has_one(self, test_domain):
        test_domain.register(Cart)
        test_domain.register(LineItem)
        test_domain.register(ShippingDetail)
        test_domain.init(traverse=False)

        VO = value_object_from_entity(Cart)
        vo = VO.from_dict(
            {
                "customer_id": "C1",
                "shipping": {
                    "tracking_number": "T1",
                    "address": {"street": "123 Main", "city": "NYC"},
                },
            }
        )

        assert isinstance(vo.shipping, ValueObject)
        assert vo.shipping.tracking_number == "T1"

    def test_recursive_has_many(self, test_domain):
        test_domain.register(Cart)
        test_domain.register(LineItem)
        test_domain.register(ShippingDetail)
        test_domain.init(traverse=False)

        VO = value_object_from_entity(Cart)
        vo = VO.from_dict(
            {
                "customer_id": "C1",
                "items": [
                    {"product_id": "P1", "price": 9.99, "quantity": 2},
                    {"product_id": "P2", "price": 4.5, "quantity": 1},
                ],
            }
        )

        assert all(isinstance(item, ValueObject) for item in vo.items)
        assert [item.product_id for item in vo.items] == ["P1", "P2"]

    def test_vo_with_embedded_value_object(self, test_domain):
        test_domain.register(Cart)
        test_domain.register(LineItem)
        test_domain.register(ShippingDetail)
        test_domain.init(traverse=False)

        VO = value_object_from_entity(ShippingDetail)

        vo = VO.from_dict(
            {
                "tracking_number": "TRACK123",
                "address": {"street": "123 Main", "city": "NYC"},
            }
        )
        assert vo.tracking_number == "TRACK123"
        assert vo.address.street == "123 Main"


class TestValueObjectFromEntityField:
    def test_inline_usage_in_command(self, test_domain):

        test_domain.register(Cart)
        test_domain.register(LineItem)
        test_domain.register(ShippingDetail)
        test_domain.register(CreateCart)
        test_domain.init(traverse=False)

        cmd = CreateCart.from_dict(
            {
                "cart_id": "C1",
                "items": [{"product_id": "P1", "price": 10.0, "quantity": 1}],
            }
        )
        assert len(cmd.items) == 1
        assert cmd.items[0].product_id == "P1"
        assert isinstance(cmd.items[0], ValueObject)

    def test_field_produces_same_shape_as_manual_vo(self, test_domain):

        test_domain.register(Cart)
        test_domain.register(LineItem)
        test_domain.register(ShippingDetail)
        test_domain.register(CmdA)
        test_domain.register(CmdB)
        test_domain.init(traverse=False)

        data = [{"product_id": "P1", "price": 5.0, "quantity": 3}]

        cmd_a = CmdA.from_dict({"items": data})
        cmd_b = CmdB.from_dict({"items": data})

        assert cmd_a.items[0].to_dict() == cmd_b.items[0].to_dict()


class TestUnresolvedAssociationTarget:
    def test_has_one_with_string_target_raises(self):

        with pytest.raises(IncorrectUsageError) as exc:
            value_object_from_entity(Notebook)

        message = str(exc.value)
        assert "Notebook.note" in message
        assert "'Note'" in message
        assert "Pass the class itself to HasOne" in message
        assert "project after domain.init()" in message

    def test_has_many_with_string_target_raises(self):

        with pytest.raises(IncorrectUsageError) as exc:
            value_object_from_entity(Article)

        message = str(exc.value)
        assert "Article.tags" in message
        assert "'Tag'" in message
        assert "Pass the class itself to HasMany" in message
        assert "project after domain.init()" in message

    def test_value_object_from_entity_field_with_string_target_raises(self):

        with pytest.raises(IncorrectUsageError) as exc:
            ValueObjectFromEntity(Journal)

        message = str(exc.value)
        assert "Journal.entry" in message
        assert "'Entry'" in message
        assert "Pass the class itself to HasOne" in message

    def test_string_target_on_nested_entity_raises(self):

        with pytest.raises(IncorrectUsageError) as exc:
            value_object_from_entity(Library)

        message = str(exc.value)
        assert "Shelf.books" in message
        assert "'Book'" in message

    def test_value_object_field_with_string_target_raises(self):

        with pytest.raises(IncorrectUsageError) as exc:
            value_object_from_entity(Warehouse)

        message = str(exc.value)
        assert "Warehouse.address" in message
        assert "'Address'" in message
        assert "Pass the class itself to ValueObject" in message
        assert "project after domain.init()" in message

    def test_excluded_string_target_does_not_raise(self):

        VO = value_object_from_entity(Diary, exclude={"page"})

        assert "page" not in VO.model_fields
        assert VO(title="Mine").title == "Mine"

    def test_string_targets_project_after_domain_init(self, test_domain):

        test_domain.register(Ledger)
        test_domain.register(Memo)
        test_domain.register(LedgerLine)
        test_domain.init(traverse=False)

        VO = value_object_from_entity(Ledger)
        vo = VO.from_dict(
            {"title": "Q1", "memo": {"text": "checked"}, "lines": [{"amount": 5.0}]}
        )

        assert isinstance(vo.memo, ValueObject)
        assert vo.memo.text == "checked"
        assert len(vo.lines) == 1
        assert isinstance(vo.lines[0], ValueObject)
        assert vo.lines[0].amount == 5.0


class TestFromValueObject:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Cart)
        test_domain.register(LineItem)
        test_domain.register(ShippingDetail)
        test_domain.register(Invoice)
        test_domain.init(traverse=False)

    def test_basic_round_trip(self):
        VO = value_object_from_entity(LineItem)
        vo = VO(product_id="P1", price=9.99, quantity=2)

        entity = LineItem.from_value_object(vo)

        assert isinstance(entity, LineItem)
        assert entity.product_id == "P1"
        assert entity.price == 9.99
        assert entity.quantity == 2

    def test_round_trip_with_optional_fields(self):
        VO = value_object_from_entity(Invoice)
        vo = VO(invoice_number="INV-001", amount=100.0)

        entity = Invoice.from_value_object(vo)

        assert isinstance(entity, Invoice)
        assert entity.invoice_number == "INV-001"
        assert entity.amount == 100.0
        assert entity.note is None

    def test_entity_to_vo_to_entity(self):
        VO = value_object_from_entity(LineItem)

        original = LineItem(product_id="P1", price=15.0, quantity=5)
        vo = VO(**original.to_dict())
        restored = LineItem.from_value_object(vo)

        assert restored.product_id == original.product_id
        assert restored.price == original.price
        assert restored.quantity == original.quantity

    def test_list_conversion(self):
        VO = value_object_from_entity(LineItem)

        vos = [
            VO(product_id="P1", price=10.0, quantity=1),
            VO(product_id="P2", price=20.0, quantity=2),
        ]

        entities = [LineItem.from_value_object(vo) for vo in vos]

        assert len(entities) == 2
        assert all(isinstance(e, LineItem) for e in entities)
        assert entities[0].product_id == "P1"
        assert entities[1].product_id == "P2"


class TestFactEventRefactoring:
    def test_fact_event_with_entity_children(self, test_domain):

        test_domain.register(Product)
        test_domain.register(Tag)
        test_domain.init(traverse=False)

        with test_domain.domain_context():
            product = Product(name="Widget", price=9.99)
            product.add_tags(Tag(label="sale"))
            test_domain.repository_for(Product).add(product)

            category = Product.meta_.stream_category
            [message] = test_domain.event_store.read(f"{category}-fact-{product.id}")
            fact_event = message.to_domain_object()

        [tag] = fact_event.tags
        assert isinstance(tag, ValueObject)
        assert tag.label == "sale"

    def test_fact_event_with_callable_default(self, test_domain):

        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert hasattr(Order, "_fact_event_cls")
        fact_cls = Order._fact_event_cls
        assert "ordered_at" in fact_cls.model_fields

        finfo = fact_cls.model_fields["ordered_at"]
        assert finfo.default_factory is not None


class Color(Enum):
    RED = "red"
    GREEN = "green"
    BLUE = "blue"


class Season(Enum):
    SPRING = datetime(2024, 3, 1)
    AUTUMN = datetime(2024, 9, 1)


class Room(Entity):
    opens: time = field(choices=[time(9), time(11)])
    day: date = field(choices=[date(2024, 5, 1), date(2024, 6, 1)])
    length: timedelta = field(choices=[timedelta(hours=1), timedelta(hours=2)])
    price: Decimal = field(choices=[Decimal("1.50"), Decimal("2.00")])
    starts_at: datetime = field(
        choices=[datetime(2024, 6, 1, 9, tzinfo=UTC), datetime(2024, 6, 1, tzinfo=UTC)]
    )
    code: UUID = field(choices=[UUID(int=1), UUID(int=2)])
    seal: bytes = field(choices=[b"\x00\xff", b"wax"])
    color: Color = field(choices=[Color.RED, Color.BLUE])
    badge: UUID | None = field(choices=[UUID(int=3), UUID(int=4)], unique=True)


ROOM = {
    "opens": time(11),
    "day": date(2024, 6, 1),
    "length": timedelta(hours=2),
    "price": Decimal("2.00"),
    "starts_at": datetime(2024, 6, 1, 9, tzinfo=UTC),
    "code": UUID(int=2),
    "seal": b"\x00\xff",
    "color": Color.BLUE,
    "badge": UUID(int=4),
}


class TestFieldsWithChoices:
    @pytest.fixture(autouse=True)
    def room(self, test_domain):
        class Building(Aggregate):
            name: String()

        test_domain.register(Building)
        test_domain.register(Room, part_of=Building)
        test_domain.init(traverse=False)
        return Room(**ROOM)

    @pytest.mark.parametrize("name", ROOM)
    def test_each_field_reads_the_text_of_the_entity(self, room, name):
        room_vo = value_object_from_entity(Room, exclude={"id"})
        payload = json.loads(json.dumps(room.to_dict()))

        # Only the field under test carries text, so each type fails alone.
        vo = room_vo(**{**ROOM, name: payload[name]})

        assert getattr(vo, name) == ROOM[name]
        assert type(getattr(vo, name)) is type(ROOM[name])

    @pytest.mark.parametrize(
        ("name", "text"),
        [
            ("opens", "10:00:00"),
            ("day", "2024-07-01"),
            ("length", "PT3H"),
            ("price", "3.00"),
            ("starts_at", "2024-06-02T00:00:00+00:00"),
            ("code", "00000000-0000-0000-0000-000000000009"),
            ("seal", "aW5r"),
            ("color", "green"),
            ("badge", "00000000-0000-0000-0000-000000000009"),
        ],
    )
    def test_text_outside_the_choices_raises_on_the_field(self, name, text):
        room_vo = value_object_from_entity(Room, exclude={"id"})

        with pytest.raises(ValidationError) as exc:
            room_vo(**{**ROOM, name: text})

        assert list(exc.value.messages) == [name]

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("2024-06-01T09:00:00", datetime(2024, 6, 1, 9, tzinfo=UTC)),
            ("2024-06-01T14:53:28+05:53:28", datetime(2024, 6, 1, 9, tzinfo=UTC)),
        ],
        ids=["no-offset", "seconds-in-the-offset"],
    )
    def test_a_datetime_reads_the_same_text_as_on_the_entity(self, text, expected):
        room_vo = value_object_from_entity(Room, exclude={"id"})

        for element_cls in (Room, room_vo):
            starts_at = element_cls(**{**ROOM, "starts_at": text}).starts_at

            assert starts_at == expected
            assert starts_at.utcoffset() == timedelta(0)

    def test_a_status_over_naive_datetimes_keeps_its_value(self, test_domain):
        class Planting(Aggregate):
            season = Status(Season)

        test_domain.register(Planting)
        test_domain.init(traverse=False)
        planting_vo = value_object_from_entity(Planting, exclude={"id"})

        assert Planting(season=Season.SPRING.value).season == datetime(2024, 3, 1)
        assert planting_vo(season=Season.SPRING.value).season == datetime(2024, 3, 1)


type OpeningTime = Annotated[time, field(choices=[time(9), time(11)])]
type Holiday = Annotated[date, field(choices=[date(2024, 12, 25), date(2025, 1, 1)])]
type Shift = Annotated[
    timedelta, field(choices=[timedelta(hours=-1), timedelta(hours=2)])
]
type Fare = Annotated[Decimal, field(choices=[Decimal("1.50"), Decimal("2.00")])]


class Branch(Aggregate):
    opens: list[OpeningTime]
    closed_on: list[Holiday]
    shifts: list[Shift]
    fares: list[Fare]
    holidays = List(content_type=Date(choices=[date(2024, 12, 25), date(2025, 1, 1)]))
    prices = List(content_type=DecimalField(choices=[Decimal("2.00")]))
    starts = List(content_type=DateTime(choices=[datetime(2025, 1, 1, 9)]))
    levels = List(content_type=List(content_type=Integer(choices=[1, 2])))
    zones: set[Holiday]
    rates: dict[str, Fare]


BRANCH = {
    "opens": [time(11), time(9)],
    "closed_on": [date(2025, 1, 1)],
    "shifts": [timedelta(hours=2), timedelta(hours=-1)],
    "fares": [Decimal("2.00")],
    "holidays": [date(2025, 1, 1)],
    "prices": [Decimal("2.00")],
    "starts": [datetime(2025, 1, 1, 9, tzinfo=UTC)],
    "levels": [[1, 2], [2]],
    "zones": {date(2025, 1, 1)},
    "rates": {"adult": Decimal("2.00")},
}


class TestItemsWithChoices:
    @pytest.fixture(autouse=True)
    def branch(self, test_domain):
        test_domain.register(Branch)
        test_domain.init(traverse=False)
        return Branch(**BRANCH)

    @pytest.mark.parametrize("name", BRANCH)
    def test_each_field_reads_the_text_of_the_aggregate(self, branch, name):
        branch_vo = value_object_from_entity(Branch, exclude={"id"})
        payload = json.loads(json.dumps(branch.to_dict()))

        vo = branch_vo(**{**BRANCH, name: payload[name]})

        assert getattr(vo, name) == BRANCH[name]

    @pytest.mark.parametrize(
        ("name", "value", "expected"),
        [
            ("levels", [["1"]], [[1]]),
            ("prices", ["2.0"], [Decimal("2.00")]),
            ("starts", ["2025-01-01T09:00:00"], BRANCH["starts"]),
        ],
    )
    def test_another_text_of_an_item_reads_as_on_the_aggregate(
        self, name, value, expected
    ):
        branch_vo = value_object_from_entity(Branch, exclude={"id"})

        for element_cls in (Branch, branch_vo):
            held = getattr(element_cls(**{**BRANCH, name: value}), name)

            assert held == expected
            assert str(held) == str(expected)

    @pytest.mark.parametrize(
        ("name", "text"),
        [
            ("holidays", "2025-07-01"),
            ("prices", "3.00"),
            ("starts", "2025-01-02T09:00:00+00:00"),
        ],
    )
    def test_the_text_of_an_item_outside_the_choices_raises(self, name, text):
        branch_vo = value_object_from_entity(Branch, exclude={"id"})

        with pytest.raises(ValidationError) as exc:
            branch_vo(**{**BRANCH, name: [text]})

        assert list(exc.value.messages) == [name]


class Lamp(Enum):
    OFF = 0
    ON = 1


class Term(Enum):
    SPRING = datetime(2025, 3, 1, tzinfo=UTC)
    AUTUMN = datetime(2025, 9, 1, tzinfo=UTC)


class TestStatusItems:
    @pytest.mark.parametrize(
        ("name", "value", "text"),
        [("lamps", [1], ["1"]), ("rows", [[1]], [["1"]])],
        ids=["flat", "nested"],
    )
    def test_a_copy_refuses_the_text_that_the_aggregate_refuses(
        self, test_domain, name, value, text
    ):
        class Panel(Aggregate):
            lamps = List(content_type=Status(Lamp))
            rows = List(content_type=List(content_type=Status(Lamp)))

        class WallPanel(Panel):
            wall: str | None = None

        test_domain.register(Panel)
        test_domain.register(WallPanel)
        test_domain.init(traverse=False)
        panel_vo, wall_panel_vo = (
            value_object_from_entity(cls, exclude={"id"}) for cls in (Panel, WallPanel)
        )

        for element_cls in (Panel, panel_vo, WallPanel, wall_panel_vo):
            assert getattr(element_cls(**{name: value}), name) == value
            with pytest.raises(ValidationError) as exc:
                element_cls(**{name: text})
            assert list(exc.value.messages) == [name]

    def test_a_copy_refuses_the_naive_datetimes_that_the_aggregate_refuses(
        self, test_domain
    ):
        class Garden(Aggregate):
            seasons = List(content_type=Status(Season))

        test_domain.register(Garden)
        test_domain.init(traverse=False)
        garden_vo = value_object_from_entity(Garden, exclude={"id"})

        for element_cls in (Garden, garden_vo):
            with pytest.raises(ValidationError) as exc:
                element_cls(seasons=[Season.SPRING.value])
            assert list(exc.value.messages) == ["seasons"]

    def test_a_copy_reads_the_text_of_aware_datetimes_as_the_aggregate_does(
        self, test_domain
    ):
        class Course(Aggregate):
            terms = List(content_type=Status(Term))

        test_domain.register(Course)
        test_domain.init(traverse=False)

        for element_cls in (Course, value_object_from_entity(Course, exclude={"id"})):
            course = element_cls(terms=["2025-09-01T00:00:00+00:00"])
            assert course.terms == [Term.AUTUMN.value]
