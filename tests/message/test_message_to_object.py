from datetime import UTC, datetime
from uuid import uuid4

import pytest

from protean import Aggregate, Command, Event, apply
from protean.exceptions import DeserializationError, InvalidDataError
from protean.fields import field
from protean.utils.eventing import DomainMeta, Message, MessageHeaders, Metadata


class Register(Command, part_of="User"):
    id: str = field(identifier=True)
    email: str | None = None
    name: str | None = None


class Activate(Command):
    id: str | None = None


class Registered(Event, part_of="User"):
    id: str | None = None
    email: str | None = None
    name: str | None = None


class User(Aggregate, event_sourced=True):
    email: str | None = None
    name: str | None = None

    @apply
    def on_registered(self, event: Registered) -> None:
        self.id = event.id
        self.email = event.email
        self.name = event.name


class SendEmail(Aggregate, event_sourced=True):
    to: str | None = None
    subject: str | None = None
    content: str | None = None


class SendEmailCommand(Command, part_of=SendEmail):
    to: str | None = None
    subject: str | None = None
    content: str | None = None


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(Registered)
    test_domain.register(SendEmail)
    test_domain.register(SendEmailCommand)
    test_domain.init(traverse=False)


def test_construct_event_from_message():
    identifier = str(uuid4())
    user = User(id=identifier, email="john.doe@gmail.com", name="John Doe")
    user.raise_(Registered(id=identifier, email="john.doe@gmail.com", name="John Doe"))
    message = Message.from_domain_object(user._events[-1])

    reconstructed_event = message.to_domain_object()
    assert isinstance(reconstructed_event, Registered)
    assert reconstructed_event.id == identifier


def test_construct_command_from_message(test_domain):
    identifier = str(uuid4())
    command = test_domain._enrich_command(
        Register(id=identifier, email="john.doe@gmail.com", name="John Doe"), True
    )
    message = Message.from_domain_object(command)

    reconstructed_command = message.to_domain_object()
    assert isinstance(reconstructed_command, Register)
    assert reconstructed_command.id == identifier


def test_invalid_message_throws_exception():
    message = Message(
        data={},
        metadata=Metadata(
            headers=MessageHeaders(
                id=str(uuid4()),
                type="test.Invalid",
                time=datetime.now(UTC),
            ),
            domain=DomainMeta(kind="INVALID"),
        ),
    )

    with pytest.raises(DeserializationError) as exc:
        message.to_domain_object()

    error = exc.value
    assert "Message type is not supported for deserialization" in error.error

    assert isinstance(error.__cause__, InvalidDataError)
    assert error.__cause__.messages == {
        "kind": ["Message type is not supported for deserialization"]
    }
