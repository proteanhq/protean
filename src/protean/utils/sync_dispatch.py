"""Breadth-first dispatch of events under ``event_processing = "sync"``."""

from __future__ import annotations

import logging
import sys
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from protean.utils.eventing import Message, Metadata
from protean.utils.globals import g
from protean.utils.telemetry import describe_exception

logger = logging.getLogger(__name__)

# The queue and the drain flag are attributes of the domain-context ``g``. ``g`` is
# thread-local, and each domain context has its own. The access-log counters use
# the same scope. The FIFO queue therefore holds one dispatch chain. The keys start
# with an underscore, as ``g._access_log_*`` does, to avoid a collision with user
# state.
_QUEUE_KEY = "_sync_dispatch_queue"
_DRAINING_KEY = "_sync_dispatch_draining"


def dispatch_events_sync(
    events: Iterable[Any], handlers_for: Callable[[Any], Iterable[Any]]
) -> None:
    """Dispatch ``events`` breadth-first to the handlers ``handlers_for`` returns.

    The events that a handler raises run only after its unit of work commits. Any
    process manager transition commits first as well. The async engine behaves the
    same way.

    Under depth-first dispatch, a nested handler runs before a multi-step process
    manager writes the transition for its current step. The process manager then
    cannot load its own saved state for the next step. The saga then stalls silently
    after step 1. Depth-first dispatch can also run the projector for a nested event
    before the projector for the original event. A create-then-update read model
    then raises ``ObjectNotFoundError`` on the update. See ADR-0053.

    Every synchronous dispatch site should call this function. A site that enqueues
    and drains by hand can leave out the drain. Its events then never run. A site
    that calls ``handler._handle`` directly dispatches depth-first.
    """
    for event in events:
        for handler_cls in handlers_for(event):
            enqueue_sync_dispatch(event, handler_cls)
    drain_sync_dispatch()


def enqueue_sync_dispatch(event: Any, handler_cls: Any) -> None:
    """Queue one ``(event, handler)`` pair for breadth-first dispatch."""
    queue = getattr(g, _QUEUE_KEY, None)
    if queue is None:
        queue = deque()
        setattr(g, _QUEUE_KEY, queue)

    queue.append((event, handler_cls))


def drain_sync_dispatch() -> None:
    """Run every queued ``(event, handler)`` pair in FIFO order.

    Each handler runs with its event as ``g.message_in_context``, as in the async
    engine. The messages it raises or dispatches then name the event as their
    cause. The drain restores the previous value after each pair.

    Only the outermost call drains. A nested call, such as a handler's own
    UnitOfWork commit, returns at once, and the outermost drain runs the pairs
    it enqueued. The queue is cleared when the drain ends, even when it raises.

    Every pair runs even when an earlier one fails, as under async, where each
    handler class has its own subscription. Once the queue is empty, a single
    failure is raised unchanged and several are raised together as an
    ``ExceptionGroup``. This includes ``ExpectedVersionError``. The commit that
    calls the drain has already saved its writes, so a rerun of the command cannot
    resolve the conflict. When version retry is enabled, the ``@handle`` wrapper of
    an event handler or projector re-runs the method on a conflict.

    Raises:
        BaseException: A ``BaseException`` that is not an ``Exception``, such
            as ``KeyboardInterrupt``, ends the drain where it is raised and
            propagates at once. Failures collected before it are attached to
            it as a note and logged. See ADR-0031.
    """
    if getattr(g, _DRAINING_KEY, False):
        return

    setattr(g, _DRAINING_KEY, True)
    failures: list[Exception] = []
    try:
        queue = getattr(g, _QUEUE_KEY, None) or ()
        while queue:
            event, handler_cls = queue.popleft()
            try:
                with _message_in_context(_message_for(event)):
                    handler_cls._handle(event)
            # A failure to build the event's message also counts as a failure
            # of this handler class. Catch `Exception` only, so an interrupt or a
            # cancellation still stops the drain where it is raised. `ExceptionGroup` below also
            # rejects a bare `BaseException` as a member.
            except Exception as exc:  # noqa: BLE001 - collected and re-raised below
                failures.append(exc)
            except BaseException as exc:
                _carry_discarded_failures(failures, exc)
                raise

        if failures:
            if len(failures) == 1:
                # Raise a lone failure unwrapped, so the caller sees its own type.
                raise failures[0]
            raise ExceptionGroup(
                f"Synchronous dispatch: {len(failures)} handler classes failed",
                failures,
            )
    finally:
        g.pop(_QUEUE_KEY, None)
        g.pop(_DRAINING_KEY, None)


def _carry_discarded_failures(
    failures: Sequence[Exception], exc: BaseException
) -> None:
    """Report the failures collected before *exc* ended the drain.

    The report is a note on *exc* and an error log record. The drain re-raises only
    *exc*, so the earlier failures have no other report.
    """
    if not failures:
        return

    # Each of the two steps below catches its own errors. A user exception with a
    # broken ``__str__`` would otherwise raise here and replace *exc*, and so would
    # one whose ``__notes__`` is not a list. *exc* can be an interrupt.
    try:
        # One group keeps the note within the length bound of ``describe_exception``.
        exc.add_note(
            describe_exception(
                ExceptionGroup(
                    "Synchronous dispatch ended early; these handler-class "
                    "failures were not raised",
                    failures,
                )
            )
        )
    except Exception as note_error:  # noqa: BLE001 - must not replace the exception it annotates
        logger.debug("Could not note the discarded failures: %r", note_error)

    try:
        logger.error(
            "sync_dispatch.sibling_failures_discarded",
            extra={"discarded": len(failures)},
            exc_info=failures[0],
        )
    except Exception as log_error:  # noqa: BLE001 - logging is broken, so warn on stderr
        print(
            f"Warning: could not log {len(failures)} discarded handler failures: "
            f"{describe_exception(log_error)}",
            file=sys.stderr,
        )


def _message_for(event: Any) -> Message:
    """Return the message that one handler of ``event`` runs under.

    Each call builds a new message, so a handler that changes its message leaves
    the next handler's message as it was. The async engine also gives each
    handler class its own copy.
    """
    if event.meta_.part_of:
        return Message.from_domain_object(event)

    # An external event belongs to another domain's aggregate, and
    # ``from_domain_object`` refuses an event with no ``part_of``. The event's
    # own metadata carries the ids that the handler's messages need. The copy
    # keeps a handler's change to the message off the event itself.
    return Message(data=event.payload, metadata=Metadata(**event._metadata.to_dict()))


@contextmanager
def _message_in_context(value: Any) -> Iterator[None]:
    """Set ``g.message_in_context`` to ``value`` for the block, then restore it.

    A ``None`` value removes the key, as the command processor and the engine do.
    """
    previous = g.get("message_in_context")
    _set_message_context(value)
    try:
        yield
    finally:
        _set_message_context(previous)


def _set_message_context(value: Any) -> None:
    if value is not None:
        g.message_in_context = value
    else:
        g.pop("message_in_context", None)
