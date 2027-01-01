"""The idempotency-key checks the engine's subscriptions make around a handler run."""

import logging
from typing import TYPE_CHECKING, Any

from protean.utils.eventing import MessageType
from protean.utils.idempotency import SUCCESS

if TYPE_CHECKING:
    from protean.server.engine import Engine
    from protean.utils.eventing import Message
    from protean.utils.idempotency import IdempotencyStore

logger = logging.getLogger(__name__)


def _idempotency_key(message: "Message") -> str | None:
    headers = message.metadata.headers if message.metadata else None
    return headers.idempotency_key if headers else None


def is_command(message: "Message") -> bool:
    """Return whether the message's metadata marks it as a command."""
    domain_meta = message.metadata.domain if message.metadata else None
    return domain_meta is not None and domain_meta.kind == MessageType.COMMAND.value


def is_handled(store: "IdempotencyStore", message: "Message") -> bool:
    """Return whether the message's idempotency key is recorded as ``success``.

    An ``accepted`` key belongs to a command that waits for its handler.
    """
    key = _idempotency_key(message)
    if not key or not store.is_active:
        return False
    existing = store.check(key)
    return existing is not None and existing.get("status") == SUCCESS


def record_handled(store: "IdempotencyStore", message: "Message") -> None:
    """Record the message's idempotency key as ``success`` once the engine handled it.

    With no ``accepted`` or ``success`` entry under the key, the result is the
    message's stream position, or ``None`` when the message came from a broker.
    """
    key = _idempotency_key(message)
    if not key or not store.is_active:
        return
    event_store = message.metadata.event_store if message.metadata else None
    store.record_handled(key, event_store.position if event_store else None)


async def handle_once(
    engine: "Engine", handler: Any, message: "Message", worker_id: str
) -> bool:
    """Run ``handler`` on a broker message, and return whether it succeeded.

    A command whose idempotency key is recorded as ``success`` counts as
    handled, and the handler does not run. The key of an event is not checked.
    """
    # Several handlers consume one event. A key recorded by the first of them
    # would stop the others.
    if not is_command(message):
        return await engine.handle_message(handler, message, worker_id=worker_id)

    store = engine.domain.idempotency_store
    if is_handled(store, message):
        headers = message.metadata.headers if message.metadata else None
        logger.info(
            "subscription.already_handled",
            extra={
                "message_id": headers.id if headers else None,
                "message_type": headers.type if headers else None,
                "worker_id": worker_id,
            },
        )
        return True

    is_successful = await engine.handle_message(handler, message, worker_id=worker_id)
    if is_successful:
        record_handled(store, message)
    return is_successful
