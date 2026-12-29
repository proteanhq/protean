import uuid

import pytest

from protean import Aggregate, ValueObject
from protean.fields import auto, field
from protean.port.database import DatabaseCapabilities


class Email(ValueObject, part_of="Customer"):
    address: str = field(max_length=254)


class Address(ValueObject, part_of="Customer"):
    street: str | None = field(max_length=100, default=None)
    city: str | None = field(max_length=50, default=None)
    zip_code: str | None = field(max_length=10, default=None)


class Customer(Aggregate):
    name: str = field(max_length=100)
    # The DDL golden file pins the column order: the identifier, then the value objects.
    id: uuid.UUID = auto(identifier=True)
    email: Email
    billing_address: Address | None = None


class Phone(ValueObject, part_of="Subscriber"):
    number: str = field(max_length=20)


class Subscriber(Aggregate):
    name: str = field(max_length=100)
    # The DDL golden file pins the column order: the identifier, then the value objects.
    id: uuid.UUID = auto(identifier=True)
    phone: Phone | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    # The column types are built when the schema is created, after this.
    test_domain.config["identity_type"] = "uuid"
    test_domain.register(Customer)
    test_domain.register(Email)
    test_domain.register(Address)
    test_domain.register(Subscriber)
    test_domain.register(Phone)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestValueObjectPersistence:
    def test_persist_aggregate_with_required_value_object(self, test_domain):
        customer = Customer(
            name="Alice",
            email=Email(address="alice@example.com"),
        )
        test_domain.repository_for(Customer).add(customer)

        retrieved = test_domain.repository_for(Customer).get(customer.id)
        assert retrieved.name == "Alice"
        assert retrieved.email.address == "alice@example.com"

    def test_persist_aggregate_with_optional_value_object_set(self, test_domain):
        customer = Customer(
            name="Bob",
            email=Email(address="bob@example.com"),
            billing_address=Address(
                street="123 Main St", city="Springfield", zip_code="62704"
            ),
        )
        test_domain.repository_for(Customer).add(customer)

        retrieved = test_domain.repository_for(Customer).get(customer.id)
        assert retrieved.billing_address.street == "123 Main St"
        assert retrieved.billing_address.city == "Springfield"
        assert retrieved.billing_address.zip_code == "62704"

    def test_persist_aggregate_with_optional_value_object_none(self, test_domain):
        customer = Customer(
            name="Charlie",
            email=Email(address="charlie@example.com"),
            billing_address=None,
        )
        test_domain.repository_for(Customer).add(customer)

        retrieved = test_domain.repository_for(Customer).get(customer.id)
        assert retrieved.billing_address is None

    def test_persist_optional_value_object_with_a_required_field_unset(
        self, test_domain
    ):
        subscriber = Subscriber(name="Eve")
        test_domain.repository_for(Subscriber).add(subscriber)

        retrieved = test_domain.repository_for(Subscriber).get(subscriber.id)
        assert retrieved.name == "Eve"
        assert retrieved.phone is None

    def test_persist_optional_value_object_with_a_required_field_set(self, test_domain):
        subscriber = Subscriber(name="Finn", phone=Phone(number="555-0100"))
        test_domain.repository_for(Subscriber).add(subscriber)

        retrieved = test_domain.repository_for(Subscriber).get(subscriber.id)
        assert retrieved.phone == Phone(number="555-0100")


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestValueObjectUpdate:
    def test_update_required_value_object(self, test_domain):
        customer = Customer(
            name="Alice",
            email=Email(address="alice@example.com"),
        )
        test_domain.repository_for(Customer).add(customer)

        retrieved = test_domain.repository_for(Customer).get(customer.id)
        retrieved.email = Email(address="newalice@example.com")
        test_domain.repository_for(Customer).add(retrieved)

        updated = test_domain.repository_for(Customer).get(customer.id)
        assert updated.email.address == "newalice@example.com"

    def test_update_optional_value_object_from_none(self, test_domain):
        customer = Customer(
            name="Bob",
            email=Email(address="bob@example.com"),
        )
        test_domain.repository_for(Customer).add(customer)

        retrieved = test_domain.repository_for(Customer).get(customer.id)
        retrieved.billing_address = Address(
            street="456 Oak Ave", city="Shelbyville", zip_code="62705"
        )
        test_domain.repository_for(Customer).add(retrieved)

        updated = test_domain.repository_for(Customer).get(customer.id)
        assert updated.billing_address.street == "456 Oak Ave"
        assert updated.billing_address.city == "Shelbyville"

    def test_update_optional_value_object_values(self, test_domain):
        customer = Customer(
            name="Charlie",
            email=Email(address="charlie@example.com"),
            billing_address=Address(
                street="789 Elm St", city="Capital City", zip_code="62706"
            ),
        )
        test_domain.repository_for(Customer).add(customer)

        retrieved = test_domain.repository_for(Customer).get(customer.id)
        retrieved.billing_address = Address(
            street="101 New St", city="New City", zip_code="99999"
        )
        test_domain.repository_for(Customer).add(retrieved)

        updated = test_domain.repository_for(Customer).get(customer.id)
        assert updated.billing_address.street == "101 New St"
        assert updated.billing_address.city == "New City"
        assert updated.billing_address.zip_code == "99999"

    def test_update_optional_value_object_to_none(self, test_domain):
        customer = Customer(
            name="Dana",
            email=Email(address="dana@example.com"),
            billing_address=Address(
                street="789 Elm St", city="Capital City", zip_code="62706"
            ),
        )
        test_domain.repository_for(Customer).add(customer)

        retrieved = test_domain.repository_for(Customer).get(customer.id)
        retrieved.billing_address = None
        test_domain.repository_for(Customer).add(retrieved)

        updated = test_domain.repository_for(Customer).get(customer.id)
        assert updated.billing_address is None


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestValueObjectRoundTrip:
    def test_full_round_trip_with_all_value_objects(self, test_domain):
        customer = Customer(
            name="Diana",
            email=Email(address="diana@example.com"),
            billing_address=Address(
                street="101 Pine Rd", city="Ogdenville", zip_code="62707"
            ),
        )
        test_domain.repository_for(Customer).add(customer)

        retrieved = test_domain.repository_for(Customer).get(customer.id)

        assert retrieved.id == customer.id
        assert retrieved.name == customer.name
        assert retrieved.email.address == customer.email.address
        assert retrieved.billing_address.street == customer.billing_address.street
        assert retrieved.billing_address.city == customer.billing_address.city
        assert retrieved.billing_address.zip_code == customer.billing_address.zip_code
