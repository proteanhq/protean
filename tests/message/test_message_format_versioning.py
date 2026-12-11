from uuid import uuid4

import pytest

from protean import apply
from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.fields import Identifier, String
from protean.utils.eventing import (
    DomainMeta,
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


class TestMessageFormatVersioning:
    def test_new_message_has_default_format_version(self):
        identifier = str(uuid4())
        user = User(id=identifier, email="john.doe@example.com", name="John Doe")
        user.raise_(
            Registered(id=identifier, email="john.doe@example.com", name="John Doe")
        )

        message = Message.from_domain_object(user._events[-1])

        assert message.metadata.envelope.specversion == "1.0"

    def test_message_to_dict_includes_format_version(self):
        identifier = str(uuid4())
        user = User(id=identifier, email="john.doe@example.com", name="John Doe")
        user.raise_(
            Registered(id=identifier, email="john.doe@example.com", name="John Doe")
        )

        message = Message.from_domain_object(user._events[-1])
        message_dict = message.to_dict()

        assert "metadata" in message_dict
        assert "envelope" in message_dict["metadata"]
        assert message_dict["metadata"]["envelope"]["specversion"] == "1.0"

    def test_from_dict_with_format_version(self):
        message_dict = {
            "envelope": {"specversion": "1.0", "checksum": ""},
            "headers": {"id": "no-data-msg-1", "type": "test.registered", "time": None},
            "type": "test.registered",
            "data": {"id": "123", "email": "test@example.com"},
            "metadata": {
                "headers": {
                    "id": "test-id",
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

        message = Message.deserialize(message_dict)

        assert message.metadata.envelope.specversion == "1.0"
        assert message.metadata.headers.stream == "user-123"
        assert message.metadata.headers.type == "test.registered"

    def test_from_dict_without_format_version_defaults_to_1_0(self):
        message_dict = {
            "envelope": {"checksum": ""},
            "headers": {"id": "test-id", "type": "test.registered", "time": None},
            "type": "test.registered",
            "data": {"id": "123", "email": "test@example.com"},
            "metadata": {
                "headers": {
                    "id": "test-id",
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

        message = Message.deserialize(message_dict)

        assert message.metadata.envelope.specversion == "1.0"

    def test_from_dict_with_different_format_version(self):
        message_dict = {
            "envelope": {"specversion": "2.0", "checksum": ""},
            "headers": {"id": "test-id", "type": "test.registered", "time": None},
            "type": "test.registered",
            "data": {"id": "123", "email": "test@example.com"},
            "metadata": {
                "headers": {
                    "id": "test-id",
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

        message = Message.deserialize(message_dict)

        assert message.metadata.envelope.specversion == "2.0"

    def test_command_message_has_format_version(self, test_domain):
        identifier = str(uuid4())
        command = Register(id=identifier, email="john.doe@example.com", name="John Doe")
        command = test_domain._enrich_command(command, True)

        message = Message.from_domain_object(command)

        assert message.metadata.envelope.specversion == "1.0"

        message_dict = message.to_dict()
        assert message_dict["metadata"]["envelope"]["specversion"] == "1.0"

    def test_message_roundtrip_preserves_format_version(self):
        identifier = str(uuid4())
        user = User(id=identifier, email="john.doe@example.com", name="John Doe")
        user.raise_(
            Registered(id=identifier, email="john.doe@example.com", name="John Doe")
        )

        original_message = Message.from_domain_object(user._events[-1])
        assert original_message.metadata.envelope.specversion == "1.0"

        message_dict = original_message.to_dict()
        assert message_dict["metadata"]["envelope"]["specversion"] == "1.0"

        # Serialization can change the data representation, so the test recomputes the
        # checksum before it deserializes with validation.
        temp_message = Message.deserialize(message_dict, validate=False)
        if (
            MessageEnvelope.compute_checksum(temp_message.data)
            != original_message.metadata.envelope.checksum
        ):
            message_dict["metadata"]["envelope"]["checksum"] = (
                MessageEnvelope.compute_checksum(temp_message.data)
            )

        reconstructed_message = Message.deserialize(message_dict, validate=True)
        assert reconstructed_message.metadata.envelope.specversion == "1.0"

        assert (
            reconstructed_message.metadata.headers.stream
            == original_message.metadata.headers.stream
        )
        assert (
            reconstructed_message.metadata.headers.type
            == original_message.metadata.headers.type
        )
        assert reconstructed_message.data == original_message.data

    def test_message_creation_with_explicit_format_version(self):
        message = Message(
            data={"test": "data"},
            metadata=Metadata(
                envelope=MessageEnvelope(specversion="2.5", checksum=""),
                headers=MessageHeaders(
                    id="test-id",
                    type="test.event",
                    stream="test-stream",
                ),
                domain=DomainMeta(
                    fqn="test.Event",
                    kind="EVENT",
                ),
            ),
        )

        assert message.metadata.envelope.specversion == "2.5"

    def test_message_format_version_field_properties(self):
        message = Message(
            data={},
            metadata=Metadata(
                envelope=MessageEnvelope(),
                headers=MessageHeaders(
                    id="test-id",
                    type="test.event",
                    stream="test-stream",
                ),
                domain=DomainMeta(
                    fqn="test.Event",
                    kind="EVENT",
                ),
            ),
        )
        assert message.metadata.envelope.specversion == "1.0"

        metadata_dict = message.metadata.to_dict()
        metadata_dict["envelope"] = MessageEnvelope(specversion="3.14", checksum="")
        message.metadata = Metadata(**metadata_dict)
        assert message.metadata.envelope.specversion == "3.14"

    def test_multiple_messages_same_format_version(self):
        identifier1 = str(uuid4())
        identifier2 = str(uuid4())

        user1 = User(id=identifier1, email="user1@example.com", name="User One")
        user2 = User(id=identifier2, email="user2@example.com", name="User Two")

        user1.raise_(
            Registered(id=identifier1, email="user1@example.com", name="User One")
        )
        user2.raise_(
            Registered(id=identifier2, email="user2@example.com", name="User Two")
        )

        message1 = Message.from_domain_object(user1._events[-1])
        message2 = Message.from_domain_object(user2._events[-1])

        assert message1.metadata.envelope.specversion == "1.0"
        assert message2.metadata.envelope.specversion == "1.0"
        assert (
            message1.metadata.envelope.specversion
            == message2.metadata.envelope.specversion
        )

    def test_format_version_with_empty_string(self):
        message_dict = {
            "envelope": {"specversion": "", "checksum": ""},
            "headers": {"id": "test-id", "type": "test.registered", "time": None},
            "type": "test.registered",
            "data": {"id": "123", "email": "test@example.com"},
            "metadata": {
                "headers": {
                    "id": "test-id",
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

        message = Message.deserialize(message_dict)
        # The String field treats an empty string as empty and uses the default "1.0".
        assert message.metadata.envelope.specversion == "1.0"

    def test_format_version_with_none_value(self):
        message_dict = {
            "envelope": {"specversion": None, "checksum": ""},
            "headers": {"id": "test-id", "type": "test.registered", "time": None},
            "type": "test.registered",
            "data": {"id": "123", "email": "test@example.com"},
            "metadata": {
                "headers": {
                    "id": "test-id",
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

        message = Message.deserialize(message_dict)
        # The String field treats None as empty and uses the default "1.0".
        assert message.metadata.envelope.specversion == "1.0"
