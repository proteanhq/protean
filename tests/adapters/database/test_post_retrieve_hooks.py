import pytest

from protean import UnitOfWork
from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.core.event import BaseEvent
from protean.fields import HasOne, Identifier, Integer, String
from protean.infra.dao_tracking import sync_event_position


class Wallet(BaseEntity):
    balance: Integer(default=0)


class BalanceUpdated(BaseEvent):
    customer_id: Identifier(required=True)
    new_balance: Integer(required=True)


class Customer(BaseAggregate):
    name: String(max_length=100, required=True)
    email: String(max_length=255, required=True)

    wallet = HasOne(Wallet)

    def update_balance(self, new_balance: int) -> None:
        self.wallet.balance = new_balance
        self.raise_(BalanceUpdated(customer_id=self.id, new_balance=new_balance))


class CustomerRegistered(BaseEvent):
    customer_id: Identifier(required=True)
    name: String(max_length=100, required=True)
    email: String(max_length=255, required=True)


class SimpleEntity(BaseEntity):
    """A named child entity of ``SimpleAggregate``."""

    name: String(max_length=50)


class SimpleAggregate(BaseAggregate):
    name: String(max_length=50, required=True)
    simple = HasOne(SimpleEntity)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Customer)
    test_domain.register(Wallet, part_of=Customer)
    test_domain.register(BalanceUpdated, part_of=Customer)
    test_domain.register(CustomerRegistered, part_of=Customer)
    test_domain.register(SimpleAggregate)
    test_domain.register(SimpleEntity, part_of=SimpleAggregate)
    test_domain.init(traverse=False)


class TestSyncEventPosition:
    def test_no_op_for_non_aggregate(self, test_domain):
        agg = SimpleAggregate(name="Parent")
        test_domain.repository_for(SimpleAggregate).add(agg)

        entity = SimpleEntity(name="Child")
        sync_event_position(entity)

    def test_event_position_negative_one_when_no_events(self, test_domain):
        customer = Customer(name="John", email="john@example.com")
        test_domain.repository_for(Customer).add(customer)

        refreshed = test_domain.repository_for(Customer).get(customer.id)
        assert refreshed._event_position == -1

    def test_event_position_synced_after_one_event(self, test_domain):
        customer = Customer(name="John", email="john@example.com")
        customer.raise_(
            CustomerRegistered(
                customer_id=customer.id,
                name=customer.name,
                email=customer.email,
            )
        )
        test_domain.repository_for(Customer).add(customer)

        refreshed = test_domain.repository_for(Customer).get(customer.id)
        assert refreshed._event_position == 0

    def test_event_position_synced_after_multiple_events(self, test_domain):
        customer = Customer(name="John", email="john@example.com")
        customer.raise_(
            CustomerRegistered(
                customer_id=customer.id,
                name=customer.name,
                email=customer.email,
            )
        )
        test_domain.repository_for(Customer).add(customer)

        refreshed = test_domain.repository_for(Customer).get(customer.id)
        assert refreshed._event_position == 0

        refreshed.raise_(BalanceUpdated(customer_id=refreshed.id, new_balance=100))
        test_domain.repository_for(Customer).add(refreshed)

        refreshed2 = test_domain.repository_for(Customer).get(customer.id)
        assert refreshed2._event_position == 1

    def test_direct_dao_call_syncs_position(self, test_domain):
        customer = Customer(name="Jane", email="jane@example.com")
        customer.raise_(
            CustomerRegistered(
                customer_id=customer.id,
                name=customer.name,
                email=customer.email,
            )
        )
        test_domain.repository_for(Customer).add(customer)

        dao = test_domain.repository_for(Customer)._dao
        results = dao.query.filter(email="jane@example.com").all()
        assert results.first._event_position == 0


class TestTrack:
    def test_no_op_without_uow(self, test_domain):
        customer = Customer(name="John", email="john@example.com")
        dao = test_domain.repository_for(Customer)._dao
        assert dao.track(customer) is customer

    def test_aggregate_tracked_in_uow(self, test_domain):
        customer = Customer(name="John", email="john@example.com")
        test_domain.repository_for(Customer).add(customer)

        with UnitOfWork() as uow:
            refreshed = test_domain.repository_for(Customer).get(customer.id)
            provider_name = refreshed.meta_.database
            assert (Customer, customer.id) in uow._identity_map[provider_name]

    def test_non_aggregate_not_tracked(self, test_domain):
        entity = SimpleEntity(name="Child")
        dao = test_domain.repository_for(SimpleEntity)._dao

        with UnitOfWork() as uow:
            assert dao.track(entity) is entity
            for provider_map in uow._identity_map.values():
                assert entity not in provider_map.values()

    def test_tracked_instance_returns_the_instance_the_uow_tracks(self, test_domain):
        customer = Customer(name="John", email="john@example.com")
        repo = test_domain.repository_for(Customer)
        repo.add(customer)

        with UnitOfWork():
            loaded = repo.get(customer.id)
            copy = Customer(id=customer.id, name="John", email="john@example.com")
            assert repo._dao.tracked_instance(copy) is loaded

    def test_tracked_instance_is_none_for_the_dao_outside_uow_returns(
        self, test_domain
    ):
        customer = Customer(name="John", email="john@example.com")
        repo = test_domain.repository_for(Customer)
        repo.add(customer)

        with UnitOfWork():
            loaded = repo.get(customer.id)
            assert repo._dao.tracked_instance(loaded) is loaded
            assert repo._dao.outside_uow().tracked_instance(loaded) is None


class TestQuerySetIntegration:
    def test_all_syncs_event_position(self, test_domain):
        customer = Customer(name="Alice", email="alice@example.com")
        customer.raise_(
            CustomerRegistered(
                customer_id=customer.id,
                name=customer.name,
                email=customer.email,
            )
        )
        test_domain.repository_for(Customer).add(customer)

        results = test_domain.repository_for(Customer)._dao.query.all()
        assert results.first._event_position == 0

    def test_all_tracks_aggregate_in_uow(self, test_domain):
        customer = Customer(name="Bob", email="bob@example.com")
        test_domain.repository_for(Customer).add(customer)

        with UnitOfWork() as uow:
            results = test_domain.repository_for(Customer)._dao.query.all()
            assert len(results) == 1
            provider_name = results.first.meta_.database
            assert (Customer, customer.id) in uow._identity_map[provider_name]

    def test_raw_syncs_event_position(self, test_domain):
        customer = Customer(name="Carol", email="carol@example.com")
        customer.raise_(
            CustomerRegistered(
                customer_id=customer.id,
                name=customer.name,
                email=customer.email,
            )
        )
        test_domain.repository_for(Customer).add(customer)

        # Memory provider expects raw queries as JSON strings
        results = test_domain.repository_for(Customer)._dao.query.raw(
            '{"email": "carol@example.com"}'
        )
        assert results.first._event_position == 0

    def test_raw_tracks_aggregate_in_uow(self, test_domain):
        customer = Customer(name="Dave", email="dave@example.com")
        test_domain.repository_for(Customer).add(customer)

        with UnitOfWork() as uow:
            results = test_domain.repository_for(Customer)._dao.query.raw(
                '{"email": "dave@example.com"}'
            )
            assert len(results) == 1
            provider_name = results.first.meta_.database
            assert (Customer, customer.id) in uow._identity_map[provider_name]
