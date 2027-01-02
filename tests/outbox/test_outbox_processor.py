import asyncio
import dataclasses
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import pytest

from protean import Aggregate, Event
from protean.core.unit_of_work import UnitOfWork
from protean.domain import Domain
from protean.exceptions import ConfigurationError
from protean.fields import field
from protean.server import Engine
from protean.server.outbox_processor import OutboxProcessor
from protean.utils.eventing import (
    DomainMeta,
    EventStoreMeta,
    MessageHeaders,
    Metadata,
    TraceParent,
)
from protean.utils.globals import _uow_context_stack
from protean.utils.outbox import Outbox, OutboxStatus, RetryPolicy
from tests.outbox.test_retry_policy import FixedUniform, new_message
from tests.shared import FrozenClock


class MockEngine:
    def __init__(self, domain):
        self.domain = domain
        self.loop = None
        self.emitter = Mock()


class DummyAggregate(Aggregate):
    """A named counter that raises an event on each increment."""

    name: str = field(max_length=50)
    count: int = 0

    def increment(self):
        self.count += 1
        self.raise_(DummyEvent(aggregate_id=self.id, name=self.name, count=self.count))


class Ledger(Aggregate):
    name: str | None = field(max_length=50, default=None)


def _register_an_aggregate(domain):
    """Give ``default`` an aggregate.

    The engine runs outbox processors only for providers that store an aggregate.
    """
    domain.register(Ledger)


class DummyEvent(Event, part_of=DummyAggregate):
    """A counter's name and count after an increment."""

    aggregate_id: str
    name: str
    count: int


@pytest.fixture
def outbox_test_domain(test_domain):
    """`test_domain` fixture recreated to enable outbox for testing."""
    test_domain.config["enable_outbox"] = True
    test_domain.config["server"]["default_subscription_type"] = "stream"

    test_domain.register(DummyAggregate)
    test_domain.register(DummyEvent)
    test_domain.init(traverse=False)

    return test_domain


def persist_outbox_messages(outbox_test_domain, prefix="msg"):
    """Persist test outbox messages and return them.

    Give each call in one test its own ``prefix``, because
    ``(message_id, target_broker)`` is a unique index.
    """
    outbox_repo = outbox_test_domain._get_outbox_repo("default")

    messages = []
    for i in range(3):
        headers = MessageHeaders(
            id=f"{prefix}-{i}", type="DummyEvent", stream="test-stream"
        )
        domain_meta = DomainMeta(stream_category="test-stream")
        metadata = Metadata(headers=headers, domain=domain_meta)

        message = Outbox.create_message(
            message_id=f"{prefix}-{i}",
            stream_name="test-stream",
            message_type="DummyEvent",
            data={"name": f"Test {i}", "count": i},
            metadata=metadata,
            priority=i,
            correlation_id=f"corr-{i}",
        )
        outbox_repo.add(message)
        messages.append(message)

    return messages


@pytest.mark.database
class TestOutboxProcessor:
    def test_outbox_processor_initialization(self, outbox_test_domain):
        engine = MockEngine(outbox_test_domain)

        processor = OutboxProcessor(
            engine=engine,
            database_provider_name="default",
            broker_provider_name="default",
            messages_per_tick=5,
            tick_interval=2,
        )

        assert processor.database_provider_name == "default"
        assert processor.broker_provider_name == "default"
        assert processor.messages_per_tick == 5
        assert processor.tick_interval == 2
        assert processor.worker_id is not None
        assert processor.broker is None
        assert processor.outbox_repo is None

    def test_outbox_processor_initialization_with_invalid_broker_provider(
        self, outbox_test_domain
    ):

        domain = Domain(name="TestInvalidProvider")
        domain.config["brokers"]["default"] = {"provider": "inline"}
        domain.init(traverse=False)

        with domain.domain_context():
            engine = MockEngine(domain)
            processor = OutboxProcessor(engine, "default", "nonexistent")

            with pytest.raises(
                ValueError, match="Broker provider 'nonexistent' not configured"
            ):
                asyncio.run(processor.initialize())

    def test_outbox_processor_initialization_with_invalid_database_provider(self):
        domain = Domain(name="TestInvalidDBProvider")
        domain.config["enable_outbox"] = True
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.init(traverse=False)

        with domain.domain_context():
            engine = MockEngine(domain)
            processor = OutboxProcessor(engine, "nonexistent_db", "default")

            # This should fail during initialization when trying to get outbox repository
            # The domain raises a KeyError, which gets wrapped by domain context
            with pytest.raises(KeyError, match="nonexistent_db"):
                asyncio.run(processor.initialize())

    def test_outbox_processor_initialization_with_missing_outbox_repository(
        self, outbox_test_domain
    ):
        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "nonexistent_db", "default")

        with patch.object(outbox_test_domain, "_get_outbox_repo", return_value=None):
            with pytest.raises(
                ValueError,
                match="Outbox repository for database provider 'nonexistent_db' not found",
            ):
                asyncio.run(processor.initialize())

    @pytest.mark.asyncio
    async def test_outbox_processor_async_initialization(self, outbox_test_domain):
        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        assert processor.broker is not None
        assert processor.outbox_repo is not None
        assert processor.broker == outbox_test_domain.brokers["default"]

    @pytest.mark.asyncio
    async def test_get_next_batch_of_messages_empty(self, outbox_test_domain):
        engine = MockEngine(outbox_test_domain)

        processor = OutboxProcessor(engine, "default", "default", messages_per_tick=5)
        await processor.initialize()

        messages = await processor.get_next_batch_of_messages()
        assert messages == []

    @pytest.mark.asyncio
    async def test_get_next_batch_of_messages_when_repo_not_initialized(self):
        domain = Domain(name="TestMinimalDomain")
        domain.init(traverse=False)

        with domain.domain_context():
            engine = MockEngine(domain)

            processor = OutboxProcessor(
                engine, "default", "default", messages_per_tick=5
            )
            # Skipping initialize() leaves outbox_repo as None.

            messages = await processor.get_next_batch_of_messages()
            assert messages == []

    @pytest.mark.asyncio
    async def test_get_next_batch_of_messages_with_data(self, outbox_test_domain):
        engine = MockEngine(outbox_test_domain)

        processor = OutboxProcessor(engine, "default", "default", messages_per_tick=2)
        await processor.initialize()

        messages = await processor.get_next_batch_of_messages()
        assert len(messages) <= 2
        assert all(msg.status == OutboxStatus.PENDING.value for msg in messages)

    @pytest.mark.asyncio
    async def test_publish_message_success(self, outbox_test_domain):
        messages = persist_outbox_messages(outbox_test_domain)

        engine = MockEngine(outbox_test_domain)

        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        with patch.object(processor.broker, "publish", return_value="broker-msg-id"):
            success, error = await processor._publish_message(messages[0])
            assert success is True
            assert error is None

    @pytest.mark.asyncio
    async def test_publish_message_failure(self, outbox_test_domain):
        messages = persist_outbox_messages(outbox_test_domain)

        engine = MockEngine(outbox_test_domain)

        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        with patch.object(
            processor.broker, "publish", side_effect=Exception("Broker error")
        ):
            success, error = await processor._publish_message(messages[0])
            assert success is False
            assert error is not None
            assert str(error) == "Broker error"

    @pytest.mark.asyncio
    async def test_process_batch_success(self, outbox_test_domain):
        messages = persist_outbox_messages(outbox_test_domain)

        engine = MockEngine(outbox_test_domain)

        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        with patch.object(processor.broker, "publish", return_value="broker-msg-id"):
            successful_count = await processor.process_batch(messages[:2])
            assert successful_count == 2

            outbox_repo = outbox_test_domain._get_outbox_repo("default")
            for i in range(2):
                updated_msg = outbox_repo.get(messages[i].id)
                assert updated_msg.status == OutboxStatus.PUBLISHED.value
                assert updated_msg.published_at is not None

    @pytest.mark.asyncio
    async def test_publish_happens_outside_a_unit_of_work(self, outbox_test_domain):
        """The broker publish runs outside an open UnitOfWork.

        Inside one, the UoW would stay open across the publish await. Another
        coroutine on the event-loop thread could then share and corrupt its
        thread-scoped session. The status write runs in its own short transaction
        (#1268).
        """
        messages = persist_outbox_messages(outbox_test_domain)

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        uow_active_at_publish = []

        def recording_publish(*args, **kwargs):
            top = _uow_context_stack.top
            uow_active_at_publish.append(top is not None and top.in_progress)
            return "broker-msg-id"

        with patch.object(processor.broker, "publish", side_effect=recording_publish):
            successful_count = await processor.process_batch(messages[:2])

        assert successful_count == 2
        assert len(uow_active_at_publish) == 2
        assert uow_active_at_publish == [False, False]

        outbox_repo = outbox_test_domain._get_outbox_repo("default")
        for i in range(2):
            assert (
                outbox_repo.get(messages[i].id).status == OutboxStatus.PUBLISHED.value
            )

    @pytest.mark.asyncio
    async def test_process_batch_failure(self, outbox_test_domain):
        messages = persist_outbox_messages(outbox_test_domain)

        engine = MockEngine(outbox_test_domain)

        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        with patch.object(
            processor.broker, "publish", side_effect=Exception("Broker error")
        ):
            successful_count = await processor.process_batch(messages[:2])
            assert successful_count == 0

            outbox_repo = outbox_test_domain._get_outbox_repo("default")
            for i in range(2):
                updated_msg = outbox_repo.get(messages[i].id)
                assert updated_msg.status == OutboxStatus.FAILED.value
                assert updated_msg.retry_count == 1
                assert updated_msg.last_error is not None

    @pytest.mark.asyncio
    async def test_process_batch_mixed_results(self, outbox_test_domain):
        outbox_messages = persist_outbox_messages(outbox_test_domain)

        engine = MockEngine(outbox_test_domain)

        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        def mock_publish(stream_name, message_payload):
            msg_id = (
                message_payload["metadata"]["headers"]["id"]
                if "metadata" in message_payload
                and "headers" in message_payload["metadata"]
                else None
            )
            # Also check in data for backward compatibility
            if msg_id is None and "data" in message_payload:
                msg_id = message_payload["data"].get("message_id")

            if msg_id == "msg-0":
                return "broker-msg-id"
            else:
                raise Exception("Broker error")

        with patch.object(processor.broker, "publish", side_effect=mock_publish):
            successful_count = await processor.process_batch(outbox_messages[:2])
            assert successful_count == 1

            outbox_repo = outbox_test_domain._get_outbox_repo("default")

            msg_0 = outbox_repo.get(outbox_messages[0].id)
            assert msg_0.status == OutboxStatus.PUBLISHED.value

            msg_1 = outbox_repo.get(outbox_messages[1].id)
            assert msg_1.status == OutboxStatus.FAILED.value

    @pytest.mark.asyncio
    async def test_locked_messages_are_not_claimed(self, outbox_test_domain):
        outbox_messages = persist_outbox_messages(outbox_test_domain)

        engine = MockEngine(outbox_test_domain)

        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        message = outbox_messages[0]
        message.start_processing("other-worker")
        outbox_repo = outbox_test_domain._get_outbox_repo("default")
        outbox_repo.add(message)

        claimed = await processor.get_next_batch_of_messages()
        assert message.id not in {m.id for m in claimed}

    @pytest.mark.asyncio
    async def test_process_batch_save_failure_during_error_handling(
        self, outbox_test_domain
    ):
        outbox_messages = persist_outbox_messages(outbox_test_domain)

        engine = MockEngine(outbox_test_domain)

        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        message = outbox_messages[0]

        with patch.object(
            processor.broker, "publish", side_effect=Exception("Broker error")
        ):
            original_add = processor.outbox_repo.add
            call_count = 0

            def failing_add(msg):
                nonlocal call_count
                call_count += 1
                if call_count == 1:
                    # The first add saves the processing status.
                    return original_add(msg)
                else:
                    # The second add saves the failed status and fails.
                    raise Exception("Database save error")

            with patch.object(processor.outbox_repo, "add", side_effect=failing_add):
                successful_count = await processor.process_batch([message])
                assert successful_count == 0

    @pytest.mark.asyncio
    async def test_process_batch_exception_during_processing_and_nested_save_failure(
        self, outbox_test_domain
    ):
        outbox_messages = persist_outbox_messages(outbox_test_domain)

        engine = MockEngine(outbox_test_domain)

        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        message = outbox_messages[0]

        # A failing _publish_message reaches the outer except. A failing add()
        # then reaches the nested handler.
        with patch.object(
            processor, "_publish_message", side_effect=Exception("Publish error")
        ):
            original_add = processor.outbox_repo.add
            add_call_count = 0

            def track_and_fail_add(msg):
                nonlocal add_call_count
                add_call_count += 1
                if add_call_count == 2:
                    raise Exception("Save error in nested handler")
                return original_add(msg)

            with patch.object(
                processor.outbox_repo, "add", side_effect=track_and_fail_add
            ):
                successful_count = await processor.process_batch([message])
                assert successful_count == 0

    @pytest.mark.asyncio
    async def test_process_batch_nested_exception_handler_coverage(
        self, outbox_test_domain
    ):
        messages = persist_outbox_messages(outbox_test_domain)
        message = messages[0]

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        with patch.object(
            processor, "_publish_message", side_effect=Exception("Publish error")
        ):
            # With get() failing, the nested handler cannot reload the message
            # and mark it failed.
            with patch.object(
                processor.outbox_repo, "get", side_effect=Exception("Repository error")
            ):
                successful_count = await processor.process_batch([message])
                assert successful_count == 0

    @pytest.mark.asyncio
    async def test_publish_message_payload_format(self, outbox_test_domain):
        outbox_messages = persist_outbox_messages(outbox_test_domain)

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        message = outbox_messages[0]

        mock_broker = Mock()
        mock_broker.publish = Mock(return_value="broker-msg-id")
        processor.broker = mock_broker

        await processor._publish_message(message)

        mock_broker.publish.assert_called_once()
        call_args = mock_broker.publish.call_args
        stream_name, payload = call_args[0]

        assert stream_name == "test-stream"

        assert "data" in payload
        assert "metadata" in payload

        assert payload["data"] == message.data

        assert payload["metadata"] == message.metadata_.to_dict()


@pytest.mark.database
class TestMessageReconstruction:
    @pytest.mark.asyncio
    async def test_message_reconstruction_with_full_metadata(self, outbox_test_domain):
        headers = MessageHeaders(
            id="test-msg-id",
            type="TestDomain.DummyEvent.v1",
            stream="test-stream",
            time=datetime.now(UTC),
        )

        domain_meta = DomainMeta(
            fqn="TestDomain.DummyEvent",
            kind="EVENT",
            origin_stream="original-stream",
            stream_category="test-stream",
            version=1,
            sequence_id="1.0",
            asynchronous=True,
            expected_version=0,
        )

        event_store_meta = EventStoreMeta(global_position=100, position=5)

        metadata = Metadata(
            headers=headers, domain=domain_meta, event_store=event_store_meta
        )

        outbox_repo = outbox_test_domain._get_outbox_repo("default")
        message = Outbox.create_message(
            message_id="test-msg-id",
            stream_name="test-stream",
            message_type="DummyEvent",
            data={"name": "Test Event", "value": 42},
            metadata=metadata,
            priority=5,
            correlation_id="corr-123",
        )
        outbox_repo.add(message)

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        published_messages = []

        def capture_message(stream_name, message_dict):
            published_messages.append((stream_name, message_dict))
            return "broker-msg-id"

        with patch.object(processor.broker, "publish", side_effect=capture_message):
            success, error = await processor._publish_message(message)
            assert success is True
            assert error is None

        assert len(published_messages) == 1
        stream_name, published_dict = published_messages[0]

        assert stream_name == "test-stream"
        assert "data" in published_dict
        assert "metadata" in published_dict

        assert published_dict["data"] == {"name": "Test Event", "value": 42}

        metadata_dict = published_dict["metadata"]
        assert metadata_dict["headers"]["id"] == "test-msg-id"
        assert metadata_dict["headers"]["type"] == "TestDomain.DummyEvent.v1"
        assert metadata_dict["headers"]["stream"] == "test-stream"
        assert metadata_dict["domain"]["fqn"] == "TestDomain.DummyEvent"
        assert metadata_dict["domain"]["kind"] == "EVENT"
        assert metadata_dict["domain"]["expected_version"] == 0
        assert metadata_dict["event_store"]["global_position"] == 100
        assert metadata_dict["event_store"]["position"] == 5

    @pytest.mark.asyncio
    async def test_message_reconstruction_with_minimal_metadata(
        self, outbox_test_domain
    ):
        metadata = Metadata(
            headers=MessageHeaders(
                id="minimal-msg",
                type="DummyEvent",
                time=datetime.now(UTC),
                stream="test-stream",
            )
        )

        outbox_repo = outbox_test_domain._get_outbox_repo("default")
        message = Outbox.create_message(
            message_id="minimal-msg",
            stream_name="test-stream",
            message_type="DummyEvent",
            data={"simple": "data"},
            metadata=metadata,
        )
        outbox_repo.add(message)

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        published_messages = []

        def capture_message(stream_name, message_dict):
            published_messages.append(message_dict)
            return "broker-msg-id"

        with patch.object(processor.broker, "publish", side_effect=capture_message):
            success, _error = await processor._publish_message(message)
            assert success is True

        published_dict = published_messages[0]
        assert "data" in published_dict
        assert "metadata" in published_dict
        assert published_dict["data"] == {"simple": "data"}

    @pytest.mark.asyncio
    async def test_message_reconstruction_preserves_traceparent(
        self, outbox_test_domain
    ):
        traceparent = TraceParent(
            trace_id="0af7651916cd43dd8448eb211c80319c",
            parent_id="b7ad6b7169203331",
            sampled=True,
        )

        headers = MessageHeaders(
            id="trace-test-msg",
            type="TestDomain.DummyEvent.v1",
            stream="test-stream",
            traceparent=traceparent,
        )

        metadata = Metadata(headers=headers)

        outbox_repo = outbox_test_domain._get_outbox_repo("default")
        message = Outbox.create_message(
            message_id="trace-test-msg",
            stream_name="test-stream",
            message_type="DummyEvent",
            data={"traced": "event"},
            metadata=metadata,
            correlation_id="corr-789",
        )
        outbox_repo.add(message)

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        published_messages = []

        def capture_message(stream_name, message_dict):
            published_messages.append(message_dict)
            return "broker-msg-id"

        with patch.object(processor.broker, "publish", side_effect=capture_message):
            await processor._publish_message(message)

        published_dict = published_messages[0]
        headers_dict = published_dict["metadata"]["headers"]
        traceparent_dict = headers_dict["traceparent"]

        assert traceparent_dict["trace_id"] == "0af7651916cd43dd8448eb211c80319c"
        assert traceparent_dict["parent_id"] == "b7ad6b7169203331"
        assert traceparent_dict["sampled"] is True

    @pytest.mark.asyncio
    async def test_message_reconstruction_handles_complex_data(
        self, outbox_test_domain
    ):
        complex_data = {
            "nested": {
                "level1": {
                    "level2": {
                        "value": 123,
                        "list": [1, 2, 3],
                        "dict": {"key": "value"},
                    }
                }
            },
            "array": [{"id": 1, "name": "Item 1"}, {"id": 2, "name": "Item 2"}],
            "timestamp": datetime.now(UTC).isoformat(),
            "null_value": None,
            "boolean": True,
            "float": 3.14159,
        }

        metadata = Metadata(
            headers=MessageHeaders(
                id="complex-msg",
                type="ComplexEvent",
                time=datetime.now(UTC),
                stream="test-stream",
            )
        )

        outbox_repo = outbox_test_domain._get_outbox_repo("default")
        message = Outbox.create_message(
            message_id="complex-msg",
            stream_name="test-stream",
            message_type="ComplexEvent",
            data=complex_data,
            metadata=metadata,
        )
        outbox_repo.add(message)

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        published_messages = []

        def capture_message(stream_name, message_dict):
            published_messages.append(message_dict)
            return "broker-msg-id"

        with patch.object(processor.broker, "publish", side_effect=capture_message):
            success, _error = await processor._publish_message(message)
            assert success is True

        published_dict = published_messages[0]
        assert published_dict["data"] == complex_data

        nested_data = published_dict["data"]["nested"]["level1"]["level2"]
        assert nested_data["value"] == 123
        assert nested_data["list"] == [1, 2, 3]
        assert nested_data["dict"]["key"] == "value"

    @pytest.mark.asyncio
    async def test_message_reconstruction_error_handling(self, outbox_test_domain):
        metadata = Metadata(
            headers=MessageHeaders(
                id="error-msg",
                type="DummyEvent",
                time=datetime.now(UTC),
                stream="test-stream",
            )
        )

        outbox_repo = outbox_test_domain._get_outbox_repo("default")
        message = Outbox.create_message(
            message_id="error-test-msg",
            stream_name="test-stream",
            message_type="DummyEvent",
            data={"test": "data"},
            metadata=metadata,
        )
        outbox_repo.add(message)

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        with patch(
            "protean.server.outbox_processor.Message",
            side_effect=Exception("Message reconstruction error"),
        ):
            success, error = await processor._publish_message(message)

            assert success is False
            assert error is not None
            assert str(error) == "Message reconstruction error"

    @pytest.mark.asyncio
    async def test_batch_processing_with_message_structure(self, outbox_test_domain):
        outbox_repo = outbox_test_domain._get_outbox_repo("default")

        messages = []
        for i in range(3):
            headers = MessageHeaders(
                id=f"batch-msg-{i}", type=f"Event{i}", stream=f"stream-{i}"
            )
            domain_meta = DomainMeta(stream_category=f"stream-{i}")
            metadata = Metadata(headers=headers, domain=domain_meta)

            message = Outbox.create_message(
                message_id=f"batch-msg-{i}",
                stream_name=f"stream-{i}",
                message_type=f"Event{i}",
                data={"index": i, "batch": True},
                metadata=metadata,
            )
            outbox_repo.add(message)
            messages.append(message)

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        published_messages = []

        def capture_message(stream_name, message_dict):
            published_messages.append((stream_name, message_dict))
            return f"broker-msg-id-{len(published_messages)}"

        with patch.object(processor.broker, "publish", side_effect=capture_message):
            successful_count = await processor.process_batch(messages)
            assert successful_count == 3

        assert len(published_messages) == 3

        for i, (stream_name, published_dict) in enumerate(published_messages):
            assert stream_name == f"stream-{i}"
            assert "data" in published_dict
            assert "metadata" in published_dict
            assert published_dict["data"]["index"] == i
            assert published_dict["data"]["batch"] is True
            assert published_dict["metadata"]["headers"]["id"] == f"batch-msg-{i}"
            assert published_dict["metadata"]["headers"]["type"] == f"Event{i}"

    @pytest.mark.asyncio
    async def test_message_dict_structure_validation(self, outbox_test_domain):
        outbox_repo = outbox_test_domain._get_outbox_repo("default")

        headers = MessageHeaders(
            id="struct-test-msg", type="TestEvent", stream="test-stream"
        )

        metadata = Metadata(headers=headers)

        message = Outbox.create_message(
            message_id="struct-test-msg",
            stream_name="test-stream",
            message_type="TestEvent",
            data={"field1": "value1", "field2": 123},
            metadata=metadata,
        )
        outbox_repo.add(message)

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        published_messages = []

        def capture_message(stream_name, message_dict):
            published_messages.append(message_dict)
            return "broker-msg-id"

        with patch.object(processor.broker, "publish", side_effect=capture_message):
            success, error = await processor._publish_message(message)

        assert success is True
        assert error is None

        published_dict = published_messages[0]
        assert set(published_dict.keys()) == {"data", "metadata"}

        assert isinstance(published_dict["data"], dict)
        assert published_dict["data"]["field1"] == "value1"
        assert published_dict["data"]["field2"] == 123

        assert isinstance(published_dict["metadata"], dict)
        assert "headers" in published_dict["metadata"]
        assert published_dict["metadata"]["headers"]["id"] == "struct-test-msg"


@pytest.mark.database
class TestOutboxConfiguration:
    def test_default_outbox_configuration(self):
        domain = Domain(name="TestDefaultConfig")
        domain.init(traverse=False)

        assert "outbox" in domain.config
        assert domain.config["outbox"]["broker"] == "default"
        assert domain.config["outbox"]["messages_per_tick"] == 50
        assert domain.config["outbox"]["tick_interval"] == 0.01

    def test_custom_outbox_configuration(self):
        custom_config = {
            "enable_outbox": True,
            "server": {"default_subscription_type": "stream"},
            "outbox": {
                "broker": "custom_broker",
                "messages_per_tick": 25,
                "tick_interval": 5,
            },
            "brokers": {
                "default": {"provider": "inline"},
                "custom_broker": {"provider": "inline"},
            },
        }

        domain = Domain(name="TestCustomConfig", config=custom_config)
        domain.init(traverse=False)

        assert domain.config["outbox"]["broker"] == "custom_broker"
        assert domain.config["outbox"]["messages_per_tick"] == 25
        assert domain.config["outbox"]["tick_interval"] == 5

    def test_engine_uses_custom_outbox_configuration(self):
        custom_config = {
            "enable_outbox": True,
            "server": {"default_subscription_type": "stream"},
            "outbox": {
                "broker": "custom_broker",
                "messages_per_tick": 15,
                "tick_interval": 3,
            },
            "brokers": {
                "default": {"provider": "inline"},
                "custom_broker": {"provider": "inline"},
            },
        }

        domain = Domain(name="TestEngineCustomConfig", config=custom_config)
        try:
            _register_an_aggregate(domain)
            domain.init(traverse=False)

            with domain.domain_context():
                engine = Engine(domain, test_mode=True)

                assert len(engine._outbox_processors) > 0

                processor = next(iter(engine._outbox_processors.values()))
                assert processor.broker_provider_name == "custom_broker"
                assert processor.messages_per_tick == 15
                assert processor.tick_interval == 3
        finally:
            domain.close()

    def test_engine_validates_broker_exists_in_config(self):
        invalid_config = {
            "enable_outbox": True,
            "server": {"default_subscription_type": "stream"},
            "outbox": {
                "broker": "nonexistent_broker",
                "messages_per_tick": 10,
                "tick_interval": 1,
            },
            "brokers": {
                "default": {"provider": "inline"},
            },
        }

        domain = Domain(name="TestInvalidBroker", config=invalid_config)
        domain.init(traverse=False)

        with (
            domain.domain_context(),
            pytest.raises(
                ValueError,
                match="Broker provider 'nonexistent_broker' not configured in domain",
            ),
        ):
            Engine(domain, test_mode=True)

    def test_outbox_disabled_by_default(self):
        domain = Domain(name="TestOutboxDisabled")
        domain.init(traverse=False)

        with domain.domain_context():
            engine = Engine(domain, test_mode=True)

            assert len(engine._outbox_processors) == 0

    def test_outbox_configuration_with_multiple_brokers(self):
        multi_broker_config = {
            "enable_outbox": True,
            "server": {"default_subscription_type": "stream"},
            "outbox": {
                "broker": "redis_broker",
                "messages_per_tick": 20,
                "tick_interval": 2,
            },
            "brokers": {
                "default": {"provider": "inline"},
                "redis_broker": {"provider": "inline"},
                "rabbitmq_broker": {"provider": "inline"},
            },
        }

        domain = Domain(name="TestMultiBroker", config=multi_broker_config)
        domain.init(traverse=False)

        with domain.domain_context():
            engine = Engine(domain, test_mode=True)

            processor_names = list(engine._outbox_processors.keys())
            for name in processor_names:
                assert "redis_broker" in name
                assert "rabbitmq_broker" not in name

    def test_outbox_processor_custom_worker_id(self):
        domain = Domain(name="TestCustomWorkerID")
        domain.config["enable_outbox"] = True
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.init(traverse=False)

        with domain.domain_context():
            engine = MockEngine(domain)
            custom_worker_id = "custom-worker-123"

            processor = OutboxProcessor(
                engine=engine,
                database_provider_name="default",
                broker_provider_name="default",
                worker_id=custom_worker_id,
            )

            assert processor.worker_id == custom_worker_id

    def test_outbox_configuration_partial_override(self):
        partial_config = {
            "enable_outbox": True,
            "server": {"default_subscription_type": "stream"},
            "outbox": {
                "messages_per_tick": 100,
            },
        }

        domain = Domain(name="TestPartialOverride", config=partial_config)
        domain.init(traverse=False)

        assert domain.config["outbox"]["messages_per_tick"] == 100
        assert domain.config["outbox"]["tick_interval"] == 0.01
        assert domain.config["outbox"]["broker"] == "default"

    def test_engine_error_handling_with_missing_outbox_config_key(self):
        incomplete_config = {
            "enable_outbox": True,
            "server": {"default_subscription_type": "stream"},
            "outbox": {},
        }

        domain = Domain(name="TestIncompleteConfig", config=incomplete_config)
        domain.init(traverse=False)

        with domain.domain_context():
            engine = Engine(domain, test_mode=True)

            if engine._outbox_processors:
                processor = next(iter(engine._outbox_processors.values()))
                assert processor.broker_provider_name == "default"
                assert processor.messages_per_tick == 50
                assert processor.tick_interval == 0.01


@pytest.mark.database
class TestEngineIntegration:
    def test_engine_initializes_outbox_processors(self, outbox_test_domain):
        engine = Engine(outbox_test_domain, test_mode=True)

        assert hasattr(engine, "_outbox_processors")

        # The engine starts one processor per provider that stores an aggregate.
        # DummyAggregate is stored in `default`. The built-in `memory` provider
        # stores no aggregate.
        outbox_broker = outbox_test_domain.config.get("outbox", {}).get(
            "broker", "default"
        )
        expected_combinations = [f"outbox-processor-default-to-{outbox_broker}"]

        assert len(engine._outbox_processors) == len(expected_combinations)

        processor_names = list(engine._outbox_processors.keys())
        for expected in expected_combinations:
            assert expected in processor_names

    def test_engine_starts_outbox_processors(self, outbox_test_domain):
        engine = Engine(outbox_test_domain, test_mode=True)

        call_counts = {}
        original_starts = {}

        async def mock_start(processor_name):
            call_counts[processor_name] = call_counts.get(processor_name, 0) + 1

        for name, processor in engine._outbox_processors.items():
            original_starts[name] = processor.start
            processor.start = lambda p=name: mock_start(p)

        # In test mode the engine exits immediately.
        engine.run()

        assert len(call_counts) == len(engine._outbox_processors)
        for count in call_counts.values():
            assert count == 1

    @pytest.mark.asyncio
    async def test_engine_shuts_down_outbox_processors(self, outbox_test_domain):
        engine = Engine(outbox_test_domain, test_mode=True)

        shutdown_counts = {}

        async def track_shutdown(processor_name):
            shutdown_counts[processor_name] = shutdown_counts.get(processor_name, 0) + 1

        for name, processor in engine._outbox_processors.items():
            processor.shutdown = lambda p=name: track_shutdown(p)

        await engine.shutdown()

        assert len(shutdown_counts) == len(engine._outbox_processors)
        for count in shutdown_counts.values():
            assert count == 1

    def test_engine_no_crash_when_no_brokers_configured(self):
        domain = Domain(name="NoBrokerTest")
        # The test keeps the default inline broker through init(). It empties
        # the brokers afterwards.
        domain.init(traverse=False)

        with domain.domain_context():
            original_brokers = domain.brokers._brokers.copy()
            domain.brokers._brokers.clear()

            engine = Engine(domain, test_mode=True)
            assert len(engine._outbox_processors) == 0

            domain.brokers._brokers.update(original_brokers)


@pytest.mark.database
class TestOutboxProcessorEndToEnd:
    def test_full_outbox_processing_cycle(self, outbox_test_domain):
        aggregate = DummyAggregate(name="Test Aggregate", count=0)

        # The outbox stores the event when the UnitOfWork commits.
        with UnitOfWork():
            repo = outbox_test_domain.repository_for(DummyAggregate)
            repo.add(aggregate)
            aggregate.increment()

        outbox_repo = outbox_test_domain._get_outbox_repo("default")
        unprocessed_messages = outbox_repo.find_unprocessed()
        assert len(unprocessed_messages) == 1

        message = unprocessed_messages[0]
        assert message.status == OutboxStatus.PENDING.value
        # The type also carries the domain name and version.
        assert "DummyEvent" in message.type

        engine = Engine(outbox_test_domain, test_mode=True)
        engine.run()

        updated_message = outbox_repo.get(message.id)
        assert updated_message.status == OutboxStatus.PUBLISHED.value
        assert updated_message.published_at is not None

    def test_outbox_processor_respects_message_per_tick_limit(self, outbox_test_domain):
        outbox_repo = outbox_test_domain._get_outbox_repo("default")
        for i in range(5):
            metadata = Metadata(
                headers=MessageHeaders(
                    id=f"batch-msg-{i}",
                    type="DummyEvent",
                    time=datetime.now(UTC),
                    stream="test-stream",
                )
            )
            message = Outbox.create_message(
                message_id=f"batch-msg-{i}",
                stream_name="test-stream",
                message_type="DummyEvent",
                data={"name": f"Test {i}"},
                metadata=metadata,
            )
            outbox_repo.add(message)

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default", messages_per_tick=2)

        asyncio.run(processor.initialize())

        messages = asyncio.run(processor.get_next_batch_of_messages())
        assert len(messages) <= 2

    def test_outbox_processor_handles_message_priorities(self, outbox_test_domain):
        outbox_repo = outbox_test_domain._get_outbox_repo("default")

        # The low-priority message goes in first, so insertion order cannot
        # explain the result.
        metadata_low = Metadata(
            headers=MessageHeaders(
                id="low-priority",
                type="DummyEvent",
                time=datetime.now(UTC),
                stream="test-stream",
            )
        )
        message_low = Outbox.create_message(
            message_id="low-priority",
            stream_name="test-stream",
            message_type="DummyEvent",
            data={"priority": "low"},
            metadata=metadata_low,
            priority=1,
        )
        outbox_repo.add(message_low)

        metadata_high = Metadata(
            headers=MessageHeaders(
                id="high-priority",
                type="DummyEvent",
                time=datetime.now(UTC),
                stream="test-stream",
            )
        )
        message_high = Outbox.create_message(
            message_id="high-priority",
            stream_name="test-stream",
            message_type="DummyEvent",
            data={"priority": "high"},
            metadata=metadata_high,
            priority=10,
        )
        outbox_repo.add(message_high)

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default", messages_per_tick=1)
        asyncio.run(processor.initialize())

        messages = asyncio.run(processor.get_next_batch_of_messages())
        assert len(messages) == 1
        assert messages[0].message_id == "high-priority"


@pytest.mark.database
class TestAtomicTransactionProcessing:
    @pytest.mark.asyncio
    async def test_atomic_message_processing_success(self, outbox_test_domain):
        messages = persist_outbox_messages(outbox_test_domain)
        message = messages[0]

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        with patch.object(processor.broker, "publish", return_value="broker-msg-id"):
            success = await processor._process_single_message(message)
            assert success is True

        outbox_repo = outbox_test_domain._get_outbox_repo("default")
        updated_message = outbox_repo.get(message.id)
        assert updated_message.status == OutboxStatus.PUBLISHED.value
        assert updated_message.published_at is not None

    @pytest.mark.asyncio
    async def test_atomic_message_processing_broker_failure(self, outbox_test_domain):
        messages = persist_outbox_messages(outbox_test_domain)
        message = messages[0]

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        with patch.object(
            processor.broker, "publish", side_effect=Exception("Broker error")
        ):
            success = await processor._process_single_message(message)
            assert success is False

        outbox_repo = outbox_test_domain._get_outbox_repo("default")
        updated_message = outbox_repo.get(message.id)
        assert updated_message.status == OutboxStatus.FAILED.value
        assert updated_message.retry_count == 1

    @pytest.mark.asyncio
    async def test_atomic_processing_rollback_on_exception(self, outbox_test_domain):
        messages = persist_outbox_messages(outbox_test_domain)
        message = messages[0]

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        with patch.object(
            processor, "_publish_message", side_effect=Exception("Processing error")
        ):
            success = await processor._process_single_message(message)
            assert success is False

        # The processor marks the message FAILED in a separate transaction.
        outbox_repo = outbox_test_domain._get_outbox_repo("default")
        updated_message = outbox_repo.get(message.id)
        assert updated_message.status == OutboxStatus.FAILED.value

    @pytest.mark.asyncio
    async def test_concurrent_processor_lock_contention(self, outbox_test_domain):
        persist_outbox_messages(outbox_test_domain)

        engine1 = MockEngine(outbox_test_domain)
        engine2 = MockEngine(outbox_test_domain)

        processor1 = OutboxProcessor(engine1, "default", "default")
        processor1.worker_id = "worker-1"
        await processor1.initialize()

        processor2 = OutboxProcessor(engine2, "default", "default")
        processor2.worker_id = "worker-2"
        await processor2.initialize()

        batch1 = await processor1.get_next_batch_of_messages()
        batch2 = await processor2.get_next_batch_of_messages()

        ids1 = {m.id for m in batch1}
        ids2 = {m.id for m in batch2}

        assert ids1.isdisjoint(ids2)
        # The first processor must claim a message, or the disjoint check passes
        # trivially.
        assert len(ids1) > 0
        assert all(m.locked_by == "worker-1" for m in batch1)

    @pytest.mark.asyncio
    async def test_individual_message_transaction_isolation(self, outbox_test_domain):
        messages = persist_outbox_messages(outbox_test_domain)[:3]

        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        def mock_publish(stream_name, message_payload):
            msg_id = (
                message_payload["metadata"]["headers"]["id"]
                if "metadata" in message_payload
                and "headers" in message_payload["metadata"]
                else None
            )
            # Also check in data for backward compatibility
            if msg_id is None and "data" in message_payload:
                msg_id = message_payload["data"].get("message_id")

            if msg_id == "msg-0":
                return "broker-msg-0"
            elif msg_id == "msg-1":
                raise Exception("Broker error for msg-1")
            else:
                return "broker-msg-2"

        with patch.object(processor.broker, "publish", side_effect=mock_publish):
            successful_count = await processor.process_batch(messages)
            assert successful_count == 2

        outbox_repo = outbox_test_domain._get_outbox_repo("default")

        msg_0 = outbox_repo.get(messages[0].id)
        assert msg_0.status == OutboxStatus.PUBLISHED.value

        msg_1 = outbox_repo.get(messages[1].id)
        assert msg_1.status == OutboxStatus.FAILED.value

        msg_2 = outbox_repo.get(messages[2].id)
        assert msg_2.status == OutboxStatus.PUBLISHED.value


@pytest.mark.database
class TestRetryConfiguration:
    """The processor builds its retry schedule from ``[outbox.retry]``."""

    def test_default_retry_configuration_loading(self):
        domain = Domain(name="TestDefaultRetryConfig")
        domain.init(traverse=False)

        with domain.domain_context():
            engine = MockEngine(domain)
            processor = OutboxProcessor(engine, "default", "default")

            assert processor.retry_policy == RetryPolicy()

    def test_custom_retry_configuration(self):
        custom_config = {
            "enable_outbox": True,
            "server": {"default_subscription_type": "stream"},
            "outbox": {
                "broker": "default",
                "retry": {
                    "max_attempts": 5,
                    "base_delay_seconds": 30,
                    "max_backoff_seconds": 1800,
                    "backoff_multiplier": 3,
                    "jitter": False,
                    "jitter_factor": 0.1,
                },
            },
        }

        domain = Domain(name="TestCustomRetryConfig", config=custom_config)
        domain.init(traverse=False)

        with domain.domain_context():
            engine = MockEngine(domain)
            processor = OutboxProcessor(engine, "default", "default")

            assert processor.retry_policy == RetryPolicy.from_config(
                custom_config["outbox"]["retry"]
            )

    def test_partial_retry_configuration_override(self):
        partial_config = {
            "enable_outbox": True,
            "server": {"default_subscription_type": "stream"},
            "outbox": {
                "retry": {
                    "max_attempts": 7,
                    "base_delay_seconds": 120,
                }
            },
        }

        domain = Domain(name="TestPartialRetryConfig", config=partial_config)
        domain.init(traverse=False)

        with domain.domain_context():
            engine = MockEngine(domain)
            processor = OutboxProcessor(engine, "default", "default")

            assert processor.retry_policy == RetryPolicy(
                max_attempts=7, base_delay_seconds=120
            )

    @pytest.mark.parametrize("retry", [{"jitter_factor": "0.25"}, {"max_attempts": 0}])
    def test_invalid_retry_setting_fails_at_startup(self, retry):
        domain = Domain(
            name="TestInvalidRetryConfig", config={"outbox": {"retry": retry}}
        )
        domain.init(traverse=False)

        with domain.domain_context():
            with pytest.raises(ConfigurationError, match=next(iter(retry))):
                OutboxProcessor(MockEngine(domain), "default", "default")


class TestFailedPublishFollowsRetrySettings:
    """A failed publish schedules its retry from every ``[outbox.retry]`` key."""

    INSTANT = datetime(2030, 1, 1, 12, 0, 0, tzinfo=UTC)

    def _processor(self, test_domain, retry):
        test_domain.config["outbox"]["retry"] = retry
        test_domain.register(Outbox)
        test_domain.init(traverse=False)
        test_domain.clock = FrozenClock(self.INSTANT)
        processor = OutboxProcessor(MockEngine(test_domain), "default", "default")
        processor.retry_policy = dataclasses.replace(
            processor.retry_policy, rng=FixedUniform(upper=True)
        )
        return processor

    @pytest.mark.parametrize(
        "jitter, expected",
        # Failure 3 reaches the cap of 50. Upward jitter there reflects the
        # excess below the cap: 50 * 1.5 = 75 becomes 25.
        [(False, [1, 10, 50]), (True, [1.5, 15, 25])],
    )
    def test_waits_follow_every_retry_key(self, test_domain, jitter, expected):
        processor = self._processor(
            test_domain,
            {
                "max_attempts": 10,
                "base_delay_seconds": 1,
                "backoff_multiplier": 10,
                "max_backoff_seconds": 50,
                "jitter": jitter,
                "jitter_factor": 0.5,
            },
        )
        message = new_message()

        waits = []
        for _ in range(3):
            processor._mark_message_failed(message, RuntimeError("broker down"))
            waits.append((message.next_retry_at - self.INSTANT).total_seconds())

        assert waits == pytest.approx(expected)

    def test_max_attempts_abandons_the_row(self, test_domain):
        processor = self._processor(test_domain, {"max_attempts": 2})
        message = new_message()

        processor._mark_message_failed(message, RuntimeError("broker down"))
        assert message.status == OutboxStatus.FAILED.value

        processor._mark_message_failed(message, RuntimeError("broker down"))
        assert message.status == OutboxStatus.ABANDONED.value


@pytest.mark.database
class TestOutboxCleanup:
    def test_cleanup_old_abandoned_messages(self, outbox_test_domain):
        outbox_repo = outbox_test_domain._get_outbox_repo("default")

        old_message = persist_outbox_messages(outbox_test_domain, prefix="old")[0]
        old_message.status = OutboxStatus.ABANDONED.value
        old_message.last_processed_at = datetime.now(UTC) - timedelta(days=31)
        outbox_repo.add(old_message)

        recent_message = persist_outbox_messages(outbox_test_domain, prefix="recent")[0]
        recent_message.message_id = "recent-msg"
        recent_message.status = OutboxStatus.ABANDONED.value
        recent_message.last_processed_at = datetime.now(UTC) - timedelta(days=1)
        outbox_repo.add(recent_message)

        abandoned_messages = outbox_repo.find_abandoned()
        assert len(abandoned_messages) == 2

        cleaned_count = outbox_repo.cleanup_old_abandoned(older_than_hours=720)
        assert cleaned_count == 1

        remaining_abandoned = outbox_repo.find_abandoned()
        assert len(remaining_abandoned) == 1
        assert remaining_abandoned[0].message_id == "recent-msg"

    def test_cleanup_old_messages_unified(self, outbox_test_domain):
        outbox_repo = outbox_test_domain._get_outbox_repo("default")

        old_published = persist_outbox_messages(outbox_test_domain, prefix="oldpub")[0]
        old_published.message_id = "old-published"
        old_published.status = OutboxStatus.PUBLISHED.value
        old_published.published_at = datetime.now(UTC) - timedelta(days=8)
        outbox_repo.add(old_published)

        recent_published = persist_outbox_messages(
            outbox_test_domain, prefix="recentpub"
        )[0]
        recent_published.message_id = "recent-published"
        recent_published.status = OutboxStatus.PUBLISHED.value
        recent_published.published_at = datetime.now(UTC) - timedelta(days=1)
        outbox_repo.add(recent_published)

        old_abandoned = persist_outbox_messages(outbox_test_domain, prefix="oldaband")[
            0
        ]
        old_abandoned.message_id = "old-abandoned"
        old_abandoned.status = OutboxStatus.ABANDONED.value
        old_abandoned.last_processed_at = datetime.now(UTC) - timedelta(days=31)
        outbox_repo.add(old_abandoned)

        recent_abandoned = persist_outbox_messages(
            outbox_test_domain, prefix="recentaband"
        )[0]
        recent_abandoned.message_id = "recent-abandoned"
        recent_abandoned.status = OutboxStatus.ABANDONED.value
        recent_abandoned.last_processed_at = datetime.now(UTC) - timedelta(days=1)
        outbox_repo.add(recent_abandoned)

        cleanup_result = outbox_repo.cleanup_old_messages(
            published_retention_hours=168,
            abandoned_retention_hours=720,
        )

        assert cleanup_result["published"] == 1
        assert cleanup_result["abandoned"] == 1
        assert cleanup_result["total"] == 2

        remaining_published = outbox_repo.find_published()
        assert len(remaining_published) == 1
        assert remaining_published[0].message_id == "recent-published"

        remaining_abandoned = outbox_repo.find_abandoned()
        assert len(remaining_abandoned) == 1
        assert remaining_abandoned[0].message_id == "recent-abandoned"


@pytest.mark.database
class TestOutboxPeriodicCleanup:
    def test_cleanup_configuration_loading(self, outbox_test_domain):
        custom_config = {
            "enable_outbox": True,
            "server": {"default_subscription_type": "stream"},
            "outbox": {
                "cleanup": {
                    "published_retention_hours": 72,
                    "abandoned_retention_hours": 480,
                },
            },
        }

        domain = Domain(name="TestCleanupConfig", config=custom_config)
        domain.init(traverse=False)

        with domain.domain_context():
            engine = MockEngine(domain)
            processor = OutboxProcessor(engine, "default", "default")

            assert processor.cleanup_config["published_retention_hours"] == 72
            assert processor.cleanup_config["abandoned_retention_hours"] == 480

    def test_cleanup_configuration_defaults(self, outbox_test_domain):
        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")

        assert processor.cleanup_config["published_retention_hours"] == 168
        assert processor.cleanup_config["abandoned_retention_hours"] == 720

    @pytest.mark.asyncio
    async def test_periodic_cleanup_trigger(self, outbox_test_domain):
        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        processor.cleanup_config["cleanup_interval_ticks"] = 3
        await processor.initialize()

        cleanup_called = {"count": 0}

        async def mock_perform_cleanup():
            cleanup_called["count"] += 1

        processor._perform_cleanup = mock_perform_cleanup

        for _ in range(3):
            await processor.tick()

        # The third tick runs the cleanup and resets the tick counter.
        assert cleanup_called["count"] == 1

        await processor.tick()
        await processor.tick()
        assert cleanup_called["count"] == 1

        await processor.tick()
        assert cleanup_called["count"] == 2

    @pytest.mark.asyncio
    async def test_cleanup_interval_is_capped_at_10000_ticks(self, outbox_test_domain):
        old_published = persist_outbox_messages(outbox_test_domain)[0]
        old_published.status = OutboxStatus.PUBLISHED.value
        old_published.published_at = datetime.now(UTC) - timedelta(days=30)
        outbox_repo = outbox_test_domain._get_outbox_repo("default")
        outbox_repo.add(old_published)

        processor = OutboxProcessor(
            MockEngine(outbox_test_domain), "default", "default"
        )
        processor.cleanup_config["cleanup_interval_ticks"] = 10001
        await processor.initialize()
        processor.tick_count = 9998

        await processor.tick()
        assert old_published.id in {m.id for m in outbox_repo.find_published()}

        await processor.tick()
        assert old_published.id not in {m.id for m in outbox_repo.find_published()}
        assert processor.tick_count == 0

    @pytest.mark.asyncio
    async def test_perform_cleanup_functionality(self, outbox_test_domain):
        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        processor.cleanup_config = {
            "published_retention_hours": 24,
            "abandoned_retention_hours": 48,
            "batch_size": 5000,
        }
        await processor.initialize()

        outbox_repo = outbox_test_domain._get_outbox_repo("default")

        old_published = persist_outbox_messages(outbox_test_domain, prefix="oldpub")[0]
        old_published.message_id = "old-pub"
        old_published.status = OutboxStatus.PUBLISHED.value
        old_published.published_at = datetime.now(UTC) - timedelta(days=2)
        outbox_repo.add(old_published)

        old_abandoned = persist_outbox_messages(outbox_test_domain, prefix="oldaband")[
            0
        ]
        old_abandoned.message_id = "old-aband"
        old_abandoned.status = OutboxStatus.ABANDONED.value
        old_abandoned.last_processed_at = datetime.now(UTC) - timedelta(days=3)
        outbox_repo.add(old_abandoned)

        recent_published = persist_outbox_messages(
            outbox_test_domain, prefix="recentpub"
        )[0]
        recent_published.message_id = "recent-pub"
        recent_published.status = OutboxStatus.PUBLISHED.value
        recent_published.published_at = datetime.now(UTC) - timedelta(hours=12)
        outbox_repo.add(recent_published)

        assert len(outbox_repo.find_published()) == 2
        assert len(outbox_repo.find_abandoned()) == 1

        await processor._perform_cleanup()

        remaining_published = outbox_repo.find_published()
        remaining_abandoned = outbox_repo.find_abandoned()

        assert len(remaining_published) == 1
        assert remaining_published[0].message_id == "recent-pub"
        assert len(remaining_abandoned) == 0

    @pytest.mark.asyncio
    async def test_cleanup_error_handling(self, outbox_test_domain):
        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")
        await processor.initialize()

        original_cleanup = processor.outbox_repo.cleanup_old_messages

        def failing_cleanup(*args, **kwargs):
            raise Exception("Cleanup error")

        processor.outbox_repo.cleanup_old_messages = failing_cleanup

        # The test passes when _perform_cleanup raises nothing.
        await processor._perform_cleanup()

        processor.outbox_repo.cleanup_old_messages = original_cleanup

    @pytest.mark.asyncio
    async def test_cleanup_with_no_outbox_repo(self):
        domain = Domain(name="TestNoRepo")
        domain.init(traverse=False)

        with domain.domain_context():
            engine = MockEngine(domain)
            processor = OutboxProcessor(engine, "default", "default")
            # Skipping initialize() leaves outbox_repo as None. The test passes
            # when _perform_cleanup raises nothing.
            await processor._perform_cleanup()

    def test_cleanup_interval_configuration(self, outbox_test_domain):
        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default")

        assert processor.cleanup_config["cleanup_interval_ticks"] == 86400

        assert processor.tick_count == 0


@pytest.mark.database
class TestOutboxProcessorAdaptiveBackoff:
    def test_max_tick_interval_defaults_to_disable_backoff(self, outbox_test_domain):
        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default", tick_interval=1.0)
        assert processor.max_tick_interval == 1.0
        assert processor._base_tick_interval == 1.0

    def test_max_tick_interval_below_base_disables_backoff(self, outbox_test_domain):
        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(
            engine,
            "default",
            "default",
            tick_interval=1.0,
            max_tick_interval=0.5,
        )
        assert processor.max_tick_interval == 1.0

    def test_max_tick_interval_above_base_enables_backoff(self, outbox_test_domain):
        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(
            engine,
            "default",
            "default",
            tick_interval=1.0,
            max_tick_interval=5.0,
        )
        assert processor.max_tick_interval == 5.0

    @pytest.mark.asyncio
    async def test_empty_poll_doubles_tick_interval_up_to_cap(self, outbox_test_domain):
        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(
            engine,
            "default",
            "default",
            tick_interval=1.0,
            max_tick_interval=5.0,
        )
        await processor.initialize()

        await processor.tick()
        assert processor.tick_interval == 2.0
        await processor.tick()
        assert processor.tick_interval == 4.0
        await processor.tick()
        # Doubling 4.0 would give 8.0, above the cap.
        assert processor.tick_interval == 5.0
        await processor.tick()
        assert processor.tick_interval == 5.0

    @pytest.mark.asyncio
    async def test_non_empty_poll_resets_tick_interval_to_base(
        self, outbox_test_domain
    ):
        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(
            engine,
            "default",
            "default",
            tick_interval=1.0,
            max_tick_interval=5.0,
        )
        await processor.initialize()

        await processor.tick()
        await processor.tick()
        assert processor.tick_interval == 4.0

        persist_outbox_messages(outbox_test_domain)
        await processor.tick()
        assert processor.tick_interval == 1.0

    @pytest.mark.asyncio
    async def test_disabled_backoff_keeps_constant_interval(self, outbox_test_domain):
        engine = MockEngine(outbox_test_domain)
        processor = OutboxProcessor(engine, "default", "default", tick_interval=2.0)
        await processor.initialize()

        await processor.tick()
        await processor.tick()
        assert processor.tick_interval == 2.0


@pytest.mark.database
class TestOutboxAdaptiveBackoffConfig:
    def test_engine_propagates_max_tick_interval(self):
        custom_config = {
            "enable_outbox": True,
            "server": {"default_subscription_type": "stream"},
            "outbox": {
                "broker": "default",
                "messages_per_tick": 5,
                "tick_interval": 1.0,
                "max_tick_interval": 5.0,
            },
            "brokers": {"default": {"provider": "inline"}},
        }
        domain = Domain(name="TestAdaptiveBackoffConfig", config=custom_config)
        try:
            _register_an_aggregate(domain)
            domain.init(traverse=False)

            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                assert len(engine._outbox_processors) > 0
                for processor in engine._outbox_processors.values():
                    assert processor._base_tick_interval == 1.0
                    assert processor.max_tick_interval == 5.0
        finally:
            domain.close()

    def test_engine_default_disables_backoff(self):
        custom_config = {
            "enable_outbox": True,
            "server": {"default_subscription_type": "stream"},
            "outbox": {
                "broker": "default",
                "tick_interval": 1.0,
            },
            "brokers": {"default": {"provider": "inline"}},
        }
        domain = Domain(name="TestNoBackoffConfig", config=custom_config)
        try:
            _register_an_aggregate(domain)
            domain.init(traverse=False)

            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                assert len(engine._outbox_processors) > 0
                for processor in engine._outbox_processors.values():
                    # A max_tick_interval equal to the base disables the doubling.
                    assert processor.max_tick_interval == processor._base_tick_interval
        finally:
            domain.close()
