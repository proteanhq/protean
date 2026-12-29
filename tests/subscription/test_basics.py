import pytest

from protean import Aggregate, Event, EventHandler, Subscriber
from protean.server import Engine
from protean.utils import fqn
from protean.utils.mixins import handle


class Registered(Event, part_of="User"):
    id: str | None = None
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class User(Aggregate, event_sourced=True):
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None

    @classmethod
    def register(cls, id, email, name, password_hash):
        user = User(id=id, email=email, name=name, password_hash=password_hash)
        user.raise_(
            Registered(id=id, email=email, name=name, password_hash=password_hash)
        )

        return user


class UserEventHandler(EventHandler, part_of=User):
    @handle(Registered)
    def send_notification(self, event: Registered) -> None:
        pass


class UserSubscriber(Subscriber, stream="user"):
    @handle(Registered)
    def send_notification(self, event: Registered) -> None:
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(UserEventHandler)
    test_domain.register(UserSubscriber)
    test_domain.init(traverse=False)


def test_subscriber_class_name_is_set_on_subscription_init(test_domain):
    engine = Engine(test_domain, test_mode=True)
    assert (
        engine._subscriptions[fqn(UserEventHandler)].subscriber_class_name
        == "UserEventHandler"
    )
    assert (
        engine._broker_subscriptions[fqn(UserSubscriber)].subscriber_class_name
        == "UserSubscriber"
    )
