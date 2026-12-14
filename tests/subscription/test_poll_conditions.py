import asyncio

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.subscriber import BaseSubscriber
from protean.fields import Identifier, String
from protean.server import Engine
from protean.server.subscription import TEST_MODE_MAX_TICK_PAUSE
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


@pytest.fixture
def pauses(monkeypatch) -> list[float]:
    """Replace ``asyncio.sleep`` with a recorder that skips the wait, and return the delays."""
    recorded: list[float] = []
    real_sleep = asyncio.sleep

    async def recording_sleep(delay: float, *args, **kwargs) -> None:
        recorded.append(delay)
        await real_sleep(0)

    monkeypatch.setattr(asyncio, "sleep", recording_sleep)
    return recorded


def _stop_after(subscription, ticks: int) -> None:
    count = 0

    async def tick() -> None:
        nonlocal count
        count += 1
        if count >= ticks:
            subscription.keep_going = False

    subscription.tick = tick


def _event_store_subscription(engine):
    return engine._subscriptions[fqn(UserEventHandler)]


def _broker_subscription(engine):
    return engine._broker_subscriptions[fqn(DummyTestSubscriber)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "get_subscription",
    [_event_store_subscription, _broker_subscription],
    ids=["event-store", "broker"],
)
async def test_test_mode_caps_the_pause_after_each_tick(
    test_domain, pauses, get_subscription
):
    subscription = get_subscription(Engine(test_domain, test_mode=True))
    subscription.tick_interval = 5
    _stop_after(subscription, 2)

    await subscription.poll()

    assert pauses == [TEST_MODE_MAX_TICK_PAUSE, TEST_MODE_MAX_TICK_PAUSE]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "get_subscription",
    [_event_store_subscription, _broker_subscription],
    ids=["event-store", "broker"],
)
async def test_outside_test_mode_the_pause_is_the_full_tick_interval(
    test_domain, pauses, get_subscription
):
    subscription = get_subscription(Engine(test_domain, test_mode=False))
    subscription.tick_interval = 5
    _stop_after(subscription, 1)

    await subscription.poll()

    assert pauses == [5]
