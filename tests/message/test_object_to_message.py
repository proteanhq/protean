from uuid import UUID, uuid4

import pytest

from protean import Aggregate, Command, Event, apply
from protean.exceptions import IncorrectUsageError
from protean.fields import field
from protean.ir.diagnostics import DiagnosticCode
from protean.utils.eventing import Message


class Register(Command, part_of="User"):
    id: str = field(identifier=True)
    email: str | None = None
    name: str | None = None


class Activate(Command):
    id: str | None = None


class Registered(Event, part_of="User"):
    id: str = field(identifier=True)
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


def test_construct_message_from_event():
    identifier = str(uuid4())
    user = User(id=identifier, email="john.doe@example.com", name="John Doe")
    user.raise_(Registered(id=identifier, email="john.doe@gmail.com", name="John Doe"))

    # UnitOfWork makes the same call.
    message = Message.from_domain_object(user._events[-1])

    assert message is not None
    assert type(message) is Message

    assert message.metadata.headers.type == Registered.__type__
    assert (
        message.metadata.headers.stream == f"{User.meta_.stream_category}-{identifier}"
    )
    assert message.metadata.domain.kind == "EVENT"
    assert message.data == user._events[-1].payload
    assert message.metadata.headers.time is not None
    assert message.metadata.domain.expected_version == user._version - 1

    message_dict = message.to_dict()

    assert message_dict["metadata"]["headers"]["type"] == Registered.__type__
    assert message_dict["metadata"]["domain"]["kind"] == "EVENT"
    assert (
        message_dict["metadata"]["headers"]["stream"]
        == f"{User.meta_.stream_category}-{identifier}"
    )
    assert message_dict["data"] == user._events[-1].payload
    assert message_dict["metadata"]["headers"]["time"] is not None
    assert message_dict["metadata"]["domain"]["expected_version"] == user._version - 1


def test_each_event_expects_the_version_before_it():
    identifier = str(uuid4())
    user = User(id=identifier, email="john.doe@example.com", name="John Doe")
    for _ in range(3):
        user.raise_(Registered(id=identifier, email="john@gmail.com", name="John"))

    expected_versions = [
        Message.from_domain_object(event).metadata.domain.expected_version
        for event in user._events
    ]

    assert expected_versions == [-1, 0, 1]
    assert expected_versions[-1] == user._version - 1


def test_construct_message_from_command(test_domain):
    identifier = str(uuid4())
    command = Register(id=identifier, email="john.doe@gmail.com", name="John Doe")
    command_with_metadata = test_domain._enrich_command(command, True)
    test_domain.process(command)

    messages = test_domain.event_store.read("test::user:command")
    assert len(messages) == 1

    message = messages[0]
    assert type(message) is Message

    assert message.metadata.headers.type == Register.__type__
    assert (
        message.metadata.headers.stream
        == f"{User.meta_.stream_category}:command-{identifier}"
    )
    assert message.metadata.domain.kind == "COMMAND"
    assert message.data == command_with_metadata.payload
    assert message.metadata.headers.time is not None

    message_dict = message.to_dict()
    assert message_dict["metadata"]["headers"]["type"] == Register.__type__
    assert message_dict["metadata"]["domain"]["kind"] == "COMMAND"
    assert (
        message_dict["metadata"]["headers"]["stream"]
        == f"{User.meta_.stream_category}:command-{identifier}"
    )
    assert message_dict["data"] == command_with_metadata.payload
    assert message_dict["metadata"]["headers"]["time"] is not None


def test_construct_message_from_command_without_identifier(test_domain):
    identifier = str(uuid4())
    command = SendEmailCommand(to="john.doe@gmail.com", subject="Foo", content="Bar")
    test_domain.process(command)

    messages = test_domain.event_store.read("test::send_email:command")
    assert len(messages) == 1

    message = messages[0]
    assert type(message) is Message

    message_dict = message.to_dict()
    identifier = message_dict["metadata"]["headers"]["stream"].split(
        f"{SendEmail.meta_.stream_category}:command-", 1
    )[1]

    try:
        UUID(identifier, version=4)
    except ValueError:
        pytest.fail("Command identifier is not a valid UUID")


def test_construct_message_from_either_event_or_command(test_domain):
    identifier = str(uuid4())
    command = Register(id=identifier, email="john.doe@gmail.com", name="John Doe")
    command = test_domain._enrich_command(command, True)

    message = Message.from_domain_object(command)

    assert message is not None
    assert type(message) is Message

    assert message.metadata.headers.type == Register.__type__
    assert (
        message.metadata.headers.stream
        == f"{User.meta_.stream_category}:command-{identifier}"
    )
    assert message.metadata.domain.kind == "COMMAND"
    assert message.data == command.payload

    user = User(id=identifier, email="john.doe@example.com", name="John Doe")
    user.raise_(Registered(id=identifier, email="john.doe@gmail.com", name="John Doe"))
    event = user._events[-1]

    # UnitOfWork makes the same call.
    message = Message.from_domain_object(event)

    assert message is not None
    assert type(message) is Message

    assert message.metadata.headers.type == Registered.__type__
    assert (
        message.metadata.headers.stream == f"{User.meta_.stream_category}-{identifier}"
    )
    assert message.metadata.domain.kind == "EVENT"
    assert message.data == event.payload
    assert message.metadata.headers.time is not None


def test_object_is_registered_with_domain():
    with pytest.raises(IncorrectUsageError) as exc:
        Message.from_domain_object(Activate(id=str(uuid4())))

    assert exc.value.code == DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED
    assert "is not registered in a domain" in str(exc.value)
