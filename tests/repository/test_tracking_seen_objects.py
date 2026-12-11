import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.core.event import BaseEvent
from protean.core.unit_of_work import UnitOfWork
from protean.fields import HasMany, Integer, Reference, String


class User(BaseAggregate):
    name: String()


class Client(BaseAggregate):
    name: String(required=True, max_length=100)
    contacts = HasMany("tests.repository.test_tracking_seen_objects.Contact")


class Contact(BaseEntity):
    email: String(required=True, max_length=200)
    is_active: Integer(default=1)

    client = Reference(Client)


class ClientContactAdded(BaseEvent):
    contact_email: String()


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(User)
    test_domain.register(Client)
    test_domain.register(Contact, part_of=Client)
    test_domain.register(ClientContactAdded, part_of=Client)
    test_domain.init(traverse=False)


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestTrackingSeenObjects:
    def test_tracking_aggregate_on_add(self, test_domain):
        uow = UnitOfWork()
        uow.start()

        test_domain.repository_for(User).add(User(name="John Doe"))

        assert len(uow._identity_map) == 1

    def test_tracking_aggregate_on_update(self, test_domain):
        test_domain.repository_for(User).add(User(id="12", name="John Doe"))

        user = test_domain.repository_for(User).get("12")

        uow = UnitOfWork()
        uow.start()

        user.name = "Name Changed"
        test_domain.repository_for(User).add(user)

        assert len(uow._identity_map) == 1
        identifier = next(iter(uow._identity_map["default"]))
        assert uow._identity_map["default"][identifier].name == "Name Changed"

    def test_tracking_aggregate_on_get(self, test_domain):
        test_domain.repository_for(User).add(User(id="12", name="John Doe"))

        uow = UnitOfWork()
        uow.start()

        test_domain.repository_for(User).get("12")

        assert len(uow._identity_map) == 1
        identifier = next(iter(uow._identity_map["default"]))
        assert isinstance(uow._identity_map["default"][identifier], User)

    def test_tracking_aggregate_on_filtering(self, test_domain):
        test_domain.repository_for(User).add(User(id="12", name="John Doe"))
        test_domain.repository_for(User).add(User(id="13", name="Jane Doe"))

        uow = UnitOfWork()
        uow.start()

        test_domain.repository_for(User).query.filter(name__contains="Doe").all()

        assert len(uow._identity_map["default"]) == 2
        assert all(
            isinstance(item, User) for _, item in uow._identity_map["default"].items()
        )


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestIdentityMapEventTracking:
    """An aggregate with pending events and no field changes stays in the identity map."""

    @pytest.fixture
    def persisted_client(self, test_domain):
        client = Client(name="Acme Corp")
        test_domain.repository_for(Client).add(client)
        return test_domain.repository_for(Client).get(client.id)

    def test_aggregate_with_events_added_to_identity_map(
        self, test_domain, persisted_client
    ):
        uow = UnitOfWork()
        uow.start()

        persisted_client.raise_(ClientContactAdded(contact_email="alice@example.com"))

        assert persisted_client.state_.is_persisted
        assert not persisted_client.state_.is_changed
        assert len(persisted_client._events) == 1

        test_domain.repository_for(Client).add(persisted_client)

        assert len(uow._identity_map["default"]) == 1

        events = uow._gather_events()
        event_list = events.get("default", [])
        assert len(event_list) == 1

        uow.rollback()

    def test_aggregate_without_events_not_added_to_identity_map(
        self, test_domain, persisted_client
    ):
        uow = UnitOfWork()
        uow.start()

        assert persisted_client.state_.is_persisted
        assert not persisted_client.state_.is_changed
        assert len(persisted_client._events) == 0

        test_domain.repository_for(Client).add(persisted_client)

        assert len(uow._identity_map["default"]) == 0

        uow.rollback()

    def test_new_aggregate_still_persisted_normally(self, test_domain):
        uow = UnitOfWork()
        uow.start()

        client = Client(name="New Corp")
        assert client.state_.is_new

        test_domain.repository_for(Client).add(client)

        assert len(uow._identity_map["default"]) == 1

        uow.rollback()

    def test_changed_aggregate_still_persisted_normally(
        self, test_domain, persisted_client
    ):
        uow = UnitOfWork()
        uow.start()

        persisted_client.name = "Updated Corp"
        assert persisted_client.state_.is_changed

        test_domain.repository_for(Client).add(persisted_client)

        assert len(uow._identity_map["default"]) == 1

        uow.rollback()

    def test_events_gathered_after_child_add_and_raise(
        self, test_domain, persisted_client
    ):
        uow = UnitOfWork()
        uow.start()

        contact = Contact(email="bob@example.com")
        persisted_client.add_contacts(contact)

        persisted_client.raise_(ClientContactAdded(contact_email="bob@example.com"))

        assert not persisted_client.state_.is_changed

        test_domain.repository_for(Client).add(persisted_client)

        events = uow._gather_events()
        event_list = events.get("default", [])
        assert len(event_list) == 1

        uow.rollback()

    def test_multiple_events_all_gathered(self, test_domain, persisted_client):
        uow = UnitOfWork()
        uow.start()

        persisted_client.raise_(ClientContactAdded(contact_email="c1@example.com"))
        persisted_client.raise_(ClientContactAdded(contact_email="c2@example.com"))

        assert len(persisted_client._events) == 2

        test_domain.repository_for(Client).add(persisted_client)

        events = uow._gather_events()
        event_list = events.get("default", [])
        assert len(event_list) == 2

        uow.rollback()
