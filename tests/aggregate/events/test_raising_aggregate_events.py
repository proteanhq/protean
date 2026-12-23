from enum import Enum

import pytest

from protean import Aggregate, Entity, Event
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ConfigurationError
from protean.fields import Auto, HasOne, Identifier, String
from protean.utils.globals import current_domain


class UserStatus(Enum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class Account(Entity, part_of="User"):
    password_hash: String(max_length=512)

    def change_password(self, password):
        self.password_hash = password
        self.raise_(PasswordChanged(account_id=self.id, user_id=self.user_id))


class PasswordChanged(Event, part_of="User"):
    account_id: Identifier(required=True)
    user_id: Identifier(required=True)


class User(Aggregate):
    name: String(max_length=50, required=True)
    email: String(required=True)
    status: String(choices=UserStatus)

    account = HasOne(Account)

    def activate(self):
        self.raise_(UserActivated(user_id=self.id))

    def change_name(self, name):
        self.raise_(UserRenamed(user_id=self.id, name=name))


class UserActivated(Event, part_of=User):
    user_id: Identifier(required=True)


class UserRenamed(Event, part_of=User):
    user_id: Identifier(required=True)
    name: String(required=True, max_length=50)


class Order(Aggregate):
    id = Auto(identifier=True)
    customer: String(required=True)

    def place(self):
        self.raise_(OrderPlaced(order_id=self.id, customer=self.customer))


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier()
    customer: String()


class Coupon(Aggregate):
    code: Identifier(identifier=True, default=None)
    name: String()


class CouponIssued(Event, part_of=Coupon):
    name: String()


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Account)
    test_domain.register(UserActivated)
    test_domain.register(UserRenamed)
    test_domain.register(PasswordChanged)
    test_domain.register(Order)
    test_domain.register(OrderPlaced)
    test_domain.register(Coupon)
    test_domain.register(CouponIssued)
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


class TestStreamOfARaisedEvent:
    def test_an_unsaved_aggregate_raises_into_the_stream_of_its_identifier(self):
        order = Order(customer="ann")

        order.place()

        assert order.id is not None
        assert order._events[0].order_id == order.id
        assert order._events[0]._metadata.headers.stream == f"test::order-{order.id}"

    def test_an_event_of_another_aggregate_raises(self):
        order = Order(customer="ann")

        with pytest.raises(ConfigurationError) as exc:
            order.raise_(UserActivated(user_id="1"))

        assert "not associated with aggregate `Order`" in str(exc.value)

    def test_an_unset_identifier_is_not_rejected(self):
        coupon = Coupon(name="spring")
        assert coupon.code is None

        coupon.raise_(CouponIssued(name="spring"))

        assert len(coupon._events) == 1

    def test_an_explicitly_supplied_identifier_can_raise_events(self):
        order = Order(id="42", customer="ann")
        order.place()

        assert order._events[0]._metadata.headers.stream == "test::order-42"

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
