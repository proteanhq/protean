import asyncio
import inspect
import threading
from datetime import UTC, datetime
from unittest.mock import patch
from uuid import uuid4

import pytest

from protean import Aggregate, Event, EventHandler
from protean.core.aggregate import apply
from protean.fields import DateTime, Identifier, String
from protean.server import Engine
from protean.utils import Processing, fqn
from protean.utils.mixins import handle


def dummy(*args):
    pass


class Sent(Event, part_of="Email"):
    id = Identifier()
    email = String()
    sent_at = DateTime()


class Email(Aggregate, event_sourced=True):
    email = String()
    sent_at = DateTime()

    @apply
    def on_sent(self, event: Sent) -> None:
        self.id = event.id
        self.email = event.email
        self.sent_at = event.sent_at


class EmailEventHandler(EventHandler, stream_category="email"):
    @handle(Sent)
    def record_sent_email(self, event: Sent) -> None:
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.config["event_processing"] = Processing.ASYNC.value

    test_domain.register(Email)
    test_domain.register(Sent)
    test_domain.register(EmailEventHandler)
    test_domain.init(traverse=False)


@pytest.fixture
def subscription(test_domain):
    engine = Engine(test_domain, test_mode=True)
    return engine._subscriptions[fqn(EmailEventHandler)]


class TestWritePositionAsync:
    @pytest.mark.asyncio
    async def test_write_position_is_coroutine(self, subscription):
        assert inspect.iscoroutinefunction(subscription.write_position)

    @pytest.mark.asyncio
    async def test_write_position_uses_to_thread(self, subscription):
        with patch("asyncio.to_thread", wraps=asyncio.to_thread) as mock_to_thread:
            await subscription.write_position(5)

        mock_to_thread.assert_called_once()
        args = mock_to_thread.call_args
        assert args[0][0] == subscription.event_store._write_message

    @pytest.mark.asyncio
    async def test_write_position_resets_counter(self, subscription):
        subscription.messages_since_last_position_write = 15
        await subscription.write_position(10)
        assert subscription.messages_since_last_position_write == 0

    @pytest.mark.asyncio
    async def test_write_position_persists(self, subscription):
        await subscription.write_position(42)
        position = await subscription.fetch_last_position()
        assert position == 42


class TestFetchLastPositionAsync:
    @pytest.mark.asyncio
    async def test_fetch_last_position_is_coroutine(self, subscription):
        assert inspect.iscoroutinefunction(subscription.fetch_last_position)

    @pytest.mark.asyncio
    async def test_fetch_last_position_uses_to_thread(self, subscription):
        with patch("asyncio.to_thread", wraps=asyncio.to_thread) as mock_to_thread:
            await subscription.fetch_last_position()

        mock_to_thread.assert_called_once()
        args = mock_to_thread.call_args
        assert args[0][0] == subscription.event_store._get_last_stream_message

    @pytest.mark.asyncio
    async def test_fetch_last_position_returns_minus_one_initially(self, subscription):
        position = await subscription.fetch_last_position()
        assert position == -1

    @pytest.mark.asyncio
    async def test_fetch_last_position_returns_written_value(self, subscription):
        await subscription.write_position(99)
        position = await subscription.fetch_last_position()
        assert position == 99


class TestGetNextBatchAsync:
    @pytest.mark.asyncio
    async def test_get_next_batch_is_coroutine(self, subscription):
        assert inspect.iscoroutinefunction(subscription.get_next_batch_of_messages)

    @pytest.mark.asyncio
    async def test_get_next_batch_uses_to_thread(self, subscription):
        with patch("asyncio.to_thread", wraps=asyncio.to_thread) as mock_to_thread:
            await subscription.get_next_batch_of_messages()

        mock_to_thread.assert_called_once()
        args = mock_to_thread.call_args
        assert args[0][0] == subscription.event_store.read

    @pytest.mark.asyncio
    async def test_get_next_batch_for_all_uses_to_thread(self, subscription):
        subscription.stream_category = "$all"

        with patch("asyncio.to_thread", wraps=asyncio.to_thread) as mock_to_thread:
            await subscription.get_next_batch_of_messages()

        mock_to_thread.assert_called_once()
        args = mock_to_thread.call_args
        assert args[0][0] == subscription.event_store._read_with_snapshot_positions

    @pytest.mark.asyncio
    async def test_get_next_batch_returns_empty_when_no_messages(self, subscription):
        messages = await subscription.get_next_batch_of_messages()
        assert messages == []

    @pytest.mark.asyncio
    async def test_get_next_batch_returns_messages(self, test_domain, subscription):
        email = Email(
            id=str(uuid4()), email="test@example.com", sent_at=datetime.now(UTC)
        )
        event = Sent(id=email.id, email="test@example.com", sent_at=datetime.now(UTC))
        email.raise_(event)
        test_domain.event_store.append(email._events[0])

        messages = await subscription.get_next_batch_of_messages()
        assert len(messages) == 1


class TestConcurrentExecution:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "store_method, call",
        [
            ("_get_last_stream_message", lambda sub: sub.fetch_last_position()),
            ("_write_message", lambda sub: sub.write_position(1)),
        ],
        ids=["fetch_last_position", "write_position"],
    )
    async def test_store_calls_do_not_block_event_loop(
        self, subscription, store_method, call
    ):
        released = threading.Event()
        released_while_blocked: list[bool] = []
        store = subscription.event_store
        real_method = getattr(store, store_method)

        def blocking_call(*args, **kwargs):
            # On the event-loop thread, this wait times out before fast_task runs.
            released_while_blocked.append(released.wait(timeout=2))
            return real_method(*args, **kwargs)

        async def fast_task():
            released.set()

        with patch.object(store, store_method, blocking_call):
            await asyncio.gather(call(subscription), fast_task())

        assert released_while_blocked == [True]
