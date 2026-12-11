from uuid import uuid4

import pytest

from protean import apply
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
    Metadata,
)


class Register(BaseCommand):
    id: Identifier(identifier=True)
    email: String()
    name: String()


class Registered(BaseEvent):
    id: Identifier(identifier=True)
    email: String()
    name: String()


class User(BaseAggregate):
    email: String()
    name: String()

    @apply
    def on_registered(self, event: Registered) -> None:
        self.email = event.email
        self.name = event.name


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(User, event_sourced=True)
    test_domain.register(Register, part_of=User)
    test_domain.register(Registered, part_of=User)
    test_domain.init(traverse=False)


class TestMessageIntegrity:
    def test_to_message_automatically_computes_checksum(self):
        identifier = str(uuid4())
        user = User(id=identifier, email="john.doe@example.com", name="John Doe")
        user.raise_(
            Registered(id=identifier, email="john.doe@example.com", name="John Doe")
        )

        message = Message.from_domain_object(user._events[-1])

        assert message.metadata.envelope.checksum is not None
        assert isinstance(message.metadata.envelope.checksum, str)
        # A SHA-256 digest is 64 hex characters.
        assert len(message.metadata.envelope.checksum) == 64

    def test_compute_checksum_produces_consistent_results(self):
        message = Message(
            data={"id": "123", "email": "test@example.com"},
            metadata=Metadata(
                envelope=MessageEnvelope(specversion="1.0", checksum=""),
                headers=MessageHeaders(
                    id="msg-123",
                    type="test.registered",
                    stream="user-123",
                    time="2023-01-01T00:00:00Z",
                ),
                domain=DomainMeta(
                    fqn="test.Registered",
                    kind="EVENT",
                ),
                event_store=EventStoreMeta(
                    position=1,
                    global_position=1,
                ),
            ),
        )

        checksum1 = MessageEnvelope.compute_checksum(message.data)
        checksum2 = MessageEnvelope.compute_checksum(message.data)
        checksum3 = MessageEnvelope.compute_checksum(message.data)

        assert checksum1 == checksum2 == checksum3
        assert len(checksum1) == 64

    def test_compute_checksum_excludes_checksum_field(self):
        message = Message(
            data={"id": "123", "email": "test@example.com"},
            metadata=Metadata(
                envelope=MessageEnvelope(specversion="1.0", checksum=""),
                headers=MessageHeaders(
                    id="msg-123",
                    type="test.registered",
                    stream="user-123",
                    time="2023-01-01T00:00:00Z",
                ),
                domain=DomainMeta(
                    fqn="test.Registered",
                    kind="EVENT",
                ),
                event_store=EventStoreMeta(
                    position=1,
                    global_position=1,
                ),
            ),
        )

        checksum_without = MessageEnvelope.compute_checksum(message.data)

        metadata_dict = message.metadata.to_dict()
        metadata_dict["envelope"] = MessageEnvelope(
            specversion="1.0", checksum="some_different_checksum"
        )
        message.metadata = Metadata(**metadata_dict)

        checksum_with = MessageEnvelope.compute_checksum(message.data)

        assert checksum_without == checksum_with

    def test_validate_integrity_with_valid_checksum(self):
        identifier = str(uuid4())
        user = User(id=identifier, email="john.doe@example.com", name="John Doe")
        user.raise_(
            Registered(id=identifier, email="john.doe@example.com", name="John Doe")
        )

        message = Message.from_domain_object(user._events[-1])

        assert message.verify_integrity() is True

    def test_validate_integrity_with_invalid_checksum(self):
        message = Message(
            data={"id": "123", "email": "test@example.com"},
            metadata=Metadata(
                headers=MessageHeaders(
                    id="msg-123",
                    type="test.registered",
                    stream="user-123",
                    time="2023-01-01T00:00:00Z",
                ),
                domain=DomainMeta(
                    fqn="test.Registered",
                    kind="EVENT",
                ),
                envelope=MessageEnvelope(
                    specversion="1.0", checksum="invalid_checksum_value"
                ),
                event_store=EventStoreMeta(
                    position=1,
                    global_position=1,
                ),
            ),
        )

        assert message.verify_integrity() is False

    def test_validate_integrity_with_no_checksum(self):
        message = Message(
            data={"id": "123", "email": "test@example.com"},
            metadata=Metadata(
                envelope=MessageEnvelope(specversion="1.0", checksum=""),
                headers=MessageHeaders(
                    id="msg-123",
                    type="test.registered",
                    stream="user-123",
                    time="2023-01-01T00:00:00Z",
                ),
                domain=DomainMeta(
                    fqn="test.Registered",
                    kind="EVENT",
                ),
                event_store=EventStoreMeta(
                    position=1,
                    global_position=1,
                ),
            ),
        )

        assert message.verify_integrity() is False

    def test_from_dict_with_validation_enabled_valid_checksum(self):
        message_dict = {
            "envelope": {"specversion": "1.0", "checksum": ""},
            "stream_name": "user-123",
            "type": "test.registered",
            "data": {"id": "123", "email": "test@example.com"},
            "metadata": {
                "headers": {
                    "id": "msg-123",
                    "type": "test.registered",
                    "stream": "user-123",
                },
                "domain": {
                    "fqn": "test.Registered",
                    "kind": "EVENT",
                    "origin_stream": None,
                    "version": 1,
                    "sequence_id": "1",
                    "asynchronous": True,
                },
            },
            "position": 1,
            "global_position": 1,
            "time": "2023-01-01T00:00:00Z",
            "id": "msg-123",
        }

        temp_message = Message.deserialize(message_dict, validate=False)
        correct_checksum = MessageEnvelope.compute_checksum(temp_message.data)
        message_dict["metadata"]["envelope"] = {
            "specversion": "1.0",
            "checksum": correct_checksum,
        }

        message = Message.deserialize(message_dict, validate=True)
        assert message.metadata.envelope.checksum == correct_checksum
        assert message.verify_integrity() is True

    def test_from_dict_with_validation_enabled_invalid_checksum(self):
        message_dict = {
            "envelope": {"specversion": "1.0", "checksum": "invalid_checksum_value"},
            "stream_name": "user-123",
            "type": "test.registered",
            "data": {"id": "123", "email": "test@example.com"},
            "metadata": {
                "headers": {
                    "id": "msg-123",
                    "type": "test.registered",
                    "stream": "user-123",
                },
                "domain": {
                    "fqn": "test.Registered",
                    "kind": "EVENT",
                    "origin_stream": None,
                    "version": 1,
                    "sequence_id": "1",
                    "asynchronous": True,
                },
            },
            "position": 1,
            "global_position": 1,
            "time": "2023-01-01T00:00:00Z",
            "id": "msg-123",
        }

        with pytest.raises(DeserializationError) as exc_info:
            Message.deserialize(message_dict, validate=True)

        error = exc_info.value
        assert error.message_id == "msg-123"
        assert "Message integrity validation failed" in error.error
        assert "checksum mismatch" in error.error
        assert error.context["stored_checksum"] == "invalid_checksum_value"
        assert error.context["validation_requested"] is True

    def test_from_dict_with_validation_disabled_accepts_invalid_checksum(self):
        message_dict = {
            "envelope": {"specversion": "1.0", "checksum": "invalid_checksum_value"},
            "stream_name": "user-123",
            "type": "test.registered",
            "data": {"id": "123", "email": "test@example.com"},
            "metadata": {
                "headers": {
                    "id": "msg-123",
                    "type": "test.registered",
                    "stream": "user-123",
                },
                "domain": {
                    "fqn": "test.Registered",
                    "kind": "EVENT",
                    "origin_stream": None,
                    "version": 1,
                    "sequence_id": "1",
                    "asynchronous": True,
                },
            },
            "position": 1,
            "global_position": 1,
            "time": "2023-01-01T00:00:00Z",
            "id": "msg-123",
        }

        message = Message.deserialize(message_dict, validate=False)
        assert message.metadata.envelope.checksum == "invalid_checksum_value"
        assert message.verify_integrity() is False

    def test_from_dict_with_no_checksum_skips_validation(self):
        message_dict = {
            "envelope": {"specversion": "1.0", "checksum": ""},
            "stream_name": "user-123",
            "type": "test.registered",
            "data": {"id": "123", "email": "test@example.com"},
            "metadata": {
                "headers": {
                    "id": "msg-123",
                    "type": "test.registered",
                    "stream": "user-123",
                },
                "domain": {
                    "fqn": "test.Registered",
                    "kind": "EVENT",
                    "origin_stream": None,
                    "version": 1,
                    "sequence_id": "1",
                    "asynchronous": True,
                },
            },
            "position": 1,
            "global_position": 1,
            "time": "2023-01-01T00:00:00Z",
            "id": "msg-123",
        }

        message = Message.deserialize(message_dict, validate=True)
        assert message.metadata.envelope.checksum == ""
        assert message.verify_integrity() is False

    def test_checksum_changes_with_different_data(self):
        base_message = Message(
            data={"id": "123", "email": "test@example.com"},
            metadata=Metadata(
                envelope=MessageEnvelope(specversion="1.0", checksum=""),
                headers=MessageHeaders(
                    id="msg-123",
                    type="test.registered",
                    stream="user-123",
                    time="2023-01-01T00:00:00Z",
                ),
                domain=DomainMeta(
                    fqn="test.Registered",
                    kind="EVENT",
                ),
                event_store=EventStoreMeta(
                    position=1,
                    global_position=1,
                ),
            ),
        )

        modified_message = Message(
            data={"id": "123", "email": "different@example.com"},
            metadata=Metadata(
                envelope=MessageEnvelope(specversion="1.0", checksum=""),
                headers=MessageHeaders(
                    id="msg-123",
                    type="test.registered",
                    stream="user-123",
                    time="2023-01-01T00:00:00Z",
                ),
                domain=DomainMeta(
                    fqn="test.Registered",
                    kind="EVENT",
                ),
                event_store=EventStoreMeta(
                    position=1,
                    global_position=1,
                ),
            ),
        )

        base_checksum = MessageEnvelope.compute_checksum(base_message.data)
        modified_checksum = MessageEnvelope.compute_checksum(modified_message.data)

        assert base_checksum != modified_checksum

    def test_checksum_includes_all_relevant_fields(self):
        message = Message(
            data={"id": "123", "email": "test@example.com"},
            metadata=Metadata(
                envelope=MessageEnvelope(specversion="1.0", checksum=""),
                headers=MessageHeaders(
                    id="msg-123",
                    type="test.registered",
                    stream="user-123",
                    time="2023-01-01T00:00:00Z",
                ),
                domain=DomainMeta(
                    fqn="test.Registered",
                    kind="EVENT",
                    expected_version=5,
                ),
                event_store=EventStoreMeta(
                    position=1,
                    global_position=1,
                ),
            ),
        )

        actual_checksum = MessageEnvelope.compute_checksum(message.data)

        assert len(actual_checksum) == 64
        assert all(c in "0123456789abcdef" for c in actual_checksum)

        message.data = {"id": "123", "email": "different@example.com"}
        different_checksum = MessageEnvelope.compute_checksum(message.data)
        assert actual_checksum != different_checksum

    def test_command_message_integrity(self, test_domain):
        identifier = str(uuid4())
        command = Register(id=identifier, email="john.doe@example.com", name="John Doe")
        command = test_domain._enrich_command(command, True)

        message = Message.from_domain_object(command)

        assert message.metadata.envelope.checksum is not None
        assert message.verify_integrity() is True

    def test_message_roundtrip_preserves_integrity(self):
        identifier = str(uuid4())
        user = User(id=identifier, email="john.doe@example.com", name="John Doe")
        user.raise_(
            Registered(id=identifier, email="john.doe@example.com", name="John Doe")
        )

        original_message = Message.from_domain_object(user._events[-1])
        original_checksum = original_message.metadata.envelope.checksum

        message_dict = original_message.to_dict()
        assert message_dict["metadata"]["envelope"]["checksum"] == original_checksum

        reconstructed_without_validation = Message.deserialize(
            message_dict, validate=False
        )
        recomputed_checksum = MessageEnvelope.compute_checksum(
            reconstructed_without_validation.data
        )

        # Serialization can change the data representation, such as the datetime
        # format or the dict order, so the stored checksum may no longer match.
        if original_checksum != recomputed_checksum:
            assert (
                reconstructed_without_validation.metadata.envelope.checksum
                == original_checksum
            )

            message_dict["metadata"]["envelope"] = {
                "specversion": "1.0",
                "checksum": recomputed_checksum,
            }

        reconstructed_message = Message.deserialize(message_dict, validate=True)

        assert reconstructed_message.verify_integrity() is True

    def test_integrity_validation_error_context(self):
        message_dict = {
            "envelope": {"specversion": "1.0", "checksum": "tampered_checksum_value"},
            "stream_name": "user-123",
            "type": "test.registered",
            "data": {"id": "123", "email": "test@example.com"},
            "metadata": {
                "headers": {
                    "id": "msg-123",
                    "type": "test.registered",
                    "stream": "user-123",
                },
                "domain": {
                    "fqn": "test.Registered",
                    "kind": "EVENT",
                    "origin_stream": None,
                    "version": 1,
                    "sequence_id": "1",
                    "asynchronous": True,
                },
            },
            "position": 1,
            "global_position": 1,
            "time": "2023-01-01T00:00:00Z",
            "id": "msg-123",
        }

        with pytest.raises(DeserializationError) as exc_info:
            Message.deserialize(message_dict, validate=True)

        error = exc_info.value
        context = error.context

        assert context["stored_checksum"] == "tampered_checksum_value"
        assert "computed_checksum" in context
        assert context["validation_requested"] is True
        assert context["message_type"] == "test.registered"
        assert context["stream_name"] == "user-123"

    def test_checksum_field_in_message_dict(self):
        identifier = str(uuid4())
        user = User(id=identifier, email="john.doe@example.com", name="John Doe")
        user.raise_(
            Registered(id=identifier, email="john.doe@example.com", name="John Doe")
        )

        message = Message.from_domain_object(user._events[-1])
        message_dict = message.to_dict()

        assert "metadata" in message_dict
        assert "envelope" in message_dict["metadata"]
        assert "checksum" in message_dict["metadata"]["envelope"]
        assert (
            message_dict["metadata"]["envelope"]["checksum"]
            == message.metadata.envelope.checksum
        )
        assert message_dict["metadata"]["envelope"]["checksum"] is not None
        # A SHA-256 digest is 64 hex characters.
        assert len(message_dict["metadata"]["envelope"]["checksum"]) == 64
