"""Run ``protean eventstore dlq`` against a domain driven to exhaustion.

The helpers run the recovery pass past ``max_retries``. The ``failed-*`` stream
then holds a real ``Exhausted`` record. Each test patches the CLI's ``load_domain`` to
return that domain, so the commands read its in-memory event store.
"""

from __future__ import annotations

import asyncio
from unittest.mock import patch
from uuid import uuid4

import pytest
from typer.testing import CliRunner

from protean import apply
from protean.cli import app
from protean.cli.result import EXIT_USAGE
from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.subscriber import BaseSubscriber
from protean.fields import Identifier, String
from protean.server import Engine
from protean.server.subscription.event_store_subscription import (
    EventStoreSubscription,
    FailedPositionStatus,
)
from protean.utils.dlq import collect_failed_streams, command_dispatcher_fqn
from protean.utils.eventing import EventStoreMeta, Message, MessageType, Metadata
from protean.utils.mixins import handle
from tests.cli._envelope import assert_envelope

runner = CliRunner()


class Registered(BaseEvent):
    id = Identifier()
    email = String()
    name = String()


class User(BaseAggregate):
    email = String()
    name = String()

    @apply
    def on_registered(self, event: Registered) -> None:
        self.email = event.email
        self.name = event.name


class AlwaysFailingEventHandler(BaseEventHandler):
    """Fail on every event, so the subscription exhausts its position."""

    @handle(Registered)
    def handle_registered(self, event):
        raise RuntimeError("Permanent failure")


class NotifySubscriber(BaseSubscriber):
    """A broker subscriber, which has no failed-positions stream in the event store."""

    def __call__(self, payload: dict) -> None:
        pass


def _create_message(global_position: int, stream_position: int, stream_name: str):
    user_id = str(uuid4())
    user = User(id=user_id, email="test@example.com", name="Test")
    user.raise_(Registered(id=user_id, email="test@example.com", name="Test"))

    message = Message.from_domain_object(user._events[-1])
    metadata_dict = message.metadata.to_dict()
    metadata_dict["event_store"] = EventStoreMeta(
        position=stream_position, global_position=global_position
    )
    metadata_dict["domain"]["asynchronous"] = True
    if metadata_dict.get("headers"):
        metadata_dict["headers"]["stream"] = stream_name
    else:
        metadata_dict["headers"] = {"stream": stream_name}
    message.metadata = Metadata(**metadata_dict)
    return message


def _write_event_to_store(test_domain, msg: Message) -> None:
    test_domain.event_store._adapter.write_message(
        msg.metadata.headers.stream,
        msg.metadata.headers.type,
        msg.data,
        metadata=msg.metadata.to_dict(),
    )


def _register(test_domain) -> None:
    test_domain.register(User, event_sourced=True)
    test_domain.register(Registered, part_of=User)
    test_domain.register(AlwaysFailingEventHandler, part_of=User)
    test_domain.init(traverse=False)


def _drive_to_exhaustion(
    test_domain,
    *,
    max_retries: int = 2,
    stream_name: str | None = None,
) -> Message:
    stream_name = stream_name or f"test-{uuid4()}"
    # The CLI derives the failed-positions stream from the aggregate's category.
    category = User.meta_.stream_category
    engine = Engine(domain=test_domain, test_mode=False)
    sub = EventStoreSubscription(
        engine,
        category,
        AlwaysFailingEventHandler,
        messages_per_tick=10,
        position_update_interval=1,
        max_retries=max_retries,
        enable_recovery=True,
        recovery_interval_seconds=0,
        retry_delay_seconds=0,
    )

    msg = _create_message(global_position=1, stream_position=0, stream_name=stream_name)
    _write_event_to_store(test_domain, msg)

    async def drive() -> None:
        await sub.process_batch([msg])
        # One extra pass beyond max_retries takes the position terminal.
        for _ in range(max_retries + 1):
            await sub.run_recovery_pass()

    try:
        asyncio.run(drive())
    finally:
        # asyncio.run never uses the event loop that Engine() opens. The helper
        # closes that loop, so the suite does not leak loops across tests.
        engine.loop.close()
    return msg


def _record_failed_only(test_domain, *, stream_name: str | None = None) -> None:
    stream_name = stream_name or f"test-{uuid4()}"
    category = User.meta_.stream_category
    engine = Engine(domain=test_domain, test_mode=False)
    sub = EventStoreSubscription(
        engine,
        category,
        AlwaysFailingEventHandler,
        messages_per_tick=10,
        position_update_interval=1,
        # One retry stays under this limit, so the position stays FAILED.
        max_retries=100,
        enable_recovery=True,
        recovery_interval_seconds=0,
        retry_delay_seconds=0,
    )

    msg = _create_message(global_position=1, stream_position=0, stream_name=stream_name)
    _write_event_to_store(test_domain, msg)

    async def drive() -> None:
        await sub.process_batch([msg])
        await sub.run_recovery_pass()

    try:
        asyncio.run(drive())
    finally:
        engine.loop.close()


class TestEventstoreDlqList:
    def test_lists_exhausted_position(self, test_domain):
        _register(test_domain)
        _drive_to_exhaustion(test_domain)

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            # Widen the terminal so rich does not wrap the long handler FQN.
            result = runner.invoke(
                app,
                ["eventstore", "dlq", "list", "--domain", "x.py"],
                env={"COLUMNS": "200"},
            )

        assert result.exit_code == 0, result.output
        assert "AlwaysFailingEventHandler" in result.output
        assert User.meta_.stream_category in result.output
        assert "1 exhausted position(s)" in result.output

    def test_empty_when_no_exhausted_positions(self, test_domain):
        _register(test_domain)
        _record_failed_only(test_domain)

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app, ["eventstore", "dlq", "list", "--domain", "x.py"]
            )

        assert result.exit_code == 0, result.output
        assert "No exhausted positions." in result.output

    def test_only_failed_position_is_not_listed(self, test_domain):
        _register(test_domain)
        _record_failed_only(test_domain)

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app, ["eventstore", "dlq", "list", "--domain", "x.py", "--json"]
            )

        assert result.exit_code == 0, result.output
        env = assert_envelope(result.stdout)
        assert env["status"] == "pass"
        assert env["data"]["subscriptions"] == []

    def test_json_lists_exhausted_position(self, test_domain):
        _register(test_domain)
        _drive_to_exhaustion(test_domain)

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app, ["eventstore", "dlq", "list", "--domain", "x.py", "--json"]
            )

        assert result.exit_code == 0, result.output
        env = assert_envelope(result.stdout)
        assert env["status"] == "pass"
        subs = env["data"]["subscriptions"]
        assert len(subs) == 1
        assert subs[0]["stream_category"] == User.meta_.stream_category
        assert subs[0]["exhausted"] == [1]

    def test_broker_subscriber_is_excluded(self, test_domain):
        _register(test_domain)
        test_domain.register(NotifySubscriber, stream="person_added")
        test_domain.init(traverse=False)
        _drive_to_exhaustion(test_domain)

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app, ["eventstore", "dlq", "list", "--domain", "x.py", "--json"]
            )

        assert result.exit_code == 0, result.output
        env = assert_envelope(result.stdout)
        categories = [s["stream_category"] for s in env["data"]["subscriptions"]]
        assert "person_added" not in categories
        assert User.meta_.stream_category in categories

    def test_command_handler_reports_dispatcher_identity(self, test_domain):
        @test_domain.aggregate
        class Order:
            total: str

        @test_domain.command(part_of=Order)
        class PlaceOrder:
            total: str

        @test_domain.command_handler(part_of=Order)
        class OrderCommandHandler:
            @handle(PlaceOrder)
            def place(self, command):
                pass

        test_domain.init(traverse=False)

        # A command handler's stream is the ``...:command`` stream. The handler
        # name does not give the dispatcher's failed stream, so the test takes
        # the stream from discovery.
        info, stream = next(
            p for p in collect_failed_streams(test_domain) if p[0].is_command_handler
        )
        category = info.stream_category
        test_domain.event_store._adapter.write_message(
            stream,
            FailedPositionStatus.EXHAUSTED.value,
            {
                "position": 7,
                "message_type": "PlaceOrder",
                "message_id": str(uuid4()),
                "retry_count": 3,
                "stream_name": f"{category}-{uuid4()}",
                "stream_position": 0,
            },
            metadata={
                "headers": {
                    "type": FailedPositionStatus.EXHAUSTED.value,
                    "stream": stream,
                },
                "domain": {
                    "kind": MessageType.READ_POSITION.value,
                    "origin_stream": category,
                },
            },
        )

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app, ["eventstore", "dlq", "list", "--domain", "x.py", "--json"]
            )

        assert result.exit_code == 0, result.output
        env = assert_envelope(result.stdout)
        sub = next(
            s for s in env["data"]["subscriptions"] if s["stream_category"] == category
        )
        # The engine runs all handlers of a command stream in one CommandDispatcher
        # subscription. That subscription writes the exhausted records under the
        # dispatcher's stream. Naming the concrete handler class would misidentify
        # the writer and hide its sibling handlers.
        assert sub["handler"] == command_dispatcher_fqn(category)
        assert sub["exhausted"] == [7]

    def test_unknown_subscription_is_usage_error(self, test_domain):
        _register(test_domain)
        _drive_to_exhaustion(test_domain)

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app,
                [
                    "eventstore",
                    "dlq",
                    "list",
                    "--domain",
                    "x.py",
                    "--subscription",
                    "nope",
                ],
            )

        assert result.exit_code == EXIT_USAGE
        assert "No event-store subscription found" in result.output


class TestEventstoreDlqInspect:
    def test_inspect_reads_failing_event(self, test_domain):
        _register(test_domain)
        _drive_to_exhaustion(test_domain)

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app, ["eventstore", "dlq", "inspect", "1", "--domain", "x.py"]
            )

        assert result.exit_code == 0, result.output
        assert "Registered" in result.output
        assert "test@example.com" in result.output

    def test_inspect_json_has_four_keys(self, test_domain):
        _register(test_domain)
        _drive_to_exhaustion(test_domain)

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app, ["eventstore", "dlq", "inspect", "1", "--domain", "x.py", "--json"]
            )

        assert result.exit_code == 0, result.output
        env = assert_envelope(result.stdout)
        assert env["status"] == "pass"
        data = env["data"]
        assert data["position"] == 1
        assert "Registered" in data["type"]
        assert data["global_position"] is not None
        assert data["data"]["email"] == "test@example.com"

    def test_inspect_falls_back_to_origin_stream_for_old_records(self, test_domain):
        from protean.server.subscription.event_store_subscription import (
            FailedPositionStatus,
        )
        from protean.utils import fqn
        from protean.utils.dlq import failed_positions_stream

        _register(test_domain)
        store = test_domain.event_store
        category = User.meta_.stream_category  # The category is "test::user".

        # The failing event lives in a stream under the origin category, so a
        # category read by global position can find it.
        store._adapter.write_message(
            f"{category}-abc",
            "Test.Registered.v1",
            {"id": "abc", "email": "old@example.com", "name": "Old"},
            metadata={
                "headers": {
                    "id": "evt-1",
                    "type": "Test.Registered.v1",
                    "stream": f"{category}-abc",
                },
                "domain": {"kind": "EVENT"},
            },
        )
        global_position = store.read(category, position=1, limit=1)[
            0
        ].metadata.event_store.global_position

        # The record predates the enrichment that adds stream_name and
        # stream_position, so it has neither.
        failed_stream = failed_positions_stream(
            fqn(AlwaysFailingEventHandler), category
        )
        store._adapter.write_message(
            failed_stream,
            FailedPositionStatus.EXHAUSTED.value,
            {
                "position": global_position,
                "message_type": "Test.Registered.v1",
                "message_id": "evt-1",
                "retry_count": 3,
            },
            metadata={
                "headers": {
                    "id": "rec-1",
                    "type": FailedPositionStatus.EXHAUSTED.value,
                    "stream": failed_stream,
                },
                "domain": {"kind": "read_position", "origin_stream": category},
            },
        )

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app,
                [
                    "eventstore",
                    "dlq",
                    "inspect",
                    str(global_position),
                    "--domain",
                    "x.py",
                ],
            )

        assert result.exit_code == 0, result.output
        assert "old@example.com" in result.output

    def test_inspect_refuses_when_the_stream_stops_short_of_the_position(
        self, test_domain
    ):
        """A stream position past the stream's end reads as unreadable.

        A restore that dropped the stream's tail leaves such a record.
        """
        from protean.server.subscription.event_store_subscription import (
            FailedPositionStatus,
        )
        from protean.utils import fqn
        from protean.utils.dlq import failed_positions_stream

        _register(test_domain)
        store = test_domain.event_store._adapter
        category = User.meta_.stream_category
        stream = f"{category}-abc"

        store.write_message(
            stream,
            "Test.Registered.v1",
            {"id": "abc", "email": "only@example.com", "name": "Only"},
            metadata={
                "headers": {
                    "id": "evt-only",
                    "type": "Test.Registered.v1",
                    "stream": stream,
                },
                "domain": {"kind": "EVENT"},
            },
        )

        failed_stream = failed_positions_stream(
            fqn(AlwaysFailingEventHandler), category
        )
        store.write_message(
            failed_stream,
            FailedPositionStatus.EXHAUSTED.value,
            {
                "position": 9,
                "message_type": "Test.Registered.v1",
                "message_id": "evt-gone",
                "retry_count": 3,
                "stream_name": stream,
                "stream_position": 5,  # The stream ends at position 0.
            },
            metadata={
                "headers": {
                    "id": "rec-short",
                    "type": FailedPositionStatus.EXHAUSTED.value,
                    "stream": failed_stream,
                },
                "domain": {"kind": "read_position", "origin_stream": category},
            },
        )

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app, ["eventstore", "dlq", "inspect", "9", "--domain", "x.py"]
            )

        assert result.exit_code == EXIT_USAGE
        assert "Could not re-read the event" in result.output

    def test_inspect_refuses_when_the_re_read_lands_on_another_message(
        self, test_domain
    ):
        from protean.server.subscription.event_store_subscription import (
            FailedPositionStatus,
        )
        from protean.utils import fqn
        from protean.utils.dlq import failed_positions_stream

        _register(test_domain)
        store = test_domain.event_store
        category = User.meta_.stream_category

        store._adapter.write_message(
            f"{category}-abc",
            "Test.Registered.v1",
            {"id": "abc", "email": "later@example.com", "name": "Later"},
            metadata={
                "headers": {
                    "id": "evt-later",
                    "type": "Test.Registered.v1",
                    "stream": f"{category}-abc",
                },
                "domain": {"kind": "EVENT"},
            },
        )
        stored_at = store.read(category, position=0, limit=1)[
            0
        ].metadata.event_store.global_position
        missing = stored_at - 1

        failed_stream = failed_positions_stream(
            fqn(AlwaysFailingEventHandler), category
        )
        store._adapter.write_message(
            failed_stream,
            FailedPositionStatus.EXHAUSTED.value,
            {
                "position": missing,
                "message_type": "Test.Registered.v1",
                "message_id": "evt-gone",
                "retry_count": 3,
            },
            metadata={
                "headers": {
                    "id": "rec-gone",
                    "type": FailedPositionStatus.EXHAUSTED.value,
                    "stream": failed_stream,
                },
                "domain": {"kind": "read_position", "origin_stream": category},
            },
        )

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app, ["eventstore", "dlq", "inspect", str(missing), "--domain", "x.py"]
            )

        assert result.exit_code == EXIT_USAGE
        assert "Could not re-read the event" in result.output
        # Store reads are inclusive. A read from the missing position returns the
        # next message in the category. Printing that message would show an
        # unrelated event under the requested position.
        assert "later@example.com" not in result.output

    def test_inspect_unknown_position_is_usage_error(self, test_domain):
        _register(test_domain)
        _drive_to_exhaustion(test_domain)

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app, ["eventstore", "dlq", "inspect", "999", "--domain", "x.py"]
            )

        assert result.exit_code == EXIT_USAGE
        assert "No exhausted position 999 found" in result.output

    @pytest.mark.parametrize(
        "later", [FailedPositionStatus.RESOLVED, FailedPositionStatus.PURGED]
    )
    def test_inspect_refuses_a_position_cleared_after_exhaustion(
        self, test_domain, later
    ):
        _register(test_domain)
        _drive_to_exhaustion(test_domain)
        failed_stream = collect_failed_streams(test_domain)[0][1]
        test_domain.event_store._adapter.write_message(
            failed_stream,
            later.value,
            {"position": 1, "message_id": str(uuid4()), "retry_count": 2},
            metadata={
                "headers": {"type": later.value, "stream": failed_stream},
                "domain": {"kind": MessageType.READ_POSITION.value},
            },
        )

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app, ["eventstore", "dlq", "inspect", "1", "--domain", "x.py"]
            )

        assert result.exit_code == EXIT_USAGE
        assert "No exhausted position 1 found" in result.output

    def test_inspect_unknown_subscription_is_usage_error(self, test_domain):
        _register(test_domain)
        _drive_to_exhaustion(test_domain)

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app,
                [
                    "eventstore",
                    "dlq",
                    "inspect",
                    "1",
                    "--domain",
                    "x.py",
                    "--subscription",
                    "nope",
                ],
            )

        assert result.exit_code == EXIT_USAGE
        assert "No event-store subscription found" in result.output

    def test_inspect_unreadable_event_is_usage_error(self, test_domain):
        from protean.server.subscription.event_store_subscription import (
            FailedPositionStatus,
        )
        from protean.utils import fqn
        from protean.utils.dlq import failed_positions_stream

        _register(test_domain)
        store = test_domain.event_store._adapter
        category = User.meta_.stream_category
        failed_stream = failed_positions_stream(
            fqn(AlwaysFailingEventHandler), category
        )
        # The record has no stream location and no origin stream.
        store.write_message(
            failed_stream,
            FailedPositionStatus.EXHAUSTED.value,
            {
                "position": 7,
                "message_type": "Test.Registered.v1",
                "message_id": "evt-x",
                "retry_count": 3,
                "stream_name": None,
                "stream_position": None,
            },
            metadata={
                "headers": {
                    "id": "rec-x",
                    "type": FailedPositionStatus.EXHAUSTED.value,
                    "stream": failed_stream,
                },
                "domain": {"kind": "read_position"},
            },
        )

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app, ["eventstore", "dlq", "inspect", "7", "--domain", "x.py"]
            )

        assert result.exit_code == EXIT_USAGE
        assert "Could not re-read the event" in result.output

    def test_list_skips_malformed_records(self, test_domain):
        from protean.server.subscription.event_store_subscription import (
            FailedPositionStatus,
        )
        from protean.utils import fqn
        from protean.utils.dlq import failed_positions_stream

        _register(test_domain)
        store = test_domain.event_store._adapter
        category = User.meta_.stream_category
        failed_stream = failed_positions_stream(
            fqn(AlwaysFailingEventHandler), category
        )
        store.write_message(
            failed_stream,
            FailedPositionStatus.EXHAUSTED.value,
            {"message_type": "Test.Registered.v1"},  # The record has no position.
            metadata={
                "headers": {
                    "id": "rec-bad",
                    "type": FailedPositionStatus.EXHAUSTED.value,
                    "stream": failed_stream,
                },
                "domain": {"kind": "read_position"},
            },
        )

        with patch("protean.cli.eventstore.load_domain", return_value=test_domain):
            result = runner.invoke(
                app, ["eventstore", "dlq", "list", "--domain", "x.py", "--json"]
            )

        assert result.exit_code == 0, result.output
        env = assert_envelope(result.stdout)
        assert env["data"]["subscriptions"] == []
