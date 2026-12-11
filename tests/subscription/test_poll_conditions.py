import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.subscriber import BaseSubscriber
from protean.fields import Identifier, String
from protean.server import Engine
from protean.utils import fqn
from protean.utils.mixins import handle


class User(BaseAggregate):
    email: String()
    name: String()


class Registered(BaseEvent):
    id: Identifier()
    email: String()
    name: String()


class UserEventHandler(BaseEventHandler):
    @handle(Registered)
    def send_activation_email(self, event: Registered) -> None:
        pass


class DummyTestSubscriber(BaseSubscriber):
    def __call__(self, data: dict):
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User, event_sourced=True)
    test_domain.register(Registered, part_of=User)
    test_domain.register(UserEventHandler, part_of=User)
    test_domain.register(DummyTestSubscriber, stream="test_stream")
    test_domain.init(traverse=False)


@pytest.mark.asyncio
async def test_subscription_test_mode_branch_explicitly(test_domain):
    engine = Engine(test_domain, test_mode=True)
    subscription = engine._subscriptions[fqn(UserEventHandler)]

    assert engine.test_mode is True

    iteration_count = 0

    async def controlled_tick():
        nonlocal iteration_count
        iteration_count += 1
        # The poll() loop calls the second tick only after its test-mode sleep.
        if iteration_count >= 2:
            subscription.keep_going = False

    subscription.tick = controlled_tick

    await subscription.poll()

    assert iteration_count >= 2


@pytest.mark.asyncio
async def test_broker_subscription_test_mode_branch_explicitly(test_domain):
    engine = Engine(test_domain, test_mode=True)
    subscription = engine._broker_subscriptions[fqn(DummyTestSubscriber)]

    assert engine.test_mode is True

    iteration_count = 0

    async def controlled_tick():
        nonlocal iteration_count
        iteration_count += 1
        # The poll() loop calls the second tick only after its test-mode sleep.
        if iteration_count >= 2:
            subscription.keep_going = False

    subscription.tick = controlled_tick

    await subscription.poll()

    assert iteration_count >= 2


@pytest.mark.asyncio
async def test_subscription_non_test_mode_branch(test_domain):
    engine = Engine(test_domain, test_mode=False)
    subscription = engine._subscriptions[fqn(UserEventHandler)]

    assert engine.test_mode is False

    iteration_count = 0

    async def controlled_tick():
        nonlocal iteration_count
        iteration_count += 1
        # Outside test mode, every tick is followed by a full tick_interval pause.
        if iteration_count >= 1:
            subscription.keep_going = False

    subscription.tick = controlled_tick

    # The one pause after the tick lasts tick_interval.
    subscription.tick_interval = 0.001

    await subscription.poll()

    assert iteration_count >= 1


@pytest.mark.asyncio
async def test_broker_subscription_non_test_mode_branch(test_domain):
    engine = Engine(test_domain, test_mode=False)
    subscription = engine._broker_subscriptions[fqn(DummyTestSubscriber)]

    assert engine.test_mode is False

    iteration_count = 0

    async def controlled_tick():
        nonlocal iteration_count
        iteration_count += 1
        # Outside test mode, every tick is followed by a full tick_interval pause.
        if iteration_count >= 1:
            subscription.keep_going = False

    subscription.tick = controlled_tick

    # The one pause after the tick lasts tick_interval.
    subscription.tick_interval = 0.001

    await subscription.poll()

    assert iteration_count >= 1
