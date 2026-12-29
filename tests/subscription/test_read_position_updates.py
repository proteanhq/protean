import asyncio
import logging
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from protean import Aggregate, Event, EventHandler
from protean.core.aggregate import apply
from protean.server import Engine
from protean.server.subscription import TEST_MODE_MAX_TICK_PAUSE
from protean.utils import Processing, fqn
from protean.utils.mixins import handle
from tests.support.waiting import wait_for_event


def dummy(*args):
    pass


class Registered(Event, part_of="User"):
    id: str | None = None
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


class Activated(Event, part_of="User"):
    id: str | None = None
    activated_at: datetime | None = None


class Sent(Event, part_of="Email"):
    id: str | None = None
    email: str | None = None
    sent_at: datetime | None = None


class User(Aggregate, event_sourced=True):
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None

    @apply
    def on_registered(self, event: Registered) -> None:
        self.id = event.id
        self.email = event.email
        self.name = event.name
        self.password_hash = event.password_hash

    @apply
    def on_activated(self, event: Activated) -> None:
        pass


class Email(Aggregate, event_sourced=True):
    email: str | None = None
    sent_at: datetime | None = None

    @apply
    def on_sent(self, event: Sent) -> None:
        self.id = event.id
        self.email = event.email
        self.sent_at = event.sent_at


class UserEventHandler(EventHandler, part_of=User):
    @handle(Registered)
    def send_activation_email(self, event: Registered) -> None:
        dummy(event)

    @handle(Activated)
    def provision_user(self, event: Activated) -> None:
        dummy(event)

    @handle(Activated)
    def send_welcome_email(self, event: Activated) -> None:
        dummy(event)


class EmailEventHandler(EventHandler, stream_category="email"):
    @handle(Sent)
    def record_sent_email(self, event: Sent) -> None:
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.config["event_processing"] = Processing.ASYNC.value

    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(Activated)
    test_domain.register(UserEventHandler)
    test_domain.register(Email)
    test_domain.register(Sent)
    test_domain.register(EmailEventHandler)
    test_domain.init(traverse=False)


@pytest.mark.asyncio
async def test_initial_read_position(test_domain):
    engine = Engine(test_domain, test_mode=True)
    email_event_handler_subscription = engine._subscriptions[fqn(EmailEventHandler)]

    assert email_event_handler_subscription.current_position == -1

    last_written_position = await email_event_handler_subscription.fetch_last_position()
    assert last_written_position == -1


@pytest.mark.asyncio
async def test_write_position_after_interval(test_domain):
    engine = Engine(test_domain, test_mode=True)
    email_event_handler_subscription = engine._subscriptions[fqn(EmailEventHandler)]

    await email_event_handler_subscription.load_position_on_start()
    await email_event_handler_subscription.update_current_position_to_store()

    email_address = "john.doe@gmail.com"
    sent_at = datetime.now(UTC)
    email = Email(id=str(uuid4()), email=email_address, sent_at=sent_at)
    event = Sent(id=email.id, email=email_address, sent_at=sent_at)
    email.raise_(event)

    last_written_position = await email_event_handler_subscription.fetch_last_position()
    # -1 means no position has been written.
    assert last_written_position == -1

    test_domain.event_store.append(email._events[0])

    await email_event_handler_subscription.tick()

    last_written_position = await email_event_handler_subscription.fetch_last_position()
    assert email_event_handler_subscription.current_position == 1
    # One message is below the default position write interval of 10.
    assert last_written_position == -1

    # Fifteen messages pass the default position write interval of 10.
    for _ in range(15):
        email.raise_(event)
        test_domain.event_store.append(email._events[-1])

    await email_event_handler_subscription.tick()
    last_written_position = await email_event_handler_subscription.fetch_last_position()

    # The subscription reads 100 messages per tick, so the second tick reads all
    # 15. The category read pages by global_position, so no message is skipped
    # between ticks.
    assert email_event_handler_subscription.current_position == 16
    # The write after 10 messages stores the 10th message's global_position.
    assert last_written_position == 10

    await email_event_handler_subscription.tick()
    last_written_position = await email_event_handler_subscription.fetch_last_position()
    # The previous tick read every message. No new write interval was reached.
    assert email_event_handler_subscription.current_position == 16
    assert last_written_position == 10


@pytest.mark.asyncio
async def test_that_positions_are_not_written_when_already_in_sync(test_domain):
    engine = Engine(test_domain, test_mode=True)
    email_event_handler_subscription = engine._subscriptions[fqn(EmailEventHandler)]

    await email_event_handler_subscription.load_position_on_start()

    email_address = "john.doe@gmail.com"
    sent_at = datetime.now(UTC)
    email = Email(id=str(uuid4()), email=email_address, sent_at=sent_at)
    event = Sent(id=email.id, email=email_address, sent_at=sent_at)

    # Fifteen messages pass the default position write interval of 10.
    for _ in range(15):
        email.raise_(event)
        test_domain.event_store.append(email._events[-1])

    # Consume messages (By default, 10 messages per tick)
    await email_event_handler_subscription.tick()

    total_messages = len(test_domain.event_store.read("$all"))
    # The store holds the 15 events and one position write. The batch may add a
    # second position write at its end.
    assert total_messages in [16, 17]

    # The shutdown path makes this call.
    await email_event_handler_subscription.update_current_position_to_store()

    # The call adds one more position write when the write interval was reached.
    new_total = len(test_domain.event_store.read("$all"))
    assert new_total in [total_messages, total_messages + 1]
    # One batch processed all 15 messages.
    assert await email_event_handler_subscription.fetch_last_position() == 15


@pytest.mark.asyncio
async def test_subscription_poll_exits_when_keep_going_false(test_domain, caplog):
    engine = Engine(test_domain, test_mode=True)
    subscription = engine._subscriptions[fqn(UserEventHandler)]

    ticked = asyncio.Event()
    subscription.tick = AsyncMock(side_effect=ticked.set)

    poll_task = asyncio.create_task(subscription.poll())

    await wait_for_event(ticked, poll_task)

    subscription.keep_going = False

    await asyncio.wait_for(poll_task, timeout=1.0)

    assert poll_task.done()


@pytest.mark.asyncio
async def test_subscription_poll_exits_when_engine_shutting_down(test_domain, caplog):
    engine = Engine(test_domain, test_mode=True)
    subscription = engine._subscriptions[fqn(UserEventHandler)]

    ticked = asyncio.Event()
    subscription.tick = AsyncMock(side_effect=ticked.set)

    poll_task = asyncio.create_task(subscription.poll())

    await wait_for_event(ticked, poll_task)

    engine.shutting_down = True

    await asyncio.wait_for(poll_task, timeout=1.0)

    assert poll_task.done()


@pytest.mark.asyncio
async def test_subscription_poll_test_mode_caps_the_pause_between_ticks(
    test_domain, monkeypatch
):
    engine = Engine(test_domain, test_mode=True)
    subscription = engine._subscriptions[fqn(UserEventHandler)]
    subscription.tick_interval = 5

    pauses: list[float] = []
    real_sleep = asyncio.sleep

    async def recording_sleep(delay: float, *args, **kwargs) -> None:
        pauses.append(delay)
        await real_sleep(0)

    monkeypatch.setattr(asyncio, "sleep", recording_sleep)

    tick_call_count = 0

    async def mock_tick():
        nonlocal tick_call_count
        tick_call_count += 1
        if tick_call_count >= 3:
            subscription.keep_going = False

    subscription.tick = mock_tick

    await subscription.poll()

    assert tick_call_count == 3
    assert pauses == [TEST_MODE_MAX_TICK_PAUSE] * 3


def test_shutdown_writes_the_position_reached_in_the_drain_window(test_domain):
    """Write the position of a batch that shutdown interrupts.

    Shutdown starts while the batch is in flight. The batch finishes while
    shutdown drains. The subscription has not reached its position write
    interval by then. Shutdown still writes the position after the batch, so a
    restart does not handle the batch again.
    """
    engine = Engine(test_domain, test_mode=True)
    subscription = engine._subscriptions[fqn(EmailEventHandler)]

    email_address = "john.doe@gmail.com"
    email = Email(id=str(uuid4()), email=email_address, sent_at=datetime.now(UTC))
    for _ in range(3):
        email.raise_(Sent(id=email.id, email=email_address, sent_at=datetime.now(UTC)))
        test_domain.event_store.append(email._events[-1])

    handle_message = engine.handle_message

    async def pause_then_handle(handler, message, **kwargs):
        # Shutdown starts during this pause, before the first message is handled.
        await asyncio.sleep(0.02)
        return await handle_message(handler, message, **kwargs)

    engine.handle_message = pause_then_handle  # type: ignore[method-assign]

    async def run():
        await subscription.load_position_on_start()
        messages = await subscription.get_next_batch_of_messages()
        assert len(messages) == 3
        batch = asyncio.ensure_future(subscription.process_batch(messages))
        await asyncio.sleep(0.01)
        await engine.shutdown()
        return batch, messages[-1].metadata.event_store.global_position

    batch, last_position = engine.loop.run_until_complete(run())

    assert batch.result() == 3
    assert subscription.position_update_interval > 3
    # Shutdown stopped the engine's loop, so read the position on a new one.
    assert asyncio.run(subscription.fetch_last_position()) == last_position


def test_shutdown_logs_a_position_write_that_fails(test_domain, caplog):
    engine = Engine(test_domain, test_mode=True)
    subscription = engine._subscriptions[fqn(EmailEventHandler)]
    subscription.update_current_position_to_store = AsyncMock(
        side_effect=ConnectionError("store down")
    )

    with caplog.at_level(logging.ERROR, logger="protean.server.engine"):
        engine.loop.run_until_complete(engine.shutdown())

    failures = [
        r for r in caplog.records if r.getMessage() == "engine.position_write_failed"
    ]
    assert [r.subscriber for r in failures] == [fqn(EmailEventHandler)]
    assert failures[0].exc_info[1].args == ("store down",)
