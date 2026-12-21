import json
from uuid import UUID, uuid4

from protean.fields import String

from .elements import ExplicitIdentity, LineItem, Order, Person


class TestIdentityType:
    def test_string_identity(self, test_domain_with_string_identity):
        test_domain_with_string_identity.register(Person)
        person = Person(first_name="John", last_name="Doe")
        assert person.id is not None
        assert isinstance(person.id, str)
        test_domain_with_string_identity.close()

    def test_int_identity(self, test_domain_with_int_identity):
        test_domain_with_int_identity.register(Person)
        person = Person(first_name="John", last_name="Doe")
        assert person.id is not None
        assert isinstance(person.id, int)
        test_domain_with_int_identity.close()

    def test_uuid_identity(self, test_domain_with_uuid_identity):
        test_domain_with_uuid_identity.register(Person)
        person = Person(first_name="John", last_name="Doe")

        assert isinstance(person.id, UUID)
        test_domain_with_uuid_identity.close()


class TestUUIDIdentityContract:
    """``identity_type = "uuid"`` gives a ``UUID`` object on every path (ADR-0050)."""

    def test_auto_injected_uuid_id_is_a_uuid(self, test_domain_with_uuid_identity):
        test_domain_with_uuid_identity.register(Person)
        person = Person(first_name="John", last_name="Doe")
        assert type(person.id) is UUID
        assert person.id.version == 4
        test_domain_with_uuid_identity.close()

    def test_to_dict_under_uuid_is_json_serializable(
        self, test_domain_with_uuid_identity
    ):
        test_domain_with_uuid_identity.register(Person)
        person = Person(first_name="John", last_name="Doe")

        data = person.to_dict()

        assert data["id"] == str(person.id)
        json.dumps(data)  # must not raise
        test_domain_with_uuid_identity.close()

    def test_added_id_and_uuid_auto_identifier_have_the_same_type(
        self, test_domain_with_uuid_identity
    ):
        test_domain_with_uuid_identity.register(Person)
        test_domain_with_uuid_identity.register(ExplicitIdentity)
        added = Person(first_name="John", last_name="Doe")
        explicit = ExplicitIdentity(name="widget")
        assert type(added.id) is UUID
        assert type(explicit.ref) is UUID
        test_domain_with_uuid_identity.close()

    def test_decorator_registered_aggregate_uuid_id_is_a_uuid(
        self, test_domain_with_uuid_identity
    ):
        # An element registered with @domain.aggregate gets its id from the
        # element metaclass. A class declared with ``Aggregate`` takes another path.
        domain = test_domain_with_uuid_identity

        @domain.aggregate
        class Widget:
            name: String(max_length=50)

        domain.init(traverse=False)

        widget = Widget(name="x")
        assert type(widget.id) is UUID
        domain.close()

    def test_nested_entity_uuid_id_is_a_uuid(self, test_domain_with_uuid_identity):
        domain = test_domain_with_uuid_identity
        domain.register(Order)
        domain.register(LineItem)
        domain.init(traverse=False)

        order = Order(number="O-1", items=[LineItem(product="Widget")])

        assert type(order.id) is UUID
        assert type(order.items[0].id) is UUID
        domain.close()

    def test_a_provided_uuid_is_kept(self, test_domain_with_uuid_identity):
        test_domain_with_uuid_identity.register(Person)
        provided = uuid4()
        person = Person(first_name="John", last_name="Doe", id=provided)
        assert person.id is provided
        test_domain_with_uuid_identity.close()

    def test_provided_uuid_text_becomes_a_uuid(self, test_domain_with_uuid_identity):
        test_domain_with_uuid_identity.register(Person)
        provided = uuid4()
        person = Person(first_name="John", last_name="Doe", id=str(provided))
        assert type(person.id) is UUID
        assert person.id == provided
        test_domain_with_uuid_identity.close()

    def test_uuid_identity_round_trips_through_the_repository_as_a_uuid(
        self, test_domain_with_uuid_identity
    ):
        domain = test_domain_with_uuid_identity
        domain.register(Person)
        domain.init(traverse=False)

        person = Person(first_name="John", last_name="Doe")

        repo = domain.repository_for(Person)
        repo.add(person)
        retrieved = repo.get(person.id)

        assert retrieved.id == person.id
        assert type(retrieved.id) is UUID
        domain.close()
