"""The engine copies a message's metadata extensions into ``g``.

Enrichers set the extensions during the original request, so an async handler
sees the same context, such as ``tenant_id`` and ``user_id``, as the caller.
"""

from uuid import uuid4

import pytest

from protean import apply
from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.fields import Identifier, String
from protean.server import Engine
from protean.utils.eventing import (
    Message,
    Metadata,
)
from protean.utils.globals import g
from protean.utils.mixins import handle


class UserRegistered(BaseEvent):
    user_id = Identifier()
    email = String()


class User(BaseAggregate):
    email = String()

    @apply
    def on_registered(self, event: UserRegistered) -> None:
        self.email = event.email


captured_g_attrs: list[dict] = []


class ExtensionCapturingHandler(BaseEventHandler):
    """Records the ``g`` attributes it sees while it handles an event."""

    @handle(UserRegistered)
    def on_registered(self, event: UserRegistered) -> None:
        captured_g_attrs.append(
            {
                "tenant_id": g.get("tenant_id"),
                "user_id": g.get("user_id"),
                "request_id": g.get("request_id"),
                "message_in_context": g.get("message_in_context"),
            }
        )


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User, event_sourced=True)
    test_domain.register(UserRegistered, part_of=User)
    test_domain.register(ExtensionCapturingHandler, part_of=User)
    test_domain.init(traverse=False)


@pytest.fixture(autouse=True)
def reset_captured():
    yield
    captured_g_attrs.clear()


def _make_message_with_extensions(
    extensions: dict | None = None,
) -> Message:
    user_id = str(uuid4())
    user = User(id=user_id, email="test@example.com")
    user.raise_(UserRegistered(user_id=user_id, email="test@example.com"))

    event = user._events[-1]
    message = Message.from_domain_object(event)

    if extensions is not None:
        message = Message(
            data=message.data,
            metadata=Metadata(
                headers=message.metadata.headers,
                envelope=message.metadata.envelope,
                domain=message.metadata.domain,
                event_store=message.metadata.event_store,
                extensions=extensions,
            ),
        )

    return message


@pytest.mark.asyncio
async def test_extensions_available_as_g_attributes_and_cleaned_up(test_domain):
    message = _make_message_with_extensions(
        {
            "tenant_id": "acme-corp",
            "user_id": "user-42",
            "request_id": "req-abc",
            "custom_key": "custom_value",
        }
    )

    engine = Engine(domain=test_domain, test_mode=True)

    with test_domain.domain_context():
        result = await engine.handle_message(ExtensionCapturingHandler, message)

        # The engine pops its inner domain context when handle_message returns.
        assert g.get("tenant_id") is None
        assert g.get("custom_key") is None
        assert g.get("message_in_context") is None

    assert result is True
    assert len(captured_g_attrs) == 1
    assert captured_g_attrs[0]["tenant_id"] == "acme-corp"
    assert captured_g_attrs[0]["user_id"] == "user-42"
    assert captured_g_attrs[0]["request_id"] == "req-abc"
    msg_ctx = captured_g_attrs[0]["message_in_context"]
    assert isinstance(msg_ctx, Message)
    assert msg_ctx.metadata.extensions["tenant_id"] == "acme-corp"


@pytest.mark.asyncio
@pytest.mark.parametrize("extensions", [{}, None], ids=["empty", "default"])
async def test_no_extensions_no_issue(test_domain, extensions):
    message = _make_message_with_extensions(extensions)

    engine = Engine(domain=test_domain, test_mode=True)
    result = await engine.handle_message(ExtensionCapturingHandler, message)

    assert result is True
    assert len(captured_g_attrs) == 1
    assert captured_g_attrs[0]["tenant_id"] is None


@pytest.mark.asyncio
async def test_extensions_cleaned_up_on_error(test_domain):
    class FailingHandler(BaseEventHandler):
        @handle(UserRegistered)
        def on_registered(self, event: UserRegistered) -> None:
            captured_g_attrs.append({"tenant_id": g.get("tenant_id")})
            raise RuntimeError("intentional failure")

    test_domain.register(FailingHandler, part_of=User)
    test_domain.init(traverse=False)

    message = _make_message_with_extensions({"tenant_id": "acme-corp"})

    engine = Engine(domain=test_domain, test_mode=True)

    with test_domain.domain_context():
        result = await engine.handle_message(FailingHandler, message)

        assert result is False
        assert captured_g_attrs[0]["tenant_id"] == "acme-corp"
        assert g.get("tenant_id") is None
