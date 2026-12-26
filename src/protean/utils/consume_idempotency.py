"""Skip a redelivered message that a projector or subscriber has already processed.

Event delivery to projectors is at-least-once. After a crash the outbox lock
expires and the outbox publishes the message again. A broker also redelivers a
message whose read-model write committed before the ack. See ADR-0017.

A consumer's own broker messages wait in the unit of work and go out after the
marker commits. The marker stores them until they are sent, so a redelivery after
a failed send or a crash sends them again. Delivery of these messages is at least
once.
"""

from __future__ import annotations

import json
import logging
import weakref
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import uuid4

from pydantic_core import to_json

from protean.core.aggregate import BaseAggregate
from protean.core.index import Index
from protean.core.repository import BaseRepository
from protean.core.unit_of_work import UnitOfWork, _uow_stack
from protean.exceptions import InsufficientDataError
from protean.fields import field
from protean.utils import fqn
from protean.utils.class_form import check_not_pending
from protean.utils.globals import current_domain
from protean.utils.query import Q

logger = logging.getLogger(__name__)

MESSAGE_ID_MAX_LENGTH = 255


# The marker repositories of the idempotent handlers whose calls run, outermost
# first. A handler called inside one with the same repository, at any depth,
# leaves its messages to the outer marker, which commits in the same
# transaction. A handler on another database keeps its own, since the two
# commits can fail apart.
_active_marker_repos: ContextVar[tuple[ProcessedMessageRepository, ...]] = ContextVar(
    "_active_marker_repos", default=()
)

_MarkerKey = tuple[int, str, str]

# The markers whose messages a Unit of Work in this context has queued, with
# that Unit of Work and its transaction. Until it has sent them, a second
# dispatch of the message queues them no second time. Such a dispatch comes from
# the same Unit of Work, or from a synchronous subscriber that the send reaches.
_queued_markers: ContextVar[
    dict[_MarkerKey, tuple[weakref.ref[UnitOfWork], object | None]] | None
] = ContextVar("_queued_markers", default=None)


class ProcessedMessage(BaseAggregate):
    """A record that a handler has processed a message.

    ``handler`` is the fully qualified name of the handler: ``module.Class.method``
    for a projector method and ``module.Class`` for a subscriber. Each handler then
    deduplicates the same message on its own.

    ``unsent_messages`` holds the broker messages the handler queued while it
    processed the message, each as ``{"stream", "message", "broker"}``, until the
    unit of work has sent them. It is None when nothing waits to be sent.
    ``message`` holds the payload as JSON text. A document store then maps the
    same three string fields for every handler, whatever its payloads hold.
    """

    # The class statement registers this class in no domain.
    __protean_framework_built__ = True

    # The framework states the identifier's type and length, so the table is the
    # same for every ``identity_type`` and ``identity_strategy`` of the domain.
    id: str = field(
        identifier=True, max_length=36, default_factory=lambda: str(uuid4())
    )

    # A Protean message id (``headers.id``) is composite, such as
    # ``testdomain::order-<aggregate-id>-3``, and longer than a bare UUID. The
    # (message_id, handler) index needs the same 255-character limit as the outbox.
    message_id: str = field(max_length=MESSAGE_ID_MAX_LENGTH)
    handler: str = field(max_length=255)
    # ``mark()`` sets this from the domain clock, which ``cleanup_old_markers`` also
    # reads. The default factory serves direct construction only. It gets no domain
    # and may run with no domain context, so it uses real UTC.
    processed_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    unsent_messages: list[dict[str, Any]] | None = None


# On a relational provider the marker and the read-model write share one
# transaction. The unique index there rejects a second marker for the same
# (message_id, handler), so two concurrent redeliveries cannot both commit. Without
# the index, as on the in-memory provider, only the sequential ``is_processed()``
# check runs. That check is neither atomic nor safe under
# concurrency, so production idempotency needs a relational projection.
PROCESSED_MESSAGE_INDEXES = [
    Index("message_id", "handler", unique=True),
]


class ProcessedMessageRepository(BaseRepository):
    """Store the markers that record which handler processed which message."""

    # The class statement registers this class in no domain.
    __protean_framework_built__ = True

    def is_processed(self, message_id: str, handler: str) -> bool:
        """Return whether *handler* has already processed *message_id*."""
        return self.find_marker(message_id, handler) is not None

    def find_marker(self, message_id: str, handler: str) -> ProcessedMessage | None:
        """Return the marker of *handler* for *message_id*, or None."""
        rows = (
            self._dao.query.filter(message_id=message_id, handler=handler)
            .limit(1)  # The pair is unique, so one row is enough.
            .all(with_total=False)
            .items
        )
        return cast(ProcessedMessage, rows[0]) if rows else None

    def mark(
        self,
        message_id: str,
        handler: str,
        messages: list[tuple[str, dict[str, Any], str | None]] | None = None,
    ) -> None:
        """Record in the active Unit of Work that *handler* processed *message_id*.

        *messages* are the ``(stream, message, broker)`` entries the handler
        queued. The marker stores them as ``unsent_messages``, or None when there
        are none. Each payload is stored as JSON text, so a ``datetime`` or a
        ``UUID`` in it comes back as a string.
        """
        unsent = [
            {
                "stream": stream,
                "message": to_json(message, fallback=str).decode(),
                "broker": broker,
            }
            for stream, message, broker in messages or []
        ]
        self._dao.save(
            ProcessedMessage(
                message_id=message_id,
                handler=handler,
                processed_at=self._dao.domain.clock.now(),
                unsent_messages=unsent or None,
            )
        )

    def release_unsent(self, message_id: str, handler: str) -> None:
        """Set the marker's ``unsent_messages`` to None in the active Unit of Work."""
        self._dao.update_all(
            Q(message_id=message_id, handler=handler), {"unsent_messages": None}
        )

    def clear_unsent(self, message_id: str, handler: str) -> None:
        """Set the marker's ``unsent_messages`` to None in a write of its own.

        The write commits at once, outside any active Unit of Work.
        """
        self._dao.outside_uow().update_all(
            Q(message_id=message_id, handler=handler), {"unsent_messages": None}
        )

    def cleanup_old_markers(self, retention_hours: int, batch_size: int) -> int:
        """Delete markers older than *retention_hours* and return how many it deleted.

        A marker matters only while its event can still be redelivered, so markers
        older than the redelivery and recovery window are safe to delete. The method
        deletes in batches of *batch_size*, so a large backlog holds no long lock.

        Raises:
            ValueError: When *retention_hours* is negative.
        """
        # A negative window puts the threshold in the future. The delete would then
        # remove every marker, including new ones, and a redelivered event would
        # apply twice.
        if retention_hours < 0:
            raise ValueError("retention_hours cannot be negative")

        threshold = self._dao.domain.clock.now() - timedelta(hours=retention_hours)
        return self._delete_in_batches(Q(processed_at__lt=threshold), batch_size)


def resolve_dispatch_context(
    instance: Any, handler_fn: Any, event: Any
) -> tuple[Any, str, str] | None:
    """Return ``(repo, message_id, handler_id)`` for an idempotent handler, or None.

    The function returns the tuple only when the projector has ``idempotent=True``,
    the event carries a stable id, and the provider of the projection has a marker
    repository. Only a managed, database-backed provider has one. Otherwise the
    handler runs without deduplication. A cache-backed projection has no atomic
    marker, so its projector must write idempotent upserts.
    """
    # This module defines the function, so the ``@handle`` wrapper holds no projector,
    # projection or provider logic.
    meta = getattr(instance, "meta_", None)
    if not getattr(meta, "idempotent", False):
        return None

    metadata = getattr(event, "_metadata", None)
    message_id = getattr(getattr(metadata, "headers", None), "id", None)
    if not message_id:
        return None

    projection_cls = getattr(meta, "projector_for", None)
    provider_name = "default"
    if projection_cls is not None:
        provider_name = projection_cls.meta_.database

    try:
        repo = current_domain._get_processed_message_repo(provider_name)
    except KeyError:
        logger.debug(
            "Consume-side idempotency requested but provider '%s' has no marker "
            "store; %s runs without deduplication",
            provider_name,
            fqn(handler_fn),
        )
        return None

    return repo, message_id, fqn(handler_fn)


def extract_payload_message_id(message: dict[str, Any]) -> str | None:
    """Return the stripped ``metadata.headers.id`` of a broker payload, or None.

    Protean puts the source message id there when it publishes to a broker. The
    function returns None when the payload has no such key. It also returns None when
    the value is not a non-blank string, as in a raw external message.
    """
    try:
        value = message["metadata"]["headers"]["id"]
    except (KeyError, TypeError):
        return None

    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def run_once[T](
    repo: ProcessedMessageRepository,
    message_id: str,
    handler_id: str,
    call: Callable[[], T],
) -> T | None:
    """Return ``call()``, or None when *handler_id* already processed *message_id*.

    Run it inside a ``UnitOfWork``. A first delivery calls *call* and marks the
    message in that Unit of Work, with the broker messages *call* queued. A
    redelivery does not call *call*. When the marker still holds messages, the
    function queues them again. The Unit of Work sends them on commit. After
    a commit that sends them, a second write clears them from the marker. A
    failed send leaves them on the marker for the next redelivery.

    Called from inside a ``run_once`` call with the same *repo*, at any
    depth, the function leaves the messages to the outer marker: it marks with
    no messages, and it clears the messages it queues again in the same Unit
    of Work.

    While a Unit of Work in this context has queued a marker's messages and not
    yet sent them, a redelivery of that message does not queue them again.
    """
    # A nested UnitOfWork is never on the stack, so this is the outermost one.
    # Its queue can hold the outer caller's messages, so the handler's own are
    # the ones queued during the call.
    uow = cast(UnitOfWork, _uow_stack.top)
    active = _active_marker_repos.get()
    inner = any(outer is repo for outer in active)
    key = (id(repo), message_id, handler_id)
    marker = repo.find_marker(message_id, handler_id)
    if marker is not None:
        if marker.unsent_messages and not _queued_in_live_uow(key):
            for item in marker.unsent_messages:
                uow.register_message(
                    item["stream"], json.loads(item["message"]), item["broker"]
                )
            if inner:
                _note_queued(uow, key)
                repo.release_unsent(message_id, handler_id)
            else:
                _clear_after_publish(uow, repo, key)
        return None

    start = len(uow._messages_to_dispatch)
    token = _active_marker_repos.set((*active, repo))
    try:
        result = call()
    finally:
        _active_marker_repos.reset(token)
    queued = [] if inner else uow._messages_to_dispatch[start:]
    repo.mark(message_id, handler_id, queued)
    if queued:
        _clear_after_publish(uow, repo, key)
    return result


def _queued_in_live_uow(key: _MarkerKey) -> bool:
    entry = (_queued_markers.get() or {}).get(key)
    if entry is None:
        return False
    uow = entry[0]()
    # A Unit of Work that has ended, or has started again, no longer holds the
    # messages: its send failed or it rolled back.
    return uow is not None and uow.in_progress and uow._transaction is entry[1]


def _note_queued(
    uow: UnitOfWork, key: _MarkerKey
) -> dict[_MarkerKey, tuple[weakref.ref[UnitOfWork], object | None]]:
    queued = _queued_markers.get()
    if queued is None:
        queued = {}
        _queued_markers.set(queued)
    for stale in [k for k in queued if not _queued_in_live_uow(k)]:
        del queued[stale]
    queued[key] = (weakref.ref(uow), uow._transaction)
    return queued


def _clear_after_publish(
    uow: UnitOfWork, repo: ProcessedMessageRepository, key: _MarkerKey
) -> None:
    queued = _note_queued(uow, key)
    _, message_id, handler_id = key

    def clear() -> None:
        queued.pop(key, None)
        repo.clear_unsent(message_id, handler_id)

    uow._after_publish.append(clear)


def dispatch_to_subscriber(subscriber_cls: Any, message: dict[str, Any]) -> None:
    """Call a new instance of *subscriber_cls* with *message*.

    A subscriber without ``idempotent=True`` gets the call directly. An idempotent
    subscriber runs inside a ``UnitOfWork`` that also checks and writes its marker
    in ``meta_.database``. The marker key is the payload's ``metadata.headers.id``
    and the fully qualified name of the subscriber. A message already marked is
    skipped, and the messages its marker still holds are sent again (see
    ``run_once``). An exception from the subscriber propagates and leaves no
    marker.

    Raises:
        InsufficientDataError: The subscriber is idempotent and the payload has
            no non-blank string ``metadata.headers.id``, or that id is longer
            than ``MESSAGE_ID_MAX_LENGTH`` characters. The subscriber does not
            run.
        IncorrectUsageError: The domain registered the subscriber after its
            ``init()`` and has not run ``init()`` since.
    """
    check_not_pending(subscriber_cls)
    if not getattr(subscriber_cls.meta_, "idempotent", False):
        subscriber_cls()(message)
        return

    handler_id = fqn(subscriber_cls)
    message_id = _subscriber_message_id(handler_id, message)
    repo = cast(
        ProcessedMessageRepository,
        current_domain._get_processed_message_repo(subscriber_cls.meta_.database),
    )
    with UnitOfWork():
        run_once(repo, message_id, handler_id, lambda: subscriber_cls()(message))


def _subscriber_message_id(handler_id: str, message: dict[str, Any]) -> str:
    """Return the payload id an idempotent subscriber deduplicates on.

    Raises:
        InsufficientDataError: The id is missing, blank, not a string, or too
            long for the marker column. The error is also logged.
    """
    # The broker-assigned delivery id is not a fallback key: a redelivery can
    # carry a new one, so it would not deduplicate.
    message_id = extract_payload_message_id(message)
    if message_id is None:
        error = (
            f"Idempotent subscriber `{handler_id}` received a payload with no "
            "non-blank string `metadata.headers.id`; it needs that id to "
            "deduplicate the message"
        )
    elif len(message_id) > MESSAGE_ID_MAX_LENGTH:
        # Rejected before the call: the marker write would fail only after the
        # subscriber ran, and every redelivery would repeat that.
        error = (
            f"Idempotent subscriber `{handler_id}` received a payload whose "
            f"`metadata.headers.id` is longer than {MESSAGE_ID_MAX_LENGTH} "
            "characters; the marker cannot store it"
        )
    else:
        return message_id

    logger.error(error)
    raise InsufficientDataError(error)


def cleanup_processed_messages(
    domain: Any,
    retention_hours: int | None = None,
    batch_size: int | None = None,
) -> int:
    """Delete markers older than the retention window and return how many it deleted.

    The function deletes in batches on every managed provider that has a marker
    table. The defaults come from ``[consume_idempotency.cleanup]``: 7 days and 5000
    rows. Run it on a schedule, such as ``protean idempotency cleanup`` from a cron
    job. It does nothing when no projector or subscriber opts into idempotency.
    """
    if not getattr(domain, "has_idempotent_consumers", False):
        return 0

    cleanup_config = domain.config.get("consume_idempotency", {}).get("cleanup", {})
    hours = (
        retention_hours
        if retention_hours is not None
        else cleanup_config.get("retention_hours", 168)
    )
    size = (
        batch_size if batch_size is not None else cleanup_config.get("batch_size", 5000)
    )

    with domain.domain_context():
        return sum(
            repo.cleanup_old_markers(hours, batch_size=size)
            for repo in domain._infrastructure.processed_message_repos.values()
        )
