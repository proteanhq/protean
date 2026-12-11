import copy

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import _ID_FIELD_NAME, BaseEntity
from protean.core.event import BaseEvent
from protean.core.value_object import BaseValueObject
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    ValidationError,
)
from protean.fields import HasMany, Integer, Reference, String, ValueObject


class Order(BaseAggregate):
    name: String(required=True, max_length=50)
    items = HasMany("OrderItem")


class OrderItem(BaseEntity):
    product_name: String(required=True, max_length=100)
    quantity: Integer(min_value=1)


class Address(BaseValueObject):
    street: String(max_length=100)
    city: String(max_length=50)


class Customer(BaseAggregate):
    name: String(required=True, max_length=100)
    address = ValueObject(Address)


class CustomerEvent(BaseEvent):
    name: String(required=True)


class TestEntityInitTemplateDict:
    def test_template_dict_with_descriptor_kwargs(self, test_domain):
        test_domain.register(Customer)
        test_domain.register(Address)
        test_domain.init(traverse=False)

        addr = Address(street="123 Main St", city="Boston")
        customer = Customer({"name": "Alice", "address": addr})
        assert customer.name == "Alice"
        assert customer.address.street == "123 Main St"

    def test_template_dict_with_shadow_kwargs(self, test_domain):
        class Post(BaseAggregate):
            title: String(required=True, max_length=100)
            author = Reference("Author")

        class Author(BaseEntity):
            name: String(required=True, max_length=50)

        test_domain.register(Post)
        test_domain.register(Author, part_of=Post)
        test_domain.init(traverse=False)

        post = Post({"title": "Hello", "author_id": "auth-123"})
        assert post.title == "Hello"
        assert post.author_id == "auth-123"


class TestEntityUpdateData:
    def test_non_dict_positional_arg_raises(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem, part_of=Order)
        test_domain.init(traverse=False)

        order = Order(name="Test")
        with pytest.raises(TypeError) as exc_info:
            order._update_data("not a dict")
        assert str(exc_info.value) == (
            "Positional argument not a dict passed must be a dict. "
            "This argument serves as a template for loading common values."
        )

    def test_validation_error_collection_in_update_data(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem, part_of=Order)
        test_domain.init(traverse=False)

        order = Order(name="Test")
        with pytest.raises(ValidationError):
            order._update_data({"name": "A" * 200})


class TestEntityState:
    def test_state_setter(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem, part_of=Order)
        test_domain.init(traverse=False)

        order = Order(name="Test")
        original_state = order.state_
        order.state_ = original_state
        assert order.state_ is original_state


class TestEntityDeepCopy:
    def test_deepcopy_without_memo(self, test_domain):
        """__deepcopy__ with memo=None."""
        test_domain.register(Order)
        test_domain.register(OrderItem, part_of=Order)
        test_domain.init(traverse=False)

        order = Order(name="Test")
        copied = copy.deepcopy(order)
        assert copied.name == "Test"
        assert copied is not order

    def test_deepcopy_memo_prevents_infinite_loop(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem, part_of=Order)
        test_domain.init(traverse=False)

        order = Order(name="Test")
        memo: dict = {}
        copied1 = order.__deepcopy__(memo)
        copied2 = order.__deepcopy__(memo)
        assert copied1 is copied2

    def test_deepcopy_with_none_pydantic_private(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem, part_of=Order)
        test_domain.init(traverse=False)

        order = Order(name="Test")
        object.__setattr__(order, "__pydantic_private__", None)
        copied = order.__deepcopy__({})
        assert copied is not order
        assert copied.__pydantic_private__ is None


class TestEntityEqualityEdgeCases:
    def test_eq_with_different_type(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem, part_of=Order)
        test_domain.init(traverse=False)

        order = Order(name="Test")
        assert order != "not an entity"
        assert order != 42
        assert order != None

    def test_eq_without_id_field(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem, part_of=Order)
        test_domain.init(traverse=False)

        order1 = Order(name="Test")
        order2 = Order(name="Test")
        saved = getattr(Order, _ID_FIELD_NAME, None)
        try:
            delattr(Order, _ID_FIELD_NAME)
            assert order1 != order2
        finally:
            if saved is not None:
                setattr(Order, _ID_FIELD_NAME, saved)

    def test_hash_without_id_field(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem, part_of=Order)
        test_domain.init(traverse=False)

        order = Order(name="Test")
        saved = getattr(Order, _ID_FIELD_NAME, None)
        try:
            delattr(Order, _ID_FIELD_NAME)
            assert hash(order) == id(order)
        finally:
            if saved is not None:
                setattr(Order, _ID_FIELD_NAME, saved)

    def test_str_without_id_field(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem, part_of=Order)
        test_domain.init(traverse=False)

        order = Order(name="Test")
        saved = getattr(Order, _ID_FIELD_NAME, None)
        try:
            delattr(Order, _ID_FIELD_NAME)
            assert str(order) == "Order object"
        finally:
            if saved is not None:
                setattr(Order, _ID_FIELD_NAME, saved)


class TestEntityRaiseMismatchedEvent:
    def test_raise_mismatched_event_from_child_entity(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem, part_of=Order)
        test_domain.register(Customer)
        test_domain.register(CustomerEvent, part_of=Customer)
        test_domain.init(traverse=False)

        order = Order(name="Test")
        item = OrderItem(product_name="Widget", quantity=1)
        order.add_items(item)

        # CustomerEvent belongs to Customer, so OrderItem cannot raise it.
        with pytest.raises(ConfigurationError, match="not associated"):
            item.raise_(CustomerEvent(name="Wrong"))


class TestEntityPartOfRequired:
    def test_entity_without_part_of_raises(self, test_domain):
        class StandaloneEntity(BaseEntity):
            name: String()

        with pytest.raises(IncorrectUsageError, match="needs to be associated"):
            test_domain.register(StandaloneEntity)
            test_domain.init(traverse=False)


class Region(BaseAggregate):
    name: String(required=True, max_length=100)


class Store(BaseAggregate):
    name: String(required=True, max_length=100)
    region = Reference(Region, required=True)


class Warehouse(BaseAggregate):
    name: String(required=True, max_length=100)
    region = Reference(Region, required=False)


class Country(BaseAggregate):
    name: String(required=True, max_length=50)


class City(BaseEntity):
    name: String(required=True, max_length=100)
    country = Reference(Country, required=True)


class Province(BaseEntity):
    name: String(required=True, max_length=100)
    country = Reference(Country, required=False)


class BillingAddress(BaseValueObject):
    street: String(max_length=200)
    city: String(max_length=100)


class BillingCustomer(BaseAggregate):
    name: String(required=True, max_length=100)
    billing = ValueObject(BillingAddress, required=True)


class Employee(BaseAggregate):
    name: String(required=True, max_length=100)
    home = ValueObject(BillingAddress, required=False)


class TestShadowFieldPriorityOnAggregates:
    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        test_domain.register(Region)
        test_domain.register(Store)
        test_domain.register(Warehouse)
        test_domain.register(Country)
        test_domain.register(City, part_of=Country)
        test_domain.register(Province, part_of=Country)
        test_domain.register(BillingAddress)
        test_domain.register(BillingCustomer)
        test_domain.register(Employee)
        test_domain.init(traverse=False)

    def test_construct_aggregate_with_shadow_field_kwarg(self, test_domain):
        store = Store(name="Main Store", region_id="region-1")
        assert store.name == "Main Store"
        assert store.region_id == "region-1"

    def test_construct_aggregate_with_descriptor_kwarg(self, test_domain):
        region = Region(name="Northeast")
        store = Store(name="Main Store", region=region)
        assert store.name == "Main Store"
        assert store.region == region
        assert store.region_id == region.id

    def test_shadow_field_satisfies_required_reference(self, test_domain):
        store = Store(name="Main Store", region_id="region-abc")
        assert store.region_id == "region-abc"

    def test_missing_required_reference_and_shadow_raises(self, test_domain):
        with pytest.raises(ValidationError) as exc_info:
            Store(name="Store without region")
        assert "region" in exc_info.value.messages

    def test_optional_reference_without_shadow_or_descriptor(self, test_domain):
        warehouse = Warehouse(name="Warehouse A")
        assert warehouse.region_id is None


class TestShadowFieldPriorityOnEntities:
    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        test_domain.register(Region)
        test_domain.register(Store)
        test_domain.register(Warehouse)
        test_domain.register(Country)
        test_domain.register(City, part_of=Country)
        test_domain.register(Province, part_of=Country)
        test_domain.register(BillingAddress)
        test_domain.register(BillingCustomer)
        test_domain.register(Employee)
        test_domain.init(traverse=False)

    def test_construct_entity_with_shadow_field_kwarg(self, test_domain):
        city = City(name="Boston", country_id="country-1")
        assert city.name == "Boston"
        assert city.country_id == "country-1"

    def test_construct_entity_with_descriptor_kwarg(self, test_domain):
        country = Country(name="USA")
        city = City(name="Boston", country=country)
        assert city.country == country
        assert city.country_id == country.id

    def test_shadow_field_satisfies_required_reference_on_entity(self, test_domain):
        city = City(name="Boston", country_id="country-xyz")
        assert city.country_id == "country-xyz"

    def test_missing_required_reference_on_entity_raises(self, test_domain):
        with pytest.raises(ValidationError) as exc_info:
            City(name="Orphan City")
        assert "country" in exc_info.value.messages

    def test_optional_reference_on_entity_without_value(self, test_domain):
        province = Province(name="Manitoba", country_id=None)
        assert province.country_id is None


class TestShadowFieldInTemplateDicts:
    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        test_domain.register(Region)
        test_domain.register(Store)
        test_domain.register(BillingAddress)
        test_domain.register(BillingCustomer)
        test_domain.init(traverse=False)

    def test_shadow_kwarg_via_template_dict(self, test_domain):
        store = Store({"name": "Branch", "region_id": "region-tmpl"})
        assert store.name == "Branch"
        assert store.region_id == "region-tmpl"

    def test_descriptor_kwarg_via_template_dict(self, test_domain):
        region = Region(name="South")
        store = Store({"name": "Branch", "region": region})
        assert store.region == region

    def test_regular_kwarg_overrides_template(self, test_domain):
        store = Store(
            {"name": "Template Name", "region_id": "r1"},
            name="Kwarg Name",
        )
        assert store.name == "Kwarg Name"


class TestValueObjectShadowFieldsSatisfyRequired:
    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        test_domain.register(BillingAddress)
        test_domain.register(BillingCustomer)
        test_domain.register(Employee)
        test_domain.init(traverse=False)

    def test_vo_shadow_fields_satisfy_required_vo(self, test_domain):
        customer = BillingCustomer(
            name="Alice",
            billing_street="123 Main St",
            billing_city="Boston",
        )
        assert customer.name == "Alice"
        assert customer.billing.street == "123 Main St"
        assert customer.billing.city == "Boston"

    def test_vo_descriptor_directly(self, test_domain):
        addr = BillingAddress(street="456 Oak Ave", city="Cambridge")
        customer = BillingCustomer(name="Bob", billing=addr)
        assert customer.billing.street == "456 Oak Ave"

    def test_missing_required_vo_raises(self, test_domain):
        with pytest.raises(ValidationError) as exc_info:
            BillingCustomer(name="Charlie")
        assert "billing" in exc_info.value.messages

    def test_optional_vo_without_value(self, test_domain):
        emp = Employee(name="Dave")
        assert emp.home is None


class ShippingAddress(BaseValueObject):
    line1: String(max_length=200)
    zip_code: String(max_length=10)


class Vendor(BaseAggregate):
    name: String(required=True, max_length=100)


class PurchaseOrder(BaseAggregate):
    description: String(max_length=200)
    vendor = Reference(Vendor, required=True)
    shipping = ValueObject(ShippingAddress, required=True)


class TestMixedRequiredVoAndReference:
    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        test_domain.register(ShippingAddress)
        test_domain.register(Vendor)
        test_domain.register(PurchaseOrder)
        test_domain.init(traverse=False)

    def test_both_satisfied_by_shadow_kwargs(self, test_domain):
        po = PurchaseOrder(
            description="Office Supplies",
            vendor_id="vendor-1",
            shipping_line1="100 Warehouse Rd",
            shipping_zip_code="02139",
        )
        assert po.vendor_id == "vendor-1"
        assert po.shipping.line1 == "100 Warehouse Rd"

    def test_missing_reference_raises_even_when_vo_present(self, test_domain):
        with pytest.raises(ValidationError) as exc_info:
            PurchaseOrder(
                description="Partial",
                shipping_line1="100 Warehouse Rd",
                shipping_zip_code="02139",
            )
        assert "vendor" in exc_info.value.messages

    def test_missing_vo_raises_even_when_reference_present(self, test_domain):
        with pytest.raises(ValidationError) as exc_info:
            PurchaseOrder(
                description="Partial",
                vendor_id="vendor-1",
            )
        assert "shipping" in exc_info.value.messages


class TestModelPostInitContextKwargs:
    # ``_owner``, ``_root`` and ``_version`` are internal arguments of repository
    # hydration and child entity construction.

    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem, part_of=Order)
        test_domain.init(traverse=False)

    def test_version_kwarg_restored_in_model_post_init(self, test_domain):
        order = Order(name="Versioned Order", _version=5)
        assert order._version == 5

    def test_owner_kwarg_restored_in_model_post_init(self, test_domain):
        parent = Order(name="Parent Order")
        item = OrderItem(product_name="Widget", quantity=1, _owner=parent)
        assert item._owner is parent

    def test_root_kwarg_restored_in_model_post_init(self, test_domain):
        root = Order(name="Root Order")
        item = OrderItem(product_name="Widget", quantity=1, _root=root)
        assert item._root is root

    def test_all_context_kwargs_together(self, test_domain):
        root = Order(name="Root")
        parent = Order(name="Parent")
        item = OrderItem(
            product_name="Widget",
            quantity=1,
            _owner=parent,
            _root=root,
            _version=3,
        )
        assert item._owner is parent
        assert item._root is root
        assert item._version == 3
