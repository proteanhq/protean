from datetime import UTC, datetime

import pytest

from protean import Aggregate, Command, Entity, ValueObject, value_object_from_entity
from protean.exceptions import IncorrectUsageError
from protean.fields import (
    DateTime,
    Float,
    HasMany,
    HasOne,
    Identifier,
    Integer,
    List,
    String,
    ValueObjectFromEntity,
)
from protean.fields import ValueObject as ValueObjectField


class LineItem(Entity):
    product_id: Identifier(required=True)
    price: Float(required=True)
    quantity: Integer(required=True)


class Address(ValueObject):
    street: String(required=True)
    city: String(required=True)


class ShippingDetail(Entity):
    tracking_number: String(required=True)
    address: ValueObjectField(Address, required=True)


class Delivery(Entity):
    destination: String(required=True)
    address: ValueObjectField(Address)


class Invoice(Entity):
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
        test_domain.register(LineItem, part_of=Cart)
        test_domain.register(ShippingDetail, part_of=Cart)
        test_domain.init(traverse=False)

        # Registering LineItem with part_of=Cart adds a cart_id reference field.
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
        test_domain.register(LineItem, part_of=Cart)
        test_domain.register(ShippingDetail, part_of=Cart)
        test_domain.init(traverse=False)

        VO = value_object_from_entity(ShippingDetail)

        field_info = VO.model_fields["address"]
        assert field_info.is_required()

        vo = VO(tracking_number="T1", address={"street": "1st Ave", "city": "NYC"})
        assert vo.address.street == "1st Ave"

    def test_optional_vo_field_preserved(self, test_domain):
        test_domain.register(Cart)
        test_domain.register(LineItem, part_of=Cart)
        test_domain.register(ShippingDetail, part_of=Cart)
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
        test_domain.register(LineItem, part_of=Cart)
        test_domain.register(ShippingDetail, part_of=Cart)
        test_domain.init(traverse=False)

        VO = value_object_from_entity(Cart)
        vo = VO(
            customer_id="C1",
            shipping={
                "tracking_number": "T1",
                "address": {"street": "123 Main", "city": "NYC"},
            },
        )

        assert isinstance(vo.shipping, ValueObject)
        assert vo.shipping.tracking_number == "T1"

    def test_recursive_has_many(self, test_domain):
        test_domain.register(Cart)
        test_domain.register(LineItem, part_of=Cart)
        test_domain.register(ShippingDetail, part_of=Cart)
        test_domain.init(traverse=False)

        VO = value_object_from_entity(Cart)
        vo = VO(
            customer_id="C1",
            items=[
                {"product_id": "P1", "price": 9.99, "quantity": 2},
                {"product_id": "P2", "price": 4.5, "quantity": 1},
            ],
        )

        assert all(isinstance(item, ValueObject) for item in vo.items)
        assert [item.product_id for item in vo.items] == ["P1", "P2"]

    def test_vo_with_embedded_value_object(self, test_domain):
        test_domain.register(Cart)
        test_domain.register(LineItem, part_of=Cart)
        test_domain.register(ShippingDetail, part_of=Cart)
        test_domain.init(traverse=False)

        VO = value_object_from_entity(ShippingDetail)

        vo = VO(
            tracking_number="TRACK123", address={"street": "123 Main", "city": "NYC"}
        )
        assert vo.tracking_number == "TRACK123"
        assert vo.address.street == "123 Main"


class TestValueObjectFromEntityField:
    def test_inline_usage_in_command(self, test_domain):
        class CreateCart(Command, part_of=Cart):
            cart_id: Identifier(identifier=True)
            items: List(content_type=ValueObjectFromEntity(LineItem))

        test_domain.register(Cart)
        test_domain.register(LineItem, part_of=Cart)
        test_domain.register(ShippingDetail, part_of=Cart)
        test_domain.register(CreateCart)
        test_domain.init(traverse=False)

        cmd = CreateCart(
            cart_id="C1",
            items=[{"product_id": "P1", "price": 10.0, "quantity": 1}],
        )
        assert len(cmd.items) == 1
        assert cmd.items[0].product_id == "P1"
        assert isinstance(cmd.items[0], ValueObject)

    def test_field_produces_same_shape_as_manual_vo(self, test_domain):
        ManualVO = value_object_from_entity(LineItem)

        class CmdA(Command, part_of=Cart):
            items: List(content_type=ValueObjectField(ManualVO))

        class CmdB(Command, part_of=Cart):
            items: List(content_type=ValueObjectFromEntity(LineItem))

        test_domain.register(Cart)
        test_domain.register(LineItem, part_of=Cart)
        test_domain.register(ShippingDetail, part_of=Cart)
        test_domain.register(CmdA)
        test_domain.register(CmdB)
        test_domain.init(traverse=False)

        data = [{"product_id": "P1", "price": 5.0, "quantity": 3}]

        cmd_a = CmdA(items=data)
        cmd_b = CmdB(items=data)

        assert cmd_a.items[0].to_dict() == cmd_b.items[0].to_dict()


class TestUnresolvedAssociationTarget:
    def test_has_one_with_string_target_raises(self):
        class Notebook(Aggregate):
            title: String()
            note = HasOne("Note")

        with pytest.raises(IncorrectUsageError) as exc:
            value_object_from_entity(Notebook)

        message = str(exc.value)
        assert "Notebook.note" in message
        assert "'Note'" in message
        assert "Pass the class itself to HasOne" in message
        assert "project after domain.init()" in message

    def test_has_many_with_string_target_raises(self):
        class Article(Aggregate):
            title: String()
            tags = HasMany("Tag")

        with pytest.raises(IncorrectUsageError) as exc:
            value_object_from_entity(Article)

        message = str(exc.value)
        assert "Article.tags" in message
        assert "'Tag'" in message
        assert "Pass the class itself to HasMany" in message
        assert "project after domain.init()" in message

    def test_value_object_from_entity_field_with_string_target_raises(self):
        class Journal(Aggregate):
            title: String()
            entry = HasOne("Entry")

        with pytest.raises(IncorrectUsageError) as exc:
            ValueObjectFromEntity(Journal)

        message = str(exc.value)
        assert "Journal.entry" in message
        assert "'Entry'" in message
        assert "Pass the class itself to HasOne" in message

    def test_string_target_on_nested_entity_raises(self):
        class Shelf(Entity):
            label: String()
            books = HasMany("Book")

        class Library(Aggregate):
            name: String()
            shelf = HasOne(Shelf)

        with pytest.raises(IncorrectUsageError) as exc:
            value_object_from_entity(Library)

        message = str(exc.value)
        assert "Shelf.books" in message
        assert "'Book'" in message

    def test_value_object_field_with_string_target_raises(self):
        class Warehouse(Aggregate):
            name: String()
            address = ValueObjectField("Address")

        with pytest.raises(IncorrectUsageError) as exc:
            value_object_from_entity(Warehouse)

        message = str(exc.value)
        assert "Warehouse.address" in message
        assert "'Address'" in message
        assert "Pass the class itself to ValueObject" in message
        assert "project after domain.init()" in message

    def test_excluded_string_target_does_not_raise(self):
        class Diary(Aggregate):
            title: String()
            page = HasOne("Page")

        VO = value_object_from_entity(Diary, exclude={"page"})

        assert "page" not in VO.model_fields
        assert VO(title="Mine").title == "Mine"

    def test_string_targets_project_after_domain_init(self, test_domain):
        class Ledger(Aggregate):
            title: String()
            memo = HasOne("Memo")
            lines = HasMany("LedgerLine")

        class Memo(Entity, part_of=Ledger):
            text: String()

        class LedgerLine(Entity, part_of=Ledger):
            amount: Float()

        test_domain.register(Ledger)
        test_domain.register(Memo)
        test_domain.register(LedgerLine)
        test_domain.init(traverse=False)

        VO = value_object_from_entity(Ledger)
        vo = VO(title="Q1", memo={"text": "checked"}, lines=[{"amount": 5.0}])

        assert isinstance(vo.memo, ValueObject)
        assert vo.memo.text == "checked"
        assert len(vo.lines) == 1
        assert isinstance(vo.lines[0], ValueObject)
        assert vo.lines[0].amount == 5.0


class TestFromValueObject:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Cart)
        test_domain.register(LineItem, part_of=Cart)
        test_domain.register(ShippingDetail, part_of=Cart)
        test_domain.register(Invoice, part_of=Cart)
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
        class Product(Aggregate, fact_events=True):
            name: String(required=True)
            price: Float(required=True)
            tags = HasMany("Tag")

        class Tag(Entity, part_of=Product):
            label: String(required=True)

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
        class Order(Aggregate, fact_events=True):
            customer_id: Identifier(required=True)
            total: Float(required=True)
            ordered_at: DateTime(default=lambda: datetime.now(UTC))

        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert hasattr(Order, "_fact_event_cls")
        fact_cls = Order._fact_event_cls
        assert "ordered_at" in fact_cls.model_fields

        finfo = fact_cls.model_fields["ordered_at"]
        assert finfo.default_factory is not None
