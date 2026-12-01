from enum import Enum

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.core.event import BaseEvent
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ConfigurationError, InvalidOperationError
from protean.fields import Auto, HasMany, HasOne, Identifier, Integer, String
from protean.utils.globals import current_domain


class UserStatus(Enum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class Account(BaseEntity):
    password_hash: String(max_length=512)

    def change_password(self, password):
        self.password_hash = password
        self.raise_(PasswordChanged(account_id=self.id, user_id=self.user_id))


class PasswordChanged(BaseEvent):
    account_id: Identifier(required=True)
    user_id: Identifier(required=True)


class User(BaseAggregate):
    name: String(max_length=50, required=True)
    email: String(required=True)
    status: String(choices=UserStatus)

    account = HasOne(Account)

    def activate(self):
        self.raise_(UserActivated(user_id=self.id))

    def change_name(self, name):
        self.raise_(UserRenamed(user_id=self.id, name=name))


class UserActivated(BaseEvent):
    user_id: Identifier(required=True)


class UserRenamed(BaseEvent):
    user_id: Identifier(required=True)
    name: String(required=True, max_length=50)


class OrderLine(BaseEntity):
    sku: String(max_length=20)

    def discontinue(self):
        self.raise_(OrderPlaced(order_id=self._root.id, customer="n/a"))


class Order(BaseAggregate):
    id = Auto(identifier=True, increment=True)
    customer: String(required=True)

    lines = HasMany(OrderLine)

    def place(self):
        self.raise_(OrderPlaced(order_id=self.id, customer=self.customer))


class OrderPlaced(BaseEvent):
    order_id: Integer()
    customer: String()


class Ticket(BaseAggregate):
    id = Auto(identifier=True, increment=True)
    title: String(required=True)


class Ledger(BaseAggregate):
    id = Auto(identifier=True, increment=True)
    name: String()


class LedgerOpened(BaseEvent):
    name: String()


class Coupon(BaseAggregate):
    code: Identifier(identifier=True, default=None)
    name: String()


class CouponIssued(BaseEvent):
    name: String()


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Account, part_of=User)
    test_domain.register(UserActivated, part_of=User)
    test_domain.register(UserRenamed, part_of=User)
    test_domain.register(PasswordChanged, part_of=User)
    test_domain.register(Order)
    test_domain.register(OrderLine, part_of=Order)
    test_domain.register(OrderPlaced, part_of=Order)
    test_domain.register(Ticket, fact_events=True)
    test_domain.register(Ledger, event_sourced=True)
    test_domain.register(LedgerOpened, part_of=Ledger)
    test_domain.register(Coupon)
    test_domain.register(CouponIssued, part_of=Coupon)
    test_domain.init(traverse=False)


def test_that_aggregate_has_events_list():
    user = User(name="John Doe", email="john.doe@example.com")
    assert hasattr(user, "_events")
    assert user._events == []


def test_raising_events():
    user = User(name="John Doe", email="john.doe@example.com")
    user.activate()

    assert len(user._events) == 1
    assert isinstance(user._events[0], UserActivated)


def test_that_events_are_registered_in_the_right_order():
    user = User(name="John Doe", email="john.doe@example.com")
    user.change_name("Jane Doe")
    user.activate()

    assert len(user._events) == 2
    assert isinstance(user._events[0], UserRenamed)
    assert isinstance(user._events[1], UserActivated)


@pytest.mark.eventstore
def test_that_events_are_empty_after_uow():
    user = User(name="John Doe", email="john.doe@example.com")
    user.change_name("Jane Doe")
    user.activate()

    with UnitOfWork():
        user_repo = current_domain.repository_for(User)
        user_repo.add(user)

    assert len(user._events) == 0


@pytest.mark.eventstore
def test_events_can_be_raised_by_entities():
    user = User(
        name="John Doe",
        email="john.doe@example.com",
        account=Account(password_hash="password"),
    )

    user.account.change_password("new_password")

    assert len(user._events) == 1
    # Events are still stored at the aggregate level
    assert len(user.account._events) == 0
    assert isinstance(user._events[0], PasswordChanged)

    with UnitOfWork():
        user_repo = current_domain.repository_for(User)
        user_repo.add(user)

    assert len(user._events) == 0
    assert len(user.account._events) == 0


class TestAggregateWithDatabaseAssignedIdentifier:
    def test_raising_an_event_before_the_first_save_fails(self, test_domain):
        enricher_calls = []
        test_domain.register_event_enricher(
            lambda event, aggregate: enricher_calls.append(event) or {}
        )
        order = Order(customer="ann")
        version, position = order._version, order._event_position

        with pytest.raises(InvalidOperationError) as exc:
            order.place()

        assert "`Order`" in str(exc.value)
        assert "`id`" in str(exc.value)
        assert "repository.add()" in str(exc.value)
        assert order._events == []
        assert order._version == version
        assert order._event_position == position
        assert enricher_calls == []

    def test_the_part_of_check_runs_before_the_identifier_check(self):
        order = Order(customer="ann")

        with pytest.raises(ConfigurationError) as exc:
            order.raise_(UserActivated(user_id="1"))

        assert "not associated with aggregate `Order`" in str(exc.value)

    def test_an_event_sourced_aggregate_is_told_to_generate_its_identifier(self):
        ledger = Ledger(name="cash")

        with pytest.raises(InvalidOperationError) as exc:
            ledger.raise_(LedgerOpened(name="cash"))

        assert str(exc.value) == (
            "`Ledger` cannot raise an event: it is event-sourced, so no database"
            " assigns its identifier `id`. Generate the identifier (for example,"
            " a UUID) instead."
        )
        assert ledger._events == []

    def test_an_unset_identifier_without_increment_is_not_rejected(self):
        coupon = Coupon(name="spring")
        assert coupon.code is None

        coupon.raise_(CouponIssued(name="spring"))

        assert len(coupon._events) == 1

    def test_an_explicitly_supplied_identifier_can_raise_events(self):
        order = Order(id=42, customer="ann")
        order.place()

        assert order._events[0]._metadata.headers.stream == "test::order-42"

    @pytest.mark.eventstore
    def test_raising_an_event_after_the_first_save_uses_the_assigned_identifier(
        self, test_domain
    ):
        repo = test_domain.repository_for(Order)
        order = Order(customer="ann")
        repo.add(order)
        assert order.id is not None

        order.place()
        assert order._events[0]._metadata.headers.stream == f"test::order-{order.id}"
        repo.add(order)

        stored = test_domain.event_store.read(f"test::order-{order.id}")
        assert [message.metadata.headers.type for message in stored] == [
            OrderPlaced.__type__
        ]

    @pytest.mark.eventstore
    def test_two_saved_aggregates_write_to_their_own_streams(self, test_domain):
        repo = test_domain.repository_for(Order)
        first, second = Order(customer="ann"), Order(customer="bob")
        repo.add(first)
        repo.add(second)

        for order in (first, second):
            order.place()
            repo.add(order)

        assert first.id != second.id
        for order in (first, second):
            stored = test_domain.event_store.read(f"test::order-{order.id}")
            assert [message.data["customer"] for message in stored] == [order.customer]

    @pytest.mark.eventstore
    def test_fact_events_carry_the_assigned_identifier(self, test_domain):
        ticket = Ticket(title="first")
        test_domain.repository_for(Ticket).add(ticket)

        stored = test_domain.event_store.read(f"test::ticket-fact-{ticket.id}")
        assert len(stored) == 1
        assert stored[0].data["id"] == ticket.id

    def test_a_child_entity_of_an_unsaved_aggregate_fails_the_same_way(self):
        # User code cannot reach this state: `add_lines()` and the constructor
        # refuse to attach a child to an aggregate whose identifier is unset.
        # The test sets the root through the internal hook to cover the
        # delegation from entity `raise_` to the root.
        order = Order(customer="ann")
        line = OrderLine(sku="A1")
        line._set_root_and_owner(order, order)

        with pytest.raises(InvalidOperationError) as root_exc:
            order.place()
        with pytest.raises(InvalidOperationError) as child_exc:
            line.discontinue()

        assert str(child_exc.value) == str(root_exc.value)
        assert order._events == []
