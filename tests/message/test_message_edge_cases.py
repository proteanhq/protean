from datetime import UTC, datetime
from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.exceptions import DeserializationError
from protean.fields import Identifier, String
from protean.utils.eventing import (
    DomainMeta,
    EventStoreMeta,
    Message,
    MessageEnvelope,
    MessageHeaders,
    MessageType,
    Metadata,
)


class User(BaseAggregate):
    email: String()
    name: String()


class Register(BaseCommand):
    id: Identifier(identifier=True)
    email: String()
    name: String()


class Registered(BaseEvent):
    id: Identifier(identifier=True)
    email: String()
    name: String()


class UnregisteredCommand(BaseCommand):
    """A command that is never registered with the domain."""

    id: Identifier(identifier=True)
    data: String()


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(User, event_sourced=True)
    test_domain.register(Register, part_of=User)
    test_domain.register(Registered, part_of=User)
    test_domain.init(traverse=False)


class TestTraceParentHandling:
    def test_build_headers_with_traceparent_dict(self):
        trace_id = "1234567890abcdef1234567890abcdef"
        parent_id = "abcdef1234567890"

        message_dict = {
            "data": {"test": "data"},
            "metadata": {
                "domain": {
                    "fqn": "test.Event",
                    "kind": "EVENT",
                    "version": 1,
                }
            },
            "headers": {
                "id": str(uuid4()),
                "type": "test.Event",
                "time": datetime.now(UTC).isoformat(),
                "stream": "test-stream",
                "traceparent": {
                    "trace_id": trace_id,
                    "parent_id": parent_id,
                    "sampled": True,
                },
            },
        }

        metadata_dict = {}
        Message._build_headers(metadata_dict, message_dict)

        assert metadata_dict["headers"] is not None
        assert metadata_dict["headers"].traceparent is not None
        assert metadata_dict["headers"].traceparent.trace_id == trace_id
        assert metadata_dict["headers"].traceparent.parent_id == parent_id
        assert metadata_dict["headers"].traceparent.sampled is True


class TestMessageExtractionFallbacks:
    def test_extract_message_id_fallback(self):
        msg = Message(
            data={"test": "data"},
            metadata={
                "headers": MessageHeaders(
                    type="test.Event",
                    time=datetime.now(UTC),
                ),
            },
        )

        message_dict = {"id": "fallback-id-123"}

        result = Message._extract_message_id(msg, message_dict)
        assert result == "fallback-id-123"

    def test_extract_message_type_fallback(self):
        msg = Message(
            data={"test": "data"},
            metadata={
                "headers": MessageHeaders(
                    id=str(uuid4()),
                    time=datetime.now(UTC),
                ),
            },
        )

        message_dict = {"type": "fallback.Event.v1"}

        result = Message._extract_message_type(msg, message_dict)
        assert result == "fallback.Event.v1"


class TestMessageDeserializationEdgeCases:
    def test_deserialize_message_with_headers_fallback_values(self):
        message_dict = {
            "data": {"email": "test@example.com", "name": "Test User"},
            "metadata": {
                "domain": {
                    "fqn": "test.User.Registered.v1",
                    "kind": "EVENT",
                    "version": 1,
                },
            },
            "id": str(uuid4()),
            "time": datetime.now(UTC).isoformat(),
            "type": "test.Registered.v1",
            "stream": "test::user-123",
        }

        message = Message.deserialize(message_dict, validate=False)

        assert message.metadata.headers.id == message_dict["id"]
        assert message.metadata.headers.time.isoformat() == message_dict["time"]
        assert message.metadata.headers.type == message_dict["type"]
        assert message.metadata.headers.stream == message_dict["stream"]

    def test_deserialize_message_with_traceparent_in_headers(self):
        trace_id = "1234567890abcdef1234567890abcdef"
        parent_id = "abcdef1234567890"

        message_dict = {
            "data": {"email": "test@example.com", "name": "Test User"},
            "metadata": {
                "headers": {
                    "id": str(uuid4()),
                    "time": datetime.now(UTC).isoformat(),
                    "type": "test.Registered.v1",
                    "stream": "test::user-123",
                    "traceparent": {
                        "trace_id": trace_id,
                        "parent_id": parent_id,
                        "sampled": True,
                    },
                },
                "domain": {
                    "fqn": "test.User.Registered.v1",
                    "kind": "EVENT",
                    "version": 1,
                },
            },
        }

        message = Message.deserialize(message_dict, validate=False)

        assert message.metadata.headers.traceparent is not None
        assert message.metadata.headers.traceparent.trace_id == trace_id
        assert message.metadata.headers.traceparent.parent_id == parent_id
        assert message.metadata.headers.traceparent.sampled is True

    def test_deserialize_message_with_event_store_meta_from_root(self):
        message_dict = {
            "data": {"email": "test@example.com", "name": "Test User"},
            "metadata": {
                "headers": {
                    "id": str(uuid4()),
                    "time": datetime.now(UTC).isoformat(),
                    "type": "test.Registered.v1",
                    "stream": "test::user-123",
                },
                "domain": {
                    "fqn": "test.User.Registered.v1",
                    "kind": "EVENT",
                    "version": 1,
                },
            },
            "position": 5,
            "global_position": 100,
        }

        message = Message.deserialize(message_dict, validate=False)

        assert message.metadata.event_store is not None
        assert message.metadata.event_store.position == 5
        assert message.metadata.event_store.global_position == 100

    def test_deserialize_message_with_only_position(self):
        message_dict = {
            "data": {"email": "test@example.com", "name": "Test User"},
            "metadata": {
                "headers": {
                    "id": str(uuid4()),
                    "time": datetime.now(UTC).isoformat(),
                    "type": "test.Registered.v1",
                    "stream": "test::user-123",
                },
                "domain": {
                    "fqn": "test.User.Registered.v1",
                    "kind": "EVENT",
                    "version": 1,
                },
            },
            "position": 5,
        }

        message = Message.deserialize(message_dict, validate=False)

        assert message.metadata.event_store is not None
        assert message.metadata.event_store.position == 5
        assert message.metadata.event_store.global_position is None


class TestMessageSafeGetAttr:
    def test_safe_get_attr_with_valid_path(self):
        message = Message(
            data={"test": "data"},
            metadata={
                "headers": MessageHeaders(
                    id=str(uuid4()),
                    stream="test-stream",
                    type="test.Event",
                    time=datetime.now(UTC),
                ),
                "event_store": EventStoreMeta(
                    position=10,
                    global_position=100,
                ),
            },
        )

        result = message._safe_get_attr(message.metadata, "headers.stream")
        assert result == "test-stream"

        result = message._safe_get_attr(message.metadata, "event_store.position")
        assert result == 10

    def test_safe_get_attr_with_missing_attribute(self):
        message = Message(
            data={"test": "data"},
            metadata={
                "headers": MessageHeaders(
                    id=str(uuid4()),
                    type="test.Event",
                    time=datetime.now(UTC),
                ),
            },
        )

        result = message._safe_get_attr(
            message.metadata, "headers.stream", "default-stream"
        )
        assert result == "default-stream"

        result = message._safe_get_attr(
            message.metadata, "event_store.position", "no-position"
        )
        assert result == "no-position"

    def test_safe_get_attr_with_attribute_error(self):
        message = Message(
            data={"test": "data"},
            metadata={
                "headers": MessageHeaders(
                    id=str(uuid4()),
                    type="test.Event",
                    time=datetime.now(UTC),
                )
            },
        )

        result = message._safe_get_attr(None, "headers.stream", "fallback")
        assert result == "fallback"

        result = message._safe_get_attr("not_an_object", "some.path", "default")
        assert result == "default"


class TestMessageBuildErrorContext:
    def test_build_error_context_with_full_metadata(self):
        message = Message(
            data={"test": "data"},
            metadata={
                "headers": MessageHeaders(
                    id=str(uuid4()),
                    stream="test-stream",
                    type="test.Event",
                    time=datetime.now(UTC),
                ),
                "domain": DomainMeta(
                    fqn="test.Event",
                    kind="EVENT",
                    version=1,
                ),
                "event_store": EventStoreMeta(
                    position=10,
                    global_position=100,
                ),
                "envelope": MessageEnvelope(
                    specversion="1.0",
                    checksum="abc123",
                ),
            },
        )

        error = ValueError("Test error")
        context = message._build_error_context(error)

        assert context["type"] == "test.Event"
        assert context["stream_name"] == "test-stream"
        assert context["metadata_kind"] == "EVENT"
        assert context["position"] == 10
        assert context["global_position"] == 100
        assert context["original_exception_type"] == "ValueError"
        assert context["has_metadata"] is True
        assert context["has_data"] is True
        assert context["envelope"]["checksum"] == "abc123"


class TestValidateAggregateAssociation:
    def test_validate_aggregate_association_raises_error(self):
        from protean.exceptions import ConfigurationError

        class MockCommand:
            class meta_:
                part_of = None

            def __init__(self):
                self.__class__.__name__ = "OrphanCommand"

        orphan = MockCommand()

        with pytest.raises(ConfigurationError) as exc_info:
            Message._validate_aggregate_association(orphan)

        assert "is not associated with an aggregate" in str(exc_info.value)
        assert "OrphanCommand" in str(exc_info.value)


class TestMessageFromDomainObjectEdgeCases:
    def test_determine_expected_version_for_command(self):
        cmd = Register(id=str(uuid4()), email="test@example.com", name="Test User")

        metadata_dict = {
            "headers": MessageHeaders(
                id=str(uuid4()),
                type="test.Register",
                time=datetime.now(UTC),
            ),
            "domain": DomainMeta(
                fqn="test.Register",
                kind=MessageType.COMMAND.value,
                version=1,
            ),
        }
        # object.__setattr__() bypasses the command's immutability check.
        object.__setattr__(cmd, "_metadata", Metadata(**metadata_dict))

        result = Message._determine_expected_version(cmd)
        assert result is None

    def test_determine_expected_version_for_fact_event(self, test_domain):
        class UserFactEvent(BaseEvent):
            id: Identifier(identifier=True)
            email: String()
            name: String()

        # The framework sets ``is_fact_event`` when it generates a fact event.
        # ``register`` does not accept it, so the test sets it after registration.
        test_domain.register(UserFactEvent, part_of=User)
        UserFactEvent.meta_.is_fact_event = True
        test_domain.init(traverse=False)

        metadata_dict = {
            "headers": MessageHeaders(
                id=str(uuid4()),
                type="test.UserFactEvent",
                time=datetime.now(UTC),
            ),
            "domain": DomainMeta(
                fqn="test.UserFactEvent",
                kind=MessageType.EVENT.value,
                version=1,
            ),
        }

        fact_event = UserFactEvent(
            id=str(uuid4()), email="test@example.com", name="Test User"
        )
        object.__setattr__(fact_event, "_metadata", Metadata(**metadata_dict))

        result = Message._determine_expected_version(fact_event)
        assert result is None


class TestMessageToDomainObjectValidation:
    def test_to_domain_object_success(self, test_domain):
        message = Message(
            data={"id": str(uuid4()), "email": "test@example.com", "name": "Test User"},
            metadata={
                "headers": MessageHeaders(
                    id=str(uuid4()),
                    type=Registered.__type__,
                    time=datetime.now(UTC),
                    stream="test::user-123",
                ),
                "domain": DomainMeta(
                    fqn="test.Registered",
                    kind=MessageType.EVENT.value,
                    version=1,
                ),
            },
        )

        result = message.to_domain_object()

        assert isinstance(result, Registered)
        assert result.email == "test@example.com"
        assert result.name == "Test User"
        assert result._metadata is not None
        assert result._metadata.headers.id == message.metadata.headers.id

    def test_to_domain_object_with_unsupported_kind(self, test_domain):
        message = Message(
            data={"test": "data"},
            metadata={
                "headers": MessageHeaders(
                    id=str(uuid4()),
                    type="test.Unknown",
                    time=datetime.now(UTC),
                ),
                "domain": DomainMeta(
                    fqn="test.Unknown",
                    kind="UNSUPPORTED",
                    version=1,
                ),
            },
        )

        with pytest.raises(DeserializationError) as exc_info:
            message.to_domain_object()

        # to_domain_object() wraps the InvalidDataError in a DeserializationError.
        assert "Message type is not supported for deserialization" in str(
            exc_info.value
        )

    def test_to_domain_object_with_unregistered_type(self, test_domain):
        message = Message(
            data={"test": "data"},
            metadata={
                "headers": MessageHeaders(
                    id=str(uuid4()),
                    type="test.UnregisteredEvent.v1",
                    time=datetime.now(UTC),
                ),
                "domain": DomainMeta(
                    fqn="test.UnregisteredEvent",
                    kind=MessageType.EVENT.value,
                    version=1,
                ),
            },
        )

        with pytest.raises(DeserializationError) as exc_info:
            message.to_domain_object()

        # to_domain_object() wraps the ConfigurationError in a DeserializationError.
        assert "is not registered with the domain" in str(exc_info.value)
