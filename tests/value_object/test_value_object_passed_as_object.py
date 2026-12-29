"""A value object field takes its value only as an object.

A flattened keyword or attribute such as ``shipping_address_city`` raises. The
database model still stores the value object as one column per inner field.
"""

import datetime

import pytest

from protean import Aggregate, Entity, Index, ValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import String, field
from protean.fields import ValueObject as ValueObjectField
from protean.fields.embedded import embedded_value_object_cls, stored_columns
from protean.utils.outbox import Outbox
from protean.utils.reflection import attributes


class Address(ValueObject):
    city: str | None = field(max_length=50, default=None)
    country: str | None = "IN"


class Email(ValueObject):
    address: str | None = field(max_length=254, default=None)


class Phone(ValueObject):
    country_code: str | None = field(max_length=4, default=None)
    number: str | None = field(max_length=15, default=None)


class Order(Aggregate):
    shipping_address: Address | None = None
    shipping_address_note: str | None = field(max_length=50, default=None)
    lines: list["OrderLine"] = field(default_factory=list)


class OrderLine(Entity, part_of=Order):
    sku: str | None = field(max_length=20, default=None)
    return_address: Address | None = None


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)
    billing_address: Address | None = None


class Post(Aggregate):
    title: str | None = field(max_length=50, default=None)


class Comment(Aggregate):
    text: str | None = field(max_length=50, default=None)
    post_id: str | None = None


class Account(Aggregate):
    email: Email = field(unique=True)


class Member(Aggregate):
    email: Email | None = field(unique=True, default=None)


class Contact(Aggregate):
    phone: Phone = field(unique=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element_cls in (
        Address,
        Email,
        Phone,
        Order,
        OrderLine,
        Customer,
        Post,
        Comment,
        Account,
        Member,
        Contact,
    ):
        test_domain.register(element_cls)
    test_domain.init(traverse=False)


class TestConstructor:
    def test_flattened_keyword_of_an_annotated_value_object_raises(self):
        with pytest.raises(ValidationError) as exc:
            Order(shipping_address_city="Pune")

        assert exc.value.messages == {
            "shipping_address_city": ["Pass shipping_address=Address(...) instead"]
        }

    def test_flattened_keyword_on_a_child_entity_raises(self):
        with pytest.raises(ValidationError) as exc:
            OrderLine(sku="A1", return_address_city="Pune")

        assert exc.value.messages == {
            "return_address_city": ["Pass return_address=Address(...) instead"]
        }

    def test_flattened_keyword_beside_the_value_object_on_a_child_entity_raises(
        self,
    ):
        with pytest.raises(ValidationError) as exc:
            OrderLine(
                sku="A1",
                return_address=Address(city="Pune"),
                return_address_city="Goa",
            )

        assert exc.value.messages == {
            "return_address_city": ["Pass return_address=Address(...) instead"]
        }

    def test_declared_field_that_starts_with_a_value_object_name_is_accepted(self):
        order = Order(
            shipping_address=Address(city="Pune"), shipping_address_note="Gate 2"
        )

        assert order.shipping_address_note == "Gate 2"
        assert order.shipping_address == Address(city="Pune")

    def test_flattened_keyword_beside_the_value_object_raises(self):
        with pytest.raises(ValidationError) as exc:
            Customer(billing_address=Address(city="Pune"), billing_address_city="Goa")

        assert exc.value.messages == {
            "billing_address_city": ["Pass billing_address=Address(...) instead"]
        }

    def test_unknown_keyword_with_a_value_object_prefix_is_an_unknown_field(self):
        with pytest.raises(ValidationError) as exc:
            Order(shipping_address_zzz="Pune")

        assert exc.value.messages == {
            "shipping_address_zzz": ["Extra inputs are not permitted"]
        }

    def test_keyword_that_extends_a_scalar_column_is_an_unknown_field(self):
        with pytest.raises(ValidationError) as exc:
            Order(shipping_address_city_zzz="Pune")

        assert exc.value.messages == {
            "shipping_address_city_zzz": ["Extra inputs are not permitted"]
        }

    def test_reference_link_keyword_is_accepted(self):
        comment = Comment(text="First", post_id="p-1")

        assert comment.post_id == "p-1"


class TestEmbeddedValueObjectHelpers:
    def test_value_object_field_embeds_its_class(self):
        assert embedded_value_object_cls(ValueObjectField(Address)) is Address

    def test_value_object_field_with_an_unresolved_name_embeds_no_class(self):
        assert embedded_value_object_cls(ValueObjectField("Address")) is None

    def test_value_object_field_with_an_unresolved_name_has_no_columns(self):
        assert stored_columns(ValueObjectField("Address")) == {}

    def test_scalar_field_has_no_columns(self):
        assert stored_columns(String(max_length=50)) == {}


class TestAttributeAccess:
    def test_reading_a_flattened_name_raises(self):
        customer = Customer(billing_address=Address(city="Pune"))

        with pytest.raises(AttributeError):
            customer.billing_address_city

    def test_reading_a_flattened_name_of_an_annotated_value_object_raises(self):
        order = Order(shipping_address=Address(city="Pune"))

        with pytest.raises(AttributeError):
            order.shipping_address_city

    def test_reading_a_flattened_name_on_a_loaded_element_raises(self, test_domain):
        repo = test_domain.repository_for(Customer)
        customer = Customer(billing_address=Address(city="Pune"))
        repo.add(customer)

        loaded = repo.get(customer.id)

        assert loaded.billing_address == Address(city="Pune")
        with pytest.raises(AttributeError):
            loaded.billing_address_city

    def test_assigning_a_flattened_name_raises(self):
        order = Order(shipping_address=Address(city="Pune"))
        order._state.mark_saved()

        with pytest.raises(ValidationError) as exc:
            order.shipping_address_city = "Mumbai"

        assert exc.value.messages == {
            "shipping_address_city": ["Pass shipping_address=Address(...) instead"]
        }
        assert order.shipping_address == Address(city="Pune")
        assert not order._state.is_changed

    def test_child_filter_on_a_flattened_name_raises(self):
        order = Order(lines=[OrderLine(sku="A1", return_address=Address(city="B"))])

        with pytest.raises(AttributeError):
            order.filter_lines(return_address_city="B")

    def test_child_filter_on_the_value_object_finds_the_child(self):
        order = Order(
            lines=[
                OrderLine(sku="A1", return_address=Address(city="B")),
                OrderLine(sku="A2", return_address=Address(city="C")),
            ]
        )

        found = order.get_one_from_lines(return_address=Address(city="B"))

        assert found.sku == "A1"

    def test_assigning_a_declared_field_with_a_value_object_prefix_works(self):
        order = Order(shipping_address=Address(city="Pune"))

        order.shipping_address_note = "Gate 2"

        assert order.shipping_address_note == "Gate 2"


class TestStoredColumns:
    @pytest.mark.parametrize(
        ("element_cls", "field_name"),
        [(Order, "shipping_address"), (Customer, "billing_address")],
    )
    def test_attributes_hold_one_column_per_inner_field(self, element_cls, field_name):
        stored = attributes(element_cls)

        assert f"{field_name}_city" in stored
        assert f"{field_name}_country" in stored
        assert field_name not in stored

    def test_framework_value_object_field_stays_in_one_column(self):
        stored = attributes(Outbox)

        assert "metadata_" in stored
        assert not [name for name in stored if name.startswith("metadata__")]

    def test_annotated_value_object_round_trips(self, test_domain):
        repo = test_domain.repository_for(Order)
        order = Order(shipping_address=Address(city="Pune", country="FR"))
        repo.add(order)

        loaded = repo.get(order.id)

        assert loaded.shipping_address == Address(city="Pune", country="FR")

    def test_value_object_field_round_trips(self, test_domain):
        repo = test_domain.repository_for(Customer)
        customer = Customer(billing_address=Address(city="Pune", country="FR"))
        repo.add(customer)

        loaded = repo.get(customer.id)

        assert loaded.billing_address == Address(city="Pune", country="FR")

    def test_annotated_value_object_on_a_child_entity_round_trips(self, test_domain):
        repo = test_domain.repository_for(Order)
        order = Order(lines=[OrderLine(sku="A1", return_address=Address(city="Pune"))])
        repo.add(order)

        loaded = repo.get(order.id)

        assert loaded.lines[0].return_address == Address(city="Pune")

    @pytest.mark.parametrize(
        ("element_cls", "field_name"),
        [(Order, "shipping_address"), (Customer, "billing_address")],
    )
    def test_sort_on_a_column(self, test_domain, element_cls, field_name):
        repo = test_domain.repository_for(element_cls)
        for city in ("Pune", "Agra", "Delhi"):
            repo.add(element_cls(**{field_name: Address(city=city)}))

        results = repo.query.order_by(f"{field_name}__city").all()

        assert [getattr(item, field_name).city for item in results] == [
            "Agra",
            "Delhi",
            "Pune",
        ]

    def test_annotated_value_object_writes_its_columns(self, test_domain):
        order = Order(shipping_address=Address(city="Pune"))
        model_cls = test_domain.repository_for(Order)._dao.database_model_cls

        row = model_cls._entity_to_dict(order)

        assert row["shipping_address_city"] == "Pune"
        assert row["shipping_address_country"] == "IN"
        assert "shipping_address" not in row

    def test_unset_value_object_loads_as_none(self, test_domain):
        repo = test_domain.repository_for(Order)
        order = Order(shipping_address_note="No address")
        repo.add(order)

        loaded = repo.get(order.id)

        assert loaded.shipping_address is None

    def test_stored_none_inner_value_stays_none(self, test_domain):
        repo = test_domain.repository_for(Order)
        order = Order(shipping_address=Address(city="Pune", country=None))
        repo.add(order)

        loaded = repo.get(order.id)

        assert loaded.shipping_address == Address(city="Pune", country=None)

    def test_filter_on_an_annotated_value_object_column(self, test_domain):
        repo = test_domain.repository_for(Order)
        repo.add(Order(shipping_address=Address(city="Pune")))
        repo.add(Order(shipping_address=Address(city="Delhi")))

        results = repo.query.filter(shipping_address__city="Pune").all()

        assert [order.shipping_address.city for order in results] == ["Pune"]


class TestUnique:
    @pytest.mark.parametrize("element_cls", [Account, Member])
    def test_second_save_with_the_same_value_object_raises(
        self, test_domain, element_cls
    ):
        repo = test_domain.repository_for(element_cls)
        repo.add(element_cls(email=Email(address="a@example.com")))

        with pytest.raises(ValidationError) as exc:
            repo.add(element_cls(email=Email(address="a@example.com")))

        assert list(exc.value.messages) == ["email"]

    @pytest.mark.parametrize("element_cls", [Account, Member])
    def test_second_save_with_another_value_object_succeeds(
        self, test_domain, element_cls
    ):
        repo = test_domain.repository_for(element_cls)
        repo.add(element_cls(email=Email(address="a@example.com")))
        repo.add(element_cls(email=Email(address="b@example.com")))

        assert len(repo.query.all()) == 2

    def test_unset_unique_value_object_is_not_checked(self, test_domain):
        repo = test_domain.repository_for(Member)
        repo.add(Member())
        repo.add(Member())

        assert len(repo.query.all()) == 2

    def test_value_objects_that_share_one_column_are_distinct(self, test_domain):
        repo = test_domain.repository_for(Contact)
        repo.add(Contact(phone=Phone(country_code="91", number="12345")))
        repo.add(Contact(phone=Phone(country_code="44", number="12345")))

        assert len(repo.query.all()) == 2

    def test_value_objects_that_match_on_every_column_clash(self, test_domain):
        repo = test_domain.repository_for(Contact)
        repo.add(Contact(phone=Phone(country_code="91", number="12345")))

        with pytest.raises(ValidationError) as exc:
            repo.add(Contact(phone=Phone(country_code="91", number="12345")))

        assert list(exc.value.messages) == ["phone"]

    def test_saving_the_same_aggregate_again_does_not_clash(self, test_domain):
        repo = test_domain.repository_for(Account)
        account = Account(email=Email(address="a@example.com"))
        repo.add(account)

        repo.add(repo.get(account.id))

        assert len(repo.query.all()) == 1


class TestDeclarationErrors:
    def test_property_named_after_a_column_is_assignable(self, test_domain):
        class Shipment(Aggregate):
            destination: Address | None = None

            @property
            def destination_city(self) -> str | None:
                return self.destination.city if self.destination else None

            @destination_city.setter
            def destination_city(self, city: str) -> None:
                self.destination = Address(city=city)

        test_domain.register(Shipment)
        test_domain.init(traverse=False)
        shipment = Shipment()

        shipment.destination_city = "Pune"

        assert shipment.destination == Address(city="Pune")

    def test_subclass_with_extra_fields_raises_on_save(self, test_domain):
        class FrenchAddress(Address):
            zip: str | None = field(max_length=10, default=None)

        test_domain.register(FrenchAddress)
        repo = test_domain.repository_for(Order)
        order = Order(shipping_address=FrenchAddress(city="Paris", zip="75001"))

        with pytest.raises(IncorrectUsageError) as exc:
            repo.add(order)

        assert "`FrenchAddress` adds `zip`, which have no column" in str(exc.value)
        assert repo.query.all().items == []

    def test_index_on_a_value_object_field_raises(self, test_domain):
        class Parcel(Aggregate, indexes=[Index("destination")]):
            destination: Address | None = None

        test_domain.register(Parcel)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == (
            "Index `Index('destination')` on 'Parcel': `destination` on `Parcel`"
            " is a value object, and a query names one of its attributes:"
            " `destination__city`, `destination__country`."
        )

    def test_index_that_includes_a_value_object_field_raises(self, test_domain):
        class Parcel(Aggregate, indexes=[Index("code", include=("destination",))]):
            code: str | None = field(max_length=10, default=None)
            destination: Address | None = None

        test_domain.register(Parcel)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`destination` on `Parcel` is a value object" in str(exc.value)

    def test_index_on_a_value_object_column_initializes(self, test_domain):
        class Parcel(Aggregate, indexes=[Index("destination__city")]):
            destination: Address | None = None

        test_domain.register(Parcel)
        test_domain.init(traverse=False)

        assert Parcel(destination=Address(city="Pune")).destination.city == "Pune"

    def test_index_on_a_two_column_value_object_names_both_columns(self, test_domain):
        class Window(ValueObject):
            opens_at: datetime.datetime | None = None
            opens_on: datetime.date | None = None

        class Venue(Aggregate, indexes=[Index("window", "city")]):
            city: str | None = field(max_length=50, default=None)
            window: Window | None = None

        test_domain.register(Venue)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`window` on `Venue` is a value object" in str(exc.value)
        assert "`window__opens_at`, `window__opens_on`" in str(exc.value)

    def test_index_on_one_value_object_column_and_a_field_initializes(
        self, test_domain
    ):
        class Window(ValueObject):
            opens_at: datetime.datetime | None = None
            opens_on: datetime.date | None = None

        class Venue(Aggregate, indexes=[Index("window__opens_at", "city")]):
            city: str | None = field(max_length=50, default=None)
            window: Window | None = None

        test_domain.register(Venue)
        test_domain.init(traverse=False)

        assert [index.fields for index in Venue.meta_.indexes] == [
            ("window__opens_at", "city")
        ]
