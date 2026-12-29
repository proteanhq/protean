from datetime import UTC, datetime
from unittest import mock
from uuid import uuid4

import pytest

from protean import Aggregate, Event, EventHandler
from protean.core.aggregate import apply
from protean.core.event import Metadata
from protean.server import Engine
from protean.utils import fqn
from protean.utils.eventing import Message
from protean.utils.mixins import handle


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
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(Activated)
    test_domain.register(UserEventHandler)
    test_domain.register(Email)
    test_domain.register(Sent)
    test_domain.register(EmailEventHandler)
    test_domain.init(traverse=False)


@pytest.mark.asyncio
async def test_no_filtering_for_event_handlers_without_defined_origin_stream(
    test_domain,
):
    engine = Engine(test_domain, test_mode=True)
    email_event_handler_subscription = engine._subscriptions[fqn(EmailEventHandler)]

    identifier = str(uuid4())
    user = User(id=identifier, email="john.doe@gmail.com", name="John Doe")
    email = Email(id=identifier, email="john.doe@gmail.com")

    user.raise_(Registered(id=identifier, email="john.doe@gmail.com", name="John Doe"))
    user.raise_(Activated(id=identifier, activated_at=datetime.now(UTC)))
    email.raise_(
        Sent(id=email.id, email="john.doe@gmail.com", sent_at=datetime.now(UTC))
    )
    messages = [
        Message.from_domain_object(user._events[0]),
        Message.from_domain_object(user._events[1]),
        Message.from_domain_object(email._events[0]),
    ]

    # The Sent message gets the user stream as its origin stream.
    from protean.utils.eventing import DomainMeta

    messages[2].metadata = Metadata(
        headers=messages[2].metadata.headers,
        envelope=messages[2].metadata.envelope,
        domain=DomainMeta(
            fqn=messages[2].metadata.domain.fqn,
            kind=messages[2].metadata.domain.kind,
            origin_stream=f"user-{identifier}",
            version=messages[2].metadata.domain.version,
            sequence_id=messages[2].metadata.domain.sequence_id,
            asynchronous=messages[2].metadata.domain.asynchronous,
        ),
    )

    mock_store_read = mock.Mock()
    mock_store_read.return_value = messages
    email_event_handler_subscription.event_store.read = mock_store_read

    filtered_messages = (
        await email_event_handler_subscription.get_next_batch_of_messages()
    )

    assert len(filtered_messages) == 3
    assert filtered_messages[0].metadata.headers.type == Registered.__type__
    assert filtered_messages[2].metadata.headers.type == Sent.__type__
