"""Rebuild projections by replaying stored events through their projectors."""

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ConfigurationError, NotSupportedError
from protean.port.cache import CacheCapabilities
from protean.utils import DomainObjects, fqn
from protean.utils.eventing import Message
from protean.utils.globals import current_uow
from protean.utils.query import Q
from protean.utils.telemetry import describe_exception

if TYPE_CHECKING:
    from protean.core.projection import BaseProjection
    from protean.core.projector import BaseProjector
    from protean.domain import Domain

logger = logging.getLogger(__name__)


@dataclass
class RebuildResult:
    """Result of a projection rebuild operation.

    Attributes:
        projection_name: Name of the projection class that was rebuilt.
        projectors_processed: Number of projectors that were run.
        categories_processed: Total stream categories read across all projectors.
        events_dispatched: Number of events successfully processed by handlers.
        events_skipped: Number of events that could not be resolved or failed
            during handler execution.
        errors: Error messages (empty on success). Non-empty errors cause
            ``success`` to return ``False``.
    """

    projection_name: str
    projectors_processed: int = 0
    categories_processed: int = 0
    events_dispatched: int = 0
    events_skipped: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        """Return ``True`` when the rebuild completed without errors."""
        return len(self.errors) == 0


def rebuild_projection(
    domain: "Domain",
    projection_cls: "type[BaseProjection]",
    batch_size: int = 500,
) -> RebuildResult:
    """Rebuild a projection by replaying events through its projectors.

    Truncates existing projection data, then replays all events from the
    event store through each projector that targets this projection. Each
    projector receives the events of its stream categories in ``global_position``
    order, which keeps events from different aggregates in the order the store
    wrote them. Upcasters apply during the replay. A second run truncates and
    replays from scratch again, with no checkpoint or partial state.

    The rebuild logs and skips an event that cannot be resolved or whose handler
    raises. It counts the event in ``events_skipped`` and continues. An
    unresolvable event is, for example, a deprecated event with no upcaster
    chain. The rebuild raises an error from reading the event store, and by then
    it has truncated the projection. The rebuild does not truncate a projection
    with no projectors. The result then carries an error.

    For a database-backed projection, the truncate also deletes the delivery
    markers of every idempotent projector targeting it, in the same
    transaction as the row delete. The replay then writes fresh markers. On a
    relational or in-memory provider, a failed marker delete rolls back the row
    delete. Elasticsearch has no transactions, so it gives no such rollback.

    Must be called after ``domain.init()`` and within
    ``domain.domain_context()``.

    Args:
        domain: The initialized domain instance.
        projection_cls: The projection whose data the rebuild replaces.
        batch_size: Number of events to read per batch from the event store.

    Returns:
        RebuildResult with counts and any errors.

    Raises:
        NotSupportedError: The projection is cache-backed and its cache does
            not support ``CacheCapabilities.PATTERN_MATCH``. The rebuild raises
            this error before it replays any event.
        TransactionError: The open Unit of Work started in another domain.
            The projection keeps its data.
    """
    if current_uow:
        # The replay skips an event whose handler raises, so without this check
        # a cache-backed projection would end up empty.
        current_uow._reject_work_of(domain)

    result = RebuildResult(projection_name=projection_cls.__name__)

    projectors = domain.projectors_for(projection_cls)
    if not projectors:
        result.errors.append(
            f"No projectors found for projection `{projection_cls.__name__}`"
        )
        return result

    _check_truncatable(domain, projection_cls)

    _truncate_projection(domain, projection_cls, projectors)
    logger.info("Truncated projection `%s`", projection_cls.__name__)

    for projector_cls in projectors:
        result.projectors_processed += 1
        categories = list(projector_cls.meta_.stream_categories)
        result.categories_processed += len(categories)

        dispatched, skipped = _replay_projector(
            domain, projector_cls, categories, batch_size
        )
        result.events_dispatched += dispatched
        result.events_skipped += skipped

    logger.info(
        "Rebuilt projection `%s`: %d events dispatched, %d skipped, "
        "%d projector(s), %d category/categories",
        projection_cls.__name__,
        result.events_dispatched,
        result.events_skipped,
        result.projectors_processed,
        result.categories_processed,
    )

    return result


def rebuild_all_projections(
    domain: "Domain",
    batch_size: int = 500,
) -> dict[str, RebuildResult]:
    """Rebuild all projections registered in the domain.

    Args:
        domain: The initialized domain instance.
        batch_size: Number of events to read per batch from the event store.

    Returns:
        Dictionary mapping projection class names to their RebuildResult.

    Raises:
        NotSupportedError: A cache-backed projection's cache does not support
            ``CacheCapabilities.PATTERN_MATCH``. It is raised before any
            projection is truncated or any event is replayed.
        TransactionError: The domain has a projection, and the open Unit of
            Work started in another domain. Every projection keeps its data.
    """
    projection_classes = [
        record.cls
        for record in domain.registry._elements[DomainObjects.PROJECTION.value].values()
        if not record.internal
    ]
    for projection_cls in projection_classes:
        if domain.projectors_for(projection_cls):
            _check_truncatable(domain, projection_cls)

    return {
        projection_cls.__name__: rebuild_projection(domain, projection_cls, batch_size)
        for projection_cls in projection_classes
    }


def _check_truncatable(
    domain: "Domain", projection_cls: "type[BaseProjection]"
) -> None:
    """Raise ``NotSupportedError`` if the projection's entries cannot be removed.

    A cache-backed projection is truncated with a key pattern, so its cache
    must support ``CacheCapabilities.PATTERN_MATCH``.
    """
    if not projection_cls.meta_.cache:
        return
    cache = domain.cache_for(projection_cls)
    if CacheCapabilities.PATTERN_MATCH not in cache.capabilities:
        raise NotSupportedError(
            f"Cache '{cache.name}' does not support "
            f"CacheCapabilities.PATTERN_MATCH, which rebuilding projection "
            f"`{projection_cls.__name__}` needs."
        )


def _truncate_projection(
    domain: "Domain",
    projection_cls: "type[BaseProjection]",
    projectors: "Iterable[type[BaseProjector]]",
) -> None:
    """Delete the projection's database rows or cache entries.

    For a database-backed projection, the same transaction also deletes the
    delivery markers of the idempotent projectors in ``projectors``.
    """
    if projection_cls.meta_.cache:
        cache = domain.cache_for(projection_cls)
        cache.remove_by_key_pattern(cache.pattern_for(projection_cls))
        return

    # A marker left behind makes the replay skip its event as an
    # already-processed redelivery, so the truncated projection stays empty.
    # The ids must match what dispatch writes: ``fqn`` of each handler method.
    handler_ids = sorted(
        {
            fqn(cast(Any, method))
            for projector_cls in projectors
            if projector_cls.meta_.idempotent
            for methods in projector_cls._handlers.values()
            for method in methods
        }
    )

    marker_repo = None
    if handler_ids:
        provider_name = projection_cls.meta_.database
        try:
            marker_repo = domain._get_processed_message_repo(provider_name)
        except KeyError:
            # Same fallback as dispatch: this provider has no marker store.
            marker_repo = None

    repo = domain.repository_for(projection_cls)
    # Rows first, markers second, in one unit of work: on a provider with
    # transactions (relational, memory) a failed marker delete rolls back the
    # row delete, so a failed rebuild leaves the projection as it was instead
    # of empty with its markers still in place. Elasticsearch has no
    # transactions and writes each delete at once, so it gets no rollback.
    with UnitOfWork():
        repo._dao.delete_all()
        if marker_repo is not None:
            marker_repo._dao.delete_all(Q(handler__in=handler_ids))


def _global_position(message: Message) -> int:
    """Return the store's ``global_position`` of *message*, or 0 when it has none."""
    # Event-store messages always carry this metadata. The check guards only
    # against corrupt store data.
    if message.metadata is None or message.metadata.event_store is None:
        return 0
    return message.metadata.event_store.global_position or 0


def _position_label(message: Message) -> object:
    return (
        message.metadata.event_store.global_position
        if message.metadata and message.metadata.event_store
        else "unknown"
    )


def _dispatch_message(projector_cls: "type[BaseProjector]", message: Message) -> bool:
    """Dispatch *message* through *projector_cls*.

    Returns True when the projector handled it. Returns False and logs the
    error when dispatch raised, so the caller counts the message as skipped.
    """
    try:
        projector_cls._handle(message)
        return True
    except ConfigurationError as exc:
        # ConfigurationError here means an unresolvable event type, such as a
        # deprecated event with no upcaster.
        logger.warning(
            "Skipping unresolvable message type `%s` at position %s: %s",
            message.metadata.headers.type
            if message.metadata and message.metadata.headers
            else "unknown",
            _position_label(message),
            exc,
        )
        return False
    except Exception as exc:
        # A skipped message leaves the projection wrong. `str()` of an exception
        # group names none of its members, and the traceback is the only record
        # of which member failed.
        logger.error(
            "Error processing message at position %s: %s",
            _position_label(message),
            describe_exception(exc),
            exc_info=exc,
        )
        return False


def _replay_projector(
    domain: "Domain",
    projector_cls: "type[BaseProjector]",
    stream_categories: list[str],
    batch_size: int,
) -> tuple[int, int]:
    """Replay every event in ``stream_categories`` through a projector.

    Events from all categories are dispatched in the order the store wrote
    them (``global_position``). A message that fails to dispatch is logged and
    counted as skipped. An error while reading events from the store is
    raised.

    Args:
        domain: The initialized domain instance.
        projector_cls: The projector class to dispatch events through.
        stream_categories: Stream categories to include.
        batch_size: Number of events to read per batch per category.

    Returns:
        Tuple of (events_dispatched, events_skipped).
    """
    logger.info(
        "Replaying categories %s through `%s`",
        stream_categories,
        projector_cls.__name__,
    )

    # A full rebuild replays every event in a category. `read_all` pages through
    # the whole category, so a category larger than the read cap is not silently
    # truncated. `batch_size` sets the page size, which bounds each round trip to
    # the store. The merge below collects every message into one list to sort by
    # `global_position`, so peak memory still grows with the event count of all
    # the categories.
    all_messages: list[Message] = []
    event_store = domain._require_event_store()
    for category in stream_categories:
        all_messages.extend(event_store.read_all(category, page_size=batch_size))

    all_messages.sort(key=_global_position)

    dispatched = 0
    skipped = 0

    for message in all_messages:
        if _dispatch_message(projector_cls, message):
            dispatched += 1
        else:
            skipped += 1

    logger.info(
        "Replayed %d events (%d skipped) from %s through `%s`",
        dispatched,
        skipped,
        stream_categories,
        projector_cls.__name__,
    )

    return dispatched, skipped
