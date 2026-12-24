from uuid import uuid4

import pytest

from protean import Aggregate, Entity, Event, ValueObject
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ExpectedVersionError, ObjectNotFoundError
from protean.fields import HasMany, HasOne, Identifier, Integer, Reference, String
from protean.fields import ValueObject as ValueObjectField
from protean.port.database import DatabaseCapabilities
from protean.utils.globals import current_uow


class Counter(Aggregate):
    name: String(max_length=100, required=True)
    value: Integer(default=0)

    def bump(self):
        self.value += 1
        self.raise_(CounterBumped(counter_id=self.id, value=self.value))


class CounterBumped(Event, part_of=Counter):
    counter_id: Identifier(required=True)
    value: Integer(required=True)


class Money(ValueObject):
    currency: String(max_length=3)
    amount: Integer()


class Order(Aggregate):
    label: String(max_length=50, required=False)
    lines = HasMany("OrderLine")


class OrderLine(Entity, part_of=Order):
    sku: String(max_length=20, required=True)
    quantity: Integer(default=1)
    price = ValueObjectField(Money)

    order = Reference(Order)


class Account(Aggregate):
    label: String(max_length=50, required=False)
    profile = HasOne("Profile")


class Profile(Entity, part_of=Account):
    handle: String(max_length=50, required=True)

    account = Reference(Account)


class Warehouse(Aggregate):
    label: String(max_length=50, required=False)
    zones = HasMany("Zone")


class Zone(Entity, part_of=Warehouse):
    name: String(max_length=50, required=True)
    bins = HasMany("Bin")

    warehouse = Reference(Warehouse)


class Bin(Entity, part_of=Zone):
    code: String(max_length=50, required=True)

    zone = Reference(Zone)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Counter)
    test_domain.register(CounterBumped)
    test_domain.register(Money)
    test_domain.register(Order)
    test_domain.register(OrderLine)
    test_domain.register(Account)
    test_domain.register(Profile)
    test_domain.register(Warehouse)
    test_domain.register(Zone)
    test_domain.register(Bin)
    test_domain.init(traverse=False)


@pytest.mark.requires(
    DatabaseCapabilities.CRUD, DatabaseCapabilities.OPTIMISTIC_LOCKING
)
class TestVersionIncrement:
    def test_initial_version_is_minus_one(self, test_domain):
        counter = Counter(name="test", value=0)
        assert counter._version == -1

    def test_version_is_zero_after_first_persist(self, test_domain):
        counter = Counter(name="test", value=0)

        with UnitOfWork():
            test_domain.repository_for(Counter).add(counter)

        retrieved = test_domain.repository_for(Counter).get(counter.id)
        assert retrieved._version == 0

    def test_version_increments_on_update(self, test_domain):
        identifier = str(uuid4())
        counter = Counter(id=identifier, name="test", value=0)

        with UnitOfWork():
            test_domain.repository_for(Counter).add(counter)

        retrieved = test_domain.repository_for(Counter).get(identifier)
        retrieved.value = 1
        with UnitOfWork():
            test_domain.repository_for(Counter).add(retrieved)

        after_first = test_domain.repository_for(Counter).get(identifier)
        assert after_first._version == 1

        after_first.value = 2
        with UnitOfWork():
            test_domain.repository_for(Counter).add(after_first)

        after_second = test_domain.repository_for(Counter).get(identifier)
        assert after_second._version == 2


@pytest.mark.requires(
    DatabaseCapabilities.CRUD, DatabaseCapabilities.OPTIMISTIC_LOCKING
)
class TestConcurrentUpdateDetection:
    def test_stale_write_raises_expected_version_error(self, test_domain):
        identifier = str(uuid4())
        counter = Counter(id=identifier, name="race", value=0)

        with UnitOfWork():
            test_domain.repository_for(Counter).add(counter)

        copy1 = test_domain.repository_for(Counter).get(identifier)
        copy2 = test_domain.repository_for(Counter).get(identifier)

        copy1.value = 10
        with UnitOfWork():
            test_domain.repository_for(Counter).add(copy1)

        copy2.value = 20
        with pytest.raises(ExpectedVersionError), UnitOfWork():
            test_domain.repository_for(Counter).add(copy2)

    def test_value_unchanged_after_concurrent_conflict(self, test_domain):
        identifier = str(uuid4())
        counter = Counter(id=identifier, name="conflict", value=0)

        with UnitOfWork():
            test_domain.repository_for(Counter).add(counter)

        copy1 = test_domain.repository_for(Counter).get(identifier)
        copy2 = test_domain.repository_for(Counter).get(identifier)

        copy1.value = 42
        with UnitOfWork():
            test_domain.repository_for(Counter).add(copy1)

        copy2.value = 99
        with pytest.raises(ExpectedVersionError), UnitOfWork():
            test_domain.repository_for(Counter).add(copy2)

        final = test_domain.repository_for(Counter).get(identifier)
        assert final.value == 42


@pytest.mark.requires(
    DatabaseCapabilities.CRUD, DatabaseCapabilities.OPTIMISTIC_LOCKING
)
class TestVersionRoundTrip:
    def test_version_matches_after_initial_persist(self, test_domain):
        counter = Counter(name="roundtrip", value=0)

        with UnitOfWork():
            test_domain.repository_for(Counter).add(counter)

        retrieved = test_domain.repository_for(Counter).get(counter.id)
        assert retrieved._version == 0

    def test_version_matches_after_update(self, test_domain):
        identifier = str(uuid4())
        counter = Counter(id=identifier, name="roundtrip", value=0)

        with UnitOfWork():
            test_domain.repository_for(Counter).add(counter)

        retrieved = test_domain.repository_for(Counter).get(identifier)
        assert retrieved._version == 0

        retrieved.value = 5
        with UnitOfWork():
            test_domain.repository_for(Counter).add(retrieved)

        updated = test_domain.repository_for(Counter).get(identifier)
        assert updated._version == 1
        assert updated.value == 5


@pytest.mark.requires(
    DatabaseCapabilities.CRUD, DatabaseCapabilities.OPTIMISTIC_LOCKING
)
class TestReadAfterUpdateInSameUnitOfWork:
    # This class checks read-your-writes consistency only. The lost-update test is
    # ``tests/adapters/database/sqlalchemy_repo/postgresql/test_postgresql_occ_concurrency.py``.
    def test_reget_in_same_uow_reflects_the_update(self, test_domain):
        repo = test_domain.repository_for(Counter)
        counter = Counter(name="c", value=0)
        with UnitOfWork():
            repo.add(counter)
        counter_id = counter.id

        with UnitOfWork():
            loaded = repo.get(counter_id)
            loaded.value = 99
            repo.add(loaded)
            refetched = repo.get(counter_id)
            assert refetched.value == 99
            assert refetched._version == 1


@pytest.mark.requires(
    DatabaseCapabilities.CRUD, DatabaseCapabilities.OPTIMISTIC_LOCKING
)
class TestUpdateOfDeletedAggregate:
    def test_saving_a_deleted_aggregate_raises_object_not_found(self, test_domain):
        repo = test_domain.repository_for(Counter)
        counter = Counter(name="c", value=0)
        with UnitOfWork():
            repo.add(counter)
        counter_id = counter.id

        stale = repo.get(counter_id)
        with UnitOfWork():
            repo._dao.delete(repo.get(counter_id))

        stale.value = 1
        with pytest.raises(ObjectNotFoundError), UnitOfWork():
            repo.add(stale)


@pytest.mark.requires(
    DatabaseCapabilities.CRUD, DatabaseCapabilities.OPTIMISTIC_LOCKING
)
class TestStandaloneStaleWrite:
    def test_standalone_stale_save_raises_expected_version_error(self, test_domain):
        dao = test_domain.repository_for(Counter)._dao
        counter = Counter(name="c", value=0)
        test_domain.repository_for(Counter).add(counter)
        counter_id = counter.id

        first = test_domain.repository_for(Counter).get(counter_id)
        second = test_domain.repository_for(Counter).get(counter_id)

        # Both copies hold version 0, and the second save comes after the first
        # commits. The DAO runs both saves standalone, outside any UnitOfWork.
        first.value = 1
        dao.save(first)

        second.value = 2
        with pytest.raises(ExpectedVersionError):
            dao.save(second)


@pytest.mark.requires(
    DatabaseCapabilities.CRUD, DatabaseCapabilities.OPTIMISTIC_LOCKING
)
class TestChildOnlyMutationVersioning:
    # The aggregate root is the concurrency boundary. A child-only change
    # advances the root's ``_version``, so a stale child-only write raises and
    # the stored value stays.
    def _seed_order(self, test_domain):
        """Persist an order with one line at version 0 and return its id."""
        with UnitOfWork():
            order = Order(label="seed")
            order.add_lines(
                OrderLine(sku="A", quantity=1, price=Money(currency="USD", amount=5))
            )
            test_domain.repository_for(Order).add(order)
        return order.id

    def test_child_scalar_edit_bumps_root_version(self, test_domain):
        order_id = self._seed_order(test_domain)
        assert test_domain.repository_for(Order).get(order_id)._version == 0

        with UnitOfWork():
            loaded = test_domain.repository_for(Order).get(order_id)
            loaded.lines[0].quantity = 99
            test_domain.repository_for(Order).add(loaded)

        persisted = test_domain.repository_for(Order).get(order_id)
        assert persisted._version == 1
        assert persisted.lines[0].quantity == 99

    def test_child_value_object_edit_bumps_root_version(self, test_domain):
        order_id = self._seed_order(test_domain)

        with UnitOfWork():
            loaded = test_domain.repository_for(Order).get(order_id)
            loaded.lines[0].price = Money(currency="EUR", amount=20)
            test_domain.repository_for(Order).add(loaded)

        persisted = test_domain.repository_for(Order).get(order_id)
        assert persisted._version == 1
        assert persisted.lines[0].price == Money(currency="EUR", amount=20)

    def test_hasone_child_edit_bumps_root_version(self, test_domain):
        with UnitOfWork():
            account = Account(label="seed")
            account.profile = Profile(handle="original")
            test_domain.repository_for(Account).add(account)
        account_id = account.id
        assert test_domain.repository_for(Account).get(account_id)._version == 0

        with UnitOfWork():
            loaded = test_domain.repository_for(Account).get(account_id)
            loaded.profile.handle = "updated"
            test_domain.repository_for(Account).add(loaded)

        persisted = test_domain.repository_for(Account).get(account_id)
        assert persisted._version == 1
        assert persisted.profile.handle == "updated"

    def test_nested_grandchild_edit_bumps_root_version(self, test_domain):
        with UnitOfWork():
            warehouse = Warehouse(label="seed")
            zone = Zone(name="A")
            zone.add_bins(Bin(code="A-1"))
            warehouse.add_zones(zone)
            test_domain.repository_for(Warehouse).add(warehouse)
        warehouse_id = warehouse.id
        assert test_domain.repository_for(Warehouse).get(warehouse_id)._version == 0

        with UnitOfWork():
            loaded = test_domain.repository_for(Warehouse).get(warehouse_id)
            loaded.zones[0].bins[0].code = "A-2"
            test_domain.repository_for(Warehouse).add(loaded)

        persisted = test_domain.repository_for(Warehouse).get(warehouse_id)
        assert persisted._version == 1
        assert persisted.zones[0].bins[0].code == "A-2"

    def test_unmodified_reload_does_not_bump_version(self, test_domain):
        order_id = self._seed_order(test_domain)

        with UnitOfWork():
            unchanged = test_domain.repository_for(Order).get(order_id)
            assert not unchanged.state_.is_changed
            test_domain.repository_for(Order).add(unchanged)

        assert test_domain.repository_for(Order).get(order_id)._version == 0

    def test_adding_a_child_alone_bumps_root_version(self, test_domain):
        order_id = self._seed_order(test_domain)

        with UnitOfWork():
            loaded = test_domain.repository_for(Order).get(order_id)
            loaded.add_lines(OrderLine(sku="B", quantity=2))
            test_domain.repository_for(Order).add(loaded)

        persisted = test_domain.repository_for(Order).get(order_id)
        assert persisted._version == 1
        assert len(persisted.lines) == 2

    def test_removing_a_child_alone_bumps_root_version(self, test_domain):
        with UnitOfWork():
            order = Order(label="seed")
            order.add_lines(OrderLine(sku="A", quantity=1))
            order.add_lines(OrderLine(sku="B", quantity=2))
            test_domain.repository_for(Order).add(order)
        order_id = order.id

        with UnitOfWork():
            loaded = test_domain.repository_for(Order).get(order_id)
            loaded.remove_lines(loaded.lines[0])
            test_domain.repository_for(Order).add(loaded)

        persisted = test_domain.repository_for(Order).get(order_id)
        assert persisted._version == 1
        assert len(persisted.lines) == 1

    def test_adding_and_removing_a_grandchild_bumps_root_version(self, test_domain):
        repo = test_domain.repository_for(Warehouse)
        warehouse = Warehouse(label="seed")
        zone = Zone(name="A")
        zone.add_bins(Bin(code="A-1"))
        warehouse.add_zones(zone)
        repo.add(warehouse)

        loaded = repo.get(warehouse.id)
        loaded.zones[0].add_bins(Bin(code="A-2"))
        repo.add(loaded)
        assert repo.get(warehouse.id)._version == 1

        loaded = repo.get(warehouse.id)
        loaded.zones[0].remove_bins(loaded.zones[0].bins[0])
        repo.add(loaded)

        persisted = repo.get(warehouse.id)
        assert persisted._version == 2
        assert len(persisted.zones[0].bins) == 1

    def test_a_child_added_and_removed_before_the_save_does_not_bump_version(
        self, test_domain
    ):
        order_id = self._seed_order(test_domain)
        repo = test_domain.repository_for(Order)

        loaded = repo.get(order_id)
        line = OrderLine(sku="B", quantity=2)
        loaded.add_lines(line)
        loaded.remove_lines(line)
        repo.add(loaded)

        persisted = repo.get(order_id)
        assert persisted._version == 0
        assert len(persisted.lines) == 1

    def test_stale_add_of_another_child_raises_expected_version_error(
        self, test_domain
    ):
        order_id = self._seed_order(test_domain)
        repo = test_domain.repository_for(Order)
        copy1 = repo.get(order_id)
        copy2 = repo.get(order_id)

        copy1.add_lines(OrderLine(sku="B"))
        with UnitOfWork():
            repo.add(copy1)

        copy2.add_lines(OrderLine(sku="C"))
        with pytest.raises(ExpectedVersionError), UnitOfWork():
            repo.add(copy2)

        final = repo.get(order_id)
        assert final._version == 1
        assert sorted(line.sku for line in final.lines) == ["A", "B"]

    def test_stale_remove_of_another_child_raises_expected_version_error(
        self, test_domain
    ):
        repo = test_domain.repository_for(Order)
        order = Order(lines=[OrderLine(sku=sku) for sku in ("A", "B", "C")])
        repo.add(order)
        copy1 = repo.get(order.id)
        copy2 = repo.get(order.id)

        copy1.remove_lines(copy1.get_one_from_lines(sku="A"))
        with UnitOfWork():
            repo.add(copy1)

        copy2.remove_lines(copy2.get_one_from_lines(sku="B"))
        with pytest.raises(ExpectedVersionError), UnitOfWork():
            repo.add(copy2)

        final = repo.get(order.id)
        assert sorted(line.sku for line in final.lines) == ["B", "C"]

    def test_stale_child_only_write_raises_expected_version_error(self, test_domain):
        order_id = self._seed_order(test_domain)

        copy1 = test_domain.repository_for(Order).get(order_id)
        copy2 = test_domain.repository_for(Order).get(order_id)

        copy1.lines[0].quantity = 10
        with UnitOfWork():
            test_domain.repository_for(Order).add(copy1)

        copy2.lines[0].quantity = 20
        with pytest.raises(ExpectedVersionError), UnitOfWork():
            test_domain.repository_for(Order).add(copy2)

        final = test_domain.repository_for(Order).get(order_id)
        assert final._version == 1
        assert final.lines[0].quantity == 10

    def test_standalone_stale_child_write_does_not_leak_uow(self, test_domain):
        order_id = self._seed_order(test_domain)

        copy1 = test_domain.repository_for(Order).get(order_id)
        copy2 = test_domain.repository_for(Order).get(order_id)

        copy1.lines[0].quantity = 10
        test_domain.repository_for(Order).add(copy1)

        copy2.lines[0].quantity = 20
        with pytest.raises(ExpectedVersionError):
            test_domain.repository_for(Order).add(copy2)

        # The DAO rolls back the UnitOfWork it started for the add.
        assert not (current_uow and current_uow.in_progress)

        final = test_domain.repository_for(Order).get(order_id)
        assert final._version == 1
        assert final.lines[0].quantity == 10


@pytest.mark.requires(
    DatabaseCapabilities.CRUD, DatabaseCapabilities.OPTIMISTIC_LOCKING
)
class TestSameInstanceSavedRepeatedly:
    def test_stored_version_advances_on_each_save(self, test_domain):
        repo = test_domain.repository_for(Counter)
        counter = Counter(name="reused", value=0)

        stored_versions = []
        for value in range(3):
            counter.value = value
            with UnitOfWork():
                repo.add(counter)

            stored = repo.get(counter.id)
            stored_versions.append(stored._version)
            assert counter._next_version == stored._version + 1

        assert stored_versions == [0, 1, 2]

    def test_stale_copy_is_rejected_after_reused_instance_saves_twice(
        self, test_domain
    ):
        repo = test_domain.repository_for(Counter)
        counter = Counter(name="reused", value=0)
        with UnitOfWork():
            repo.add(counter)

        stale = repo.get(counter.id)

        for value in (1, 2):
            counter.value = value
            with UnitOfWork():
                repo.add(counter)

        stale.value = 99
        with pytest.raises(ExpectedVersionError), UnitOfWork():
            repo.add(stale)

        final = repo.get(counter.id)
        assert final.value == 2
        assert final._version == 2

    def test_stale_save_leaves_versions_unchanged(self, test_domain):
        repo = test_domain.repository_for(Counter)
        counter = Counter(name="reused", value=0)
        with UnitOfWork():
            repo.add(counter)

        winner = repo.get(counter.id)
        winner.value = 1
        with UnitOfWork():
            repo.add(winner)

        counter.value = 2
        with pytest.raises(ExpectedVersionError), UnitOfWork():
            repo.add(counter)

        assert counter._version == 0
        assert counter._next_version == 1

    def test_stale_copy_is_rejected_after_one_reused_save(self, test_domain):
        repo = test_domain.repository_for(Counter)
        counter = Counter(name="reused", value=0)
        with UnitOfWork():
            repo.add(counter)

        stale = repo.get(counter.id)

        counter.value = 1
        with UnitOfWork():
            repo.add(counter)

        stale.value = 99
        with pytest.raises(ExpectedVersionError), UnitOfWork():
            repo.add(stale)

        final = repo.get(counter.id)
        assert final.value == 1
        assert final._version == 1

    def test_new_aggregate_added_twice_in_one_uow_writes_one_version(self, test_domain):
        repo = test_domain.repository_for(Counter)
        counter = Counter(name="reused", value=0)

        with UnitOfWork():
            repo.add(counter)
            counter.value = 1
            repo.add(counter)

        stored = repo.get(counter.id)
        assert stored.value == 1
        assert stored._version == 0
        assert counter._version == 0
        assert counter._next_version == 1

    def test_loaded_aggregate_added_thrice_in_one_uow_writes_one_version(
        self, test_domain
    ):
        repo = test_domain.repository_for(Counter)
        counter = Counter(name="reused", value=0)
        with UnitOfWork():
            repo.add(counter)

        loaded = repo.get(counter.id)
        with UnitOfWork():
            for value in (1, 2, 3):
                loaded.value = value
                repo.add(loaded)

        stored = repo.get(counter.id)
        assert stored.value == 3
        assert stored._version == 1
        assert loaded._next_version == 2

    def test_reused_instance_can_retry_after_a_rollback(self, test_domain):
        repo = test_domain.repository_for(Counter)
        counter = Counter(name="reused", value=0)
        with UnitOfWork():
            repo.add(counter)

        counter.value = 1
        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            repo.add(counter)
            raise RuntimeError("abort")

        # A provider without transactions keeps the write despite the rollback.
        kept = 0 if _undoes_writes_on_rollback(test_domain) else 1
        assert repo.get(counter.id)._version == kept
        assert counter._version == kept
        assert counter._next_version == kept + 1

        counter.value = 2
        with UnitOfWork():
            repo.add(counter)

        stored = repo.get(counter.id)
        assert stored.value == 2
        assert stored._version == kept + 1

    def test_loaded_instance_can_retry_after_a_rollback(self, test_domain):
        repo = test_domain.repository_for(Counter)
        with UnitOfWork():
            repo.add(Counter(id="c1", name="loaded", value=0))

        loaded = repo.get("c1")
        loaded.value = 1
        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            repo.add(loaded)
            raise RuntimeError("abort")

        kept = 0 if _undoes_writes_on_rollback(test_domain) else 1
        assert repo.get("c1")._version == kept
        assert loaded._version == kept

        loaded.value = 2
        with UnitOfWork():
            repo.add(loaded)

        assert repo.get("c1")._version == kept + 1

    def test_read_in_the_same_uow_does_not_stop_the_saved_instance_advancing(
        self, test_domain
    ):
        repo = test_domain.repository_for(Counter)
        counter = Counter(name="reused", value=0)
        with UnitOfWork():
            repo.add(counter)

        counter.value = 1
        with UnitOfWork():
            repo.add(counter)
            repo.get(counter.id)

        assert counter._version == 1
        assert counter._next_version == 2

        stale = repo.get(counter.id)
        counter.value = 2
        with UnitOfWork():
            repo.add(counter)

        stale.value = 99
        with pytest.raises(ExpectedVersionError), UnitOfWork():
            repo.add(stale)

        final = repo.get(counter.id)
        assert final.value == 2
        assert final._version == 2

    def test_read_in_the_same_uow_does_not_stop_the_rollback_settling(
        self, test_domain
    ):
        repo = test_domain.repository_for(Counter)
        counter = Counter(name="reused", value=0)
        with UnitOfWork():
            repo.add(counter)

        counter.value = 1
        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            repo.add(counter)
            repo.get(counter.id)
            raise RuntimeError("abort")

        kept = 0 if _undoes_writes_on_rollback(test_domain) else 1
        assert repo.get(counter.id)._version == kept
        assert counter._version == kept
        assert counter._next_version == kept + 1

    def test_standalone_dao_save_advances_on_each_write(self, test_domain):
        dao = test_domain.repository_for(Counter)._dao
        counter = Counter(name="reused", value=0)

        dao.save(counter)
        assert counter._next_version == 1

        counter.value = 1
        dao.save(counter)

        assert counter._version == 1
        assert counter._next_version == 2
        assert test_domain.repository_for(Counter).get(counter.id)._version == 1


def _undoes_writes_on_rollback(test_domain):
    provider = test_domain.databases["default"]
    return (
        DatabaseCapabilities.TRANSACTIONS in provider.capabilities
        or DatabaseCapabilities.SIMULATED_TRANSACTIONS in provider.capabilities
    )


def _stored_sequence_ids(test_domain, counter):
    messages = test_domain.event_store.read(
        f"{Counter.meta_.stream_category}-{counter.id}"
    )
    return [
        message.to_domain_object()._metadata.domain.sequence_id for message in messages
    ]


@pytest.mark.requires(
    DatabaseCapabilities.CRUD, DatabaseCapabilities.OPTIMISTIC_LOCKING
)
class TestEventIdsOnSameInstance:
    def test_events_across_two_saves_get_distinct_ids(self, test_domain):
        repo = test_domain.repository_for(Counter)
        counter = Counter(name="reused", value=0)

        counter.bump()
        with UnitOfWork():
            repo.add(counter)

        counter.bump()
        with UnitOfWork():
            repo.add(counter)

        assert _stored_sequence_ids(test_domain, counter) == ["0.1", "1.1"]

    def test_event_raised_after_the_last_add_keeps_a_distinct_id(self, test_domain):
        repo = test_domain.repository_for(Counter)
        counter = Counter(name="reused", value=0)

        with UnitOfWork():
            repo.add(counter)
            counter.bump()

        reloaded = repo.get(counter.id)
        reloaded.bump()
        with UnitOfWork():
            repo.add(reloaded)

        assert _stored_sequence_ids(test_domain, counter) == ["0.1", "1.1"]

    def test_events_survive_a_read_of_the_same_aggregate_in_the_uow(self, test_domain):
        repo = test_domain.repository_for(Counter)
        counter = Counter(name="reused", value=0)

        counter.bump()
        with UnitOfWork():
            repo.add(counter)
            repo.get(counter.id)

        assert _stored_sequence_ids(test_domain, counter) == ["0.1"]

    def test_events_between_adds_in_one_uow_get_distinct_ids(self, test_domain):
        repo = test_domain.repository_for(Counter)
        counter = Counter(name="reused", value=0)

        with UnitOfWork():
            counter.bump()
            repo.add(counter)
            counter.bump()
            repo.add(counter)

        reloaded = repo.get(counter.id)
        reloaded.bump()
        with UnitOfWork():
            repo.add(reloaded)

        assert _stored_sequence_ids(test_domain, counter) == ["0.1", "0.2", "1.1"]
