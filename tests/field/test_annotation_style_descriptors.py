"""An annotation-style ``ValueObject``, ``HasMany``, ``HasOne`` or ``Reference`` must move into ``vars(cls)``.

The descriptor protocol breaks when such a field stays only in ``__annotations__``.
"""

from protean import Aggregate, Entity, ValueObject
from protean.fields import HasMany, HasOne, String
from protean.fields import ValueObject as ValueObjectField
from protean.fields.association import Association
from protean.utils.reflection import (
    declared_fields,
)


class EmailAddress(ValueObject):
    address = String(max_length=254, required=True)


class Profile(ValueObject):
    first_name = String(max_length=50, required=True)
    last_name = String(max_length=50)


class GeoCoordinates(ValueObject):
    latitude: float
    longitude: float


class Address(Entity, part_of="Order"):
    street = String(max_length=100, required=True)
    city = String(max_length=50)


class ShippingInfo(Entity, part_of="OrderWithShipping"):
    method = String(max_length=30, required=True)


class Customer(Aggregate):
    name = String(max_length=50, required=True)
    email: ValueObjectField(EmailAddress)


class CustomerWithRequiredEmail(Aggregate):
    name = String(max_length=50, required=True)
    email: ValueObjectField(EmailAddress, required=True)


class CustomerWithProfile(Aggregate):
    name = String(max_length=50, required=True)
    profile: ValueObjectField(Profile)


class CustomerWithEmailAndProfile(Aggregate):
    name = String(max_length=50, required=True)
    email: ValueObjectField(EmailAddress)
    profile = ValueObjectField(Profile)


class CustAssign(Aggregate):
    name = String(max_length=50, required=True)
    email = ValueObjectField(EmailAddress)


class CustAnnot(Aggregate):
    name = String(max_length=50, required=True)
    email: ValueObjectField(EmailAddress)


class Order(Aggregate):
    name = String(max_length=50, required=True)
    items: HasMany(Address)


class AddressAssign(Entity, part_of="OrderAssign"):
    street = String(max_length=100, required=True)


class AddressAnnot(Entity, part_of="OrderAnnot"):
    street = String(max_length=100, required=True)


class OrderAssign(Aggregate):
    name = String(max_length=50, required=True)
    items = HasMany(AddressAssign)


class OrderAnnot(Aggregate):
    name = String(max_length=50, required=True)
    items: HasMany(AddressAnnot)


class OrderWithShipping(Aggregate):
    name = String(max_length=50, required=True)
    shipping: HasOne(ShippingInfo)


class Location(ValueObject):
    city = String(max_length=50, required=True)
    coordinates: ValueObjectField(GeoCoordinates)


class LocAssign(ValueObject):
    city = String(max_length=50, required=True)
    coordinates = ValueObjectField(GeoCoordinates)


class LocAnnot(ValueObject):
    city = String(max_length=50, required=True)
    coordinates: ValueObjectField(GeoCoordinates)


class TestAnnotationStyleValueObjectOnAggregate:
    def test_annotation_style_vo_descriptor_instantiation(self, test_domain):
        test_domain.register(CustomerWithRequiredEmail)
        test_domain.register(EmailAddress)
        test_domain.init(traverse=False)

        email = EmailAddress(address="alice@example.com")
        customer = CustomerWithRequiredEmail(name="Alice", email=email)

        assert customer.email is not None
        assert isinstance(customer.email, EmailAddress)
        assert customer.email.address == "alice@example.com"

    def test_annotation_style_vo_optional(self, test_domain):
        test_domain.register(CustomerWithProfile)
        test_domain.register(Profile)
        test_domain.init(traverse=False)

        customer = CustomerWithProfile(name="Bob")
        assert customer.profile is None

        profile = Profile(first_name="Bob")
        customer2 = CustomerWithProfile(name="Bob", profile=profile)
        assert customer2.profile.first_name == "Bob"

    def test_annotation_style_vo_in_declared_fields(self, test_domain):
        test_domain.register(Customer)
        test_domain.register(EmailAddress)
        test_domain.init(traverse=False)

        df = declared_fields(Customer)
        assert "email" in df

    def test_annotation_style_vo_stores_flattened_columns(self, test_domain):
        test_domain.register(Customer)
        test_domain.register(EmailAddress)
        test_domain.init(traverse=False)

        email = EmailAddress(address="test@example.com")
        customer = Customer(name="Test", email=email)

        model_cls = test_domain.repository_for(Customer)._dao.database_model_cls
        assert model_cls._entity_to_dict(customer)["email_address"] == (
            "test@example.com"
        )
        assert "email_address" not in customer.__dict__

    def test_annotation_style_vo_to_dict(self, test_domain):
        test_domain.register(Customer)
        test_domain.register(EmailAddress)
        test_domain.init(traverse=False)

        email = EmailAddress(address="test@example.com")
        customer = Customer(name="Test", email=email)

        d = customer.to_dict()
        assert "email" in d
        assert d["email"]["address"] == "test@example.com"

    def test_annotation_style_vo_equivalence_with_assignment(self, test_domain):
        test_domain.register(CustAssign)
        test_domain.register(CustAnnot)
        test_domain.register(EmailAddress)
        test_domain.init(traverse=False)

        email = EmailAddress(address="test@example.com")

        c1 = CustAssign(name="Test", email=email)
        c2 = CustAnnot(name="Test", email=email)

        assert c1.email.address == c2.email.address
        assert "email" in declared_fields(CustAssign)
        assert "email" in declared_fields(CustAnnot)


class TestAnnotationStyleHasManyOnAggregate:
    def test_annotation_style_has_many_instantiation(self, test_domain):
        test_domain.register(Order)
        test_domain.register(Address)
        test_domain.init(traverse=False)

        addr = Address(street="123 Main St", city="NY")
        order = Order(name="Order1", items=[addr])

        assert len(order.items) == 1
        assert order.items[0].street == "123 Main St"

    def test_annotation_style_has_many_appends_a_child(self, test_domain):
        test_domain.register(Order)
        test_domain.register(Address)
        test_domain.init(traverse=False)

        order = Order(name="Order1")
        item = Address(street="123 Main St")
        order.items.append(item)

        assert order.items == [item]
        assert item._root is order

    def test_annotation_style_has_many_in_declared_fields(self, test_domain):
        test_domain.register(Order)
        test_domain.register(Address)
        test_domain.init(traverse=False)

        df = declared_fields(Order)
        assert "items" in df
        assert isinstance(df["items"], Association)

    def test_annotation_style_has_many_equivalence_with_assignment(self, test_domain):
        test_domain.register(OrderAssign)
        test_domain.register(AddressAssign)
        test_domain.register(OrderAnnot)
        test_domain.register(AddressAnnot)
        test_domain.init(traverse=False)

        assert "items" in declared_fields(OrderAssign)
        assert "items" in declared_fields(OrderAnnot)


class TestAnnotationStyleHasOneOnAggregate:
    def test_annotation_style_has_one_instantiation(self, test_domain):
        test_domain.register(OrderWithShipping)
        test_domain.register(ShippingInfo)
        test_domain.init(traverse=False)

        shipping = ShippingInfo(method="Express")
        order = OrderWithShipping(name="Order1", shipping=shipping)

        assert order.shipping is not None
        assert order.shipping.method == "Express"

    def test_annotation_style_has_one_in_declared_fields(self, test_domain):
        test_domain.register(OrderWithShipping)
        test_domain.register(ShippingInfo)
        test_domain.init(traverse=False)

        df = declared_fields(OrderWithShipping)
        assert "shipping" in df
        assert isinstance(df["shipping"], Association)


class TestAnnotationStyleMixedDescriptors:
    def test_mixed_styles_on_aggregate(self, test_domain):
        test_domain.register(CustomerWithEmailAndProfile)
        test_domain.register(EmailAddress)
        test_domain.register(Profile)
        test_domain.init(traverse=False)

        email = EmailAddress(address="test@example.com")
        profile = Profile(first_name="Test")
        customer = CustomerWithEmailAndProfile(
            name="Test", email=email, profile=profile
        )

        assert customer.email.address == "test@example.com"
        assert customer.profile.first_name == "Test"

        df = declared_fields(CustomerWithEmailAndProfile)
        assert "email" in df
        assert "profile" in df


class TestAnnotationStyleNestedValueObject:
    def test_annotation_style_nested_vo_instantiation(self):
        loc = Location(
            city="NYC",
            coordinates=GeoCoordinates(latitude=40.7, longitude=-74.0),
        )

        assert loc.city == "NYC"
        assert loc.coordinates.latitude == 40.7
        assert loc.coordinates.longitude == -74.0

    def test_annotation_style_nested_vo_optional(self):
        loc = Location(city="NYC")
        assert loc.coordinates is None

    def test_annotation_style_nested_vo_equivalence(self):
        coords = GeoCoordinates(latitude=40.7, longitude=-74.0)

        l1 = LocAssign(city="NYC", coordinates=coords)
        l2 = LocAnnot(city="NYC", coordinates=coords)

        assert l1.coordinates.latitude == l2.coordinates.latitude
        assert l1.coordinates.longitude == l2.coordinates.longitude

    def test_annotation_style_nested_vo_in_declared_fields(self):
        df = declared_fields(Location)
        assert "city" in df
        assert "coordinates" in df

    def test_annotation_style_nested_vo_to_dict(self):
        loc = Location(
            city="NYC",
            coordinates=GeoCoordinates(latitude=40.7, longitude=-74.0),
        )
        d = loc.to_dict()
        assert d["city"] == "NYC"
        assert d["coordinates"]["latitude"] == 40.7
