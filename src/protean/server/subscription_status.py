"""Read subscription lag and recovery-tracking status without a running Engine."""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, NamedTuple
from uuid import uuid4

from protean.port.broker import BrokerCapabilities
from protean.port.event_store import row_data
from protean.server._redis import redis_client
from protean.server.subscription.config_resolver import ConfigResolver
from protean.server.subscription.event_store_subscription import (
    checkpoint_ahead_of_failed_stream,
    read_recovery_message,
    reconstruct_unresolved,
    write_recovery_checkpoint_record,
)
from protean.server.subscription.profiles import SubscriptionType
from protean.utils import ensure_utc_aware, fqn
from protean.utils.dlq import (
    exhausted_records,
    failed_positions_stream,
    recovery_checkpoint_stream,
    stream_dlq_streams,
)
from protean.utils.eventing import MessageType
from protean.utils.outbox import _outbox_provider_names

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.infra.broker import Broker
    from protean.infra.event_store import EventStore

logger = logging.getLogger(__name__)


@dataclass
class SubscriptionStatus:
    """A status snapshot of one subscription or outbox processor."""

    name: str
    """Key of the subscription in ``Engine._subscriptions``.

    A ``sequential_by`` process manager on a partitioning broker is the exception.
    The Engine keys its one subscription ``{pm_name}-partitioned``, and the status
    for each stream category is named ``{pm_name}-{category}``.
    """

    handler_name: str
    """Short class name, such as ``"OrderProjector"``."""

    subscription_type: str
    """One of ``"stream"``, ``"event_store"``, ``"broker"``, or ``"outbox"``."""

    stream_category: str
    """Stream the subscription reads, or ``"db → broker"`` for an outbox processor."""

    lag: int | None
    """Number of messages behind the stream head, or ``None`` when unavailable."""

    pending: int
    """Number of messages delivered and not yet acknowledged."""

    current_position: str | None
    """Last known processed position."""

    head_position: str | None
    """Current head of the stream."""

    status: str
    """One of ``"ok"``, ``"lagging"`` or ``"unknown"``."""

    consumer_count: int
    """Number of active consumers (stream subscriptions only)."""

    dlq_depth: int
    """Number of messages in the dead-letter queue."""

    last_updated: str | None = None
    """ISO timestamp of the last processed position (event-store subscriptions only)."""

    lag_seconds: float | None = None
    """Seconds behind the stream head, for event-store subscriptions only.

    ``0.0`` when caught up, the seconds since ``last_updated`` when lagging, and
    ``None`` when unknown.
    """

    position_stream: str | None = None
    """Durable checkpoint stream of an event-store subscription.

    The stream is named ``position-{subscriber_name}-{category}``.
    ``subscriber_name`` is the handler ``fqn`` for event handlers, projectors and
    process managers, and the dispatcher name for command handlers. The field is
    ``None`` for other subscription types and when the store was unreachable.
    ``protean recover --reset-beyond-head`` writes a fresh position to this stream.
    """

    recovery_checkpoint_stream: str | None = None
    """Durable recovery-checkpoint stream of an event-store subscription.

    The stream is named ``recovery-checkpoint-{subscriber_name}-{category}``, and
    the field is ``None`` for other subscription types. The name needs no store
    read, so it is set even on an unknown event-store status: an unconfigured
    store, or a failed read of the read position. ``protean recover`` then still
    scans the recovery streams. The stream holds the ``watermark`` and the
    ``unresolved`` snapshot of failed positions that the recovery pass rebuilds
    from on restart. ``protean recover --reset-beyond-head`` prunes stale entries
    from it.
    """

    failed_positions_stream: str | None = None
    """Durable failed-positions stream of an event-store subscription.

    The stream is named ``failed-{subscriber_name}-{category}``. The field is
    ``None`` for other subscription types, and is set even on an unknown
    event-store status, like ``recovery_checkpoint_stream``. The stream holds the
    ``Failed``, ``Resolved`` and ``Exhausted`` records that the recovery pass
    merges after the checkpoint watermark to rebuild the unresolved set.
    """

    def to_dict(self) -> dict[str, Any]:
        """Return the status fields as a plain dict."""
        return asdict(self)


def _infer_stream_category(handler_cls: type[Any]) -> str:
    """Return the stream category a registered handler reads.

    Raises:
        ValueError: If the handler has no stream category.
    """
    # Registration derives ``meta_.stream_category`` from ``part_of`` when the
    # handler names none. The resolver fills it in once a string ``part_of``
    # resolves. This function reads only ``meta_``.
    stream_category: str | None = handler_cls.meta_.stream_category
    if stream_category:
        return stream_category

    raise ValueError(
        f"Cannot infer stream category for handler '{handler_cls.__name__}'."
    )


def _collect_event_store_status(
    domain: Domain,
    name: str,
    handler_cls: type[Any],
    stream_category: str,
    *,
    subscriber_name: str | None = None,
) -> SubscriptionStatus:
    """Query the event store for a subscription's position and head."""
    subscriber_name = subscriber_name or fqn(handler_cls)
    position_stream = f"position-{subscriber_name}-{stream_category}"
    recovery_stream = recovery_checkpoint_stream(subscriber_name, stream_category)
    failed_stream = failed_positions_stream(subscriber_name, stream_category)

    try:
        with domain.domain_context():
            event_store = domain.event_store
            if event_store._adapter is None:
                return _event_store_unknown(
                    name,
                    handler_cls.__name__,
                    stream_category,
                    recovery_stream,
                    failed_stream,
                )

            last_msg = event_store._get_last_stream_message(position_stream)
            current_position = row_data(last_msg)["position"] if last_msg else -1
            last_updated = _extract_position_time(last_msg)

            head_position = event_store.category_head_position(stream_category)

            if head_position >= 0:
                lag = max(0, head_position - current_position)
            else:
                lag = None

            status = _classify_status(lag)

            lag_seconds = _lag_seconds(lag, last_updated, domain.clock.now())

            # When the failed stream cannot be read, the status reports a DLQ depth
            # of 0 and keeps its other fields.
            try:
                dlq_depth = len(exhausted_records(event_store, failed_stream))
            except Exception as exc:  # noqa: BLE001 - status probe: depth falls back to 0
                logger.debug("Could not read DLQ depth of %s: %r", failed_stream, exc)
                dlq_depth = 0

            return SubscriptionStatus(
                name=name,
                handler_name=handler_cls.__name__,
                subscription_type="event_store",
                stream_category=stream_category,
                lag=lag,
                pending=0,
                current_position=str(current_position),
                head_position=str(head_position),
                status=status,
                consumer_count=0,
                dlq_depth=dlq_depth,
                last_updated=last_updated,
                lag_seconds=lag_seconds,
                position_stream=position_stream,
                recovery_checkpoint_stream=recovery_stream,
                failed_positions_stream=failed_stream,
            )
    except Exception as exc:  # noqa: BLE001 - status probe: any fault means unknown
        logger.debug(
            "Error collecting event store subscription status for %s: %s",
            name,
            exc,
        )
        return _event_store_unknown(
            name,
            handler_cls.__name__,
            stream_category,
            recovery_stream,
            failed_stream,
        )


def _event_store_unknown(
    name: str,
    handler_name: str,
    stream_category: str,
    recovery_stream: str,
    failed_stream: str,
) -> SubscriptionStatus:
    """Return an ``unknown`` event-store status that keeps its recovery stream names.

    ``protean recover`` then still scans this subscription's recovery streams and
    does not skip it as untracked.
    """
    status = _unknown_status(name, handler_name, "event_store", stream_category)
    status.recovery_checkpoint_stream = recovery_stream
    status.failed_positions_stream = failed_stream
    return status


def _is_partitioned_category(domain: Domain, stream_category: str) -> bool:
    """Return whether events on ``stream_category`` are split into per-key streams.

    A category is partitioned only when some handler declares ``sequential_by`` on
    it and the default broker advertises ``STREAM_PARTITIONING``.
    ``SubscriptionFactory._is_partitioned_category`` applies the same rule. Under a
    non-partitioning broker, ``sequential_by`` has no effect and consumers stay on
    the base stream (ADR-0028 decision 8).
    """
    from protean.server.subscription.factory import (  # noqa: PLC0415
        broker_supports_partitioning,
    )

    if stream_category not in getattr(domain, "_partition_keys", {}):
        return False
    return broker_supports_partitioning(domain)


def _collect_partitioned_stream_status(
    broker: Broker,
    name: str,
    handler_cls: type[Any],
    stream_category: str,
    consumer_group: str,
    *,
    dlq_depth: int,
) -> SubscriptionStatus:
    """Return a partitioned category's status, summed across its per-key streams.

    Lag, pending and length add up across partitions. Consumers are counted once
    by name.
    """
    redis_conn: Any = redis_client(broker)
    if redis_conn is None:
        return _unknown_status(
            name,
            handler_cls.__name__,
            "stream",
            stream_category,
            dlq_depth=dlq_depth,
        )

    # The broker keeps a live index of a category's partition keys, so listing
    # them on every collection is cheap.
    try:
        keys = broker._partition_keys(stream_category)
    except Exception as exc:  # noqa: BLE001 - status probe: any fault means unknown
        logger.debug("Error listing partitions for %s: %s", stream_category, exc)
        return _unknown_status(
            name,
            handler_cls.__name__,
            "stream",
            stream_category,
            dlq_depth=dlq_depth,
        )

    if not keys:
        # Nothing has been published on this category, or the broker reaped every
        # drained partition. That is zero lag, not unknown lag. The DLQ can still
        # hold entries.
        return SubscriptionStatus(
            name=name,
            handler_name=handler_cls.__name__,
            subscription_type="stream",
            stream_category=stream_category,
            lag=0,
            pending=0,
            current_position=None,
            head_position="0",
            status="ok",
            consumer_count=0,
            dlq_depth=dlq_depth,
        )

    readings = [
        _read_partition(redis_conn, f"{stream_category}:{key}", consumer_group)
        for key in sorted(keys)
    ]
    known_lags = [reading.lag for reading in readings if reading.lag is not None]
    consumer_names: set[str] = set()
    for reading in readings:
        consumer_names |= reading.consumer_names
    total_pending = sum(reading.pending for reading in readings)

    lag = sum(known_lags) if known_lags else None
    return SubscriptionStatus(
        name=name,
        handler_name=handler_cls.__name__,
        subscription_type="stream",
        stream_category=stream_category,
        lag=lag,
        pending=total_pending,
        current_position=f"{len(keys)} partition(s)",
        head_position=str(sum(reading.length for reading in readings)),
        status=_classify_status(lag, total_pending),
        consumer_count=len(consumer_names),
        dlq_depth=dlq_depth,
    )


class _PartitionReading(NamedTuple):
    """What one partition stream of a partitioned category reports."""

    length: int
    pending: int
    lag: int | None
    consumer_names: set[str]


def _read_partition(
    redis_conn: Any, partition: str, consumer_group: str
) -> _PartitionReading:
    """Read one partition's length, the group's pending and lag, and its consumers.

    ``lag`` is ``None`` when it cannot be read. A partition whose groups cannot be
    read reports only its length.
    """
    length = 0
    try:
        length = redis_conn.xlen(partition)
    except Exception as exc:  # noqa: BLE001 - status probe: count length 0
        logger.debug("Could not read length of %s: %r", partition, exc)
    try:
        groups = redis_conn.xinfo_groups(partition)
    except Exception:  # A status probe logs and skips a partition it cannot read.
        logger.debug("Could not read groups of partition %s", partition, exc_info=True)
        return _PartitionReading(length, 0, None, set())
    pending, lag = _partition_group_reading(
        redis_conn, partition, consumer_group, groups
    )
    return _PartitionReading(
        length,
        pending,
        lag,
        _partition_consumer_names(redis_conn, partition, consumer_group),
    )


def _partition_group_reading(
    redis_conn: Any,
    partition: str,
    consumer_group: str,
    groups: list[Any],
) -> tuple[int, int | None]:
    """Return the consumer group's pending count and lag on one partition."""
    # The Redis adapter module imports redis, an optional extra, so it is
    # imported only once a Redis client is known to exist.
    from protean.adapters.broker.redis import get_field_value  # noqa: PLC0415

    for group in groups:
        if get_field_value(group, "name") != consumer_group:
            continue
        pending = get_field_value(group, "pending", convert_to_int=True) or 0
        # Finding the group does not make the lag known. A broker that reports
        # neither value would otherwise add 0 from every partition. The status
        # would then show a caught-up subscription whose lag was never read.
        native_lag = get_field_value(group, "lag", convert_to_int=True)
        if native_lag is not None:
            return pending, native_lag
        # Redis before 7.0 reports no native `lag`. A later Redis may report it
        # as nil. Count the entries after the group's last delivered entry, as the
        # non-partitioned path does and the subscription reference promises for
        # stream subscriptions. Otherwise a partitioned category on Redis 6
        # reports `unknown` where an identical unpartitioned one reports a number.
        last_delivered_id = get_field_value(group, "last-delivered-id")
        return pending, _count_remaining(redis_conn, partition, last_delivered_id)
    return 0, None


def _partition_consumer_names(
    redis_conn: Any, partition: str, consumer_group: str
) -> set[str]:
    # The Redis adapter module imports redis, an optional extra, so it is
    # imported only once a Redis client is known to exist.
    from protean.adapters.broker.redis import get_field_value  # noqa: PLC0415

    # Names identify a worker across partitions. Each partition has its own copy
    # of the consumer group, so `XINFO GROUPS` counts one worker once for every
    # partition it reads.
    try:
        consumers = redis_conn.xinfo_consumers(partition, consumer_group)
    except Exception as exc:  # noqa: BLE001 - status probe: count no consumers
        logger.debug("Could not read consumers of %s: %r", partition, exc)
        consumers = []
    names: set[str] = set()
    for consumer in consumers:
        consumer_name = get_field_value(consumer, "name")
        if consumer_name is not None:
            names.add(consumer_name)
    return names


def _collect_stream_status(
    domain: Domain,
    name: str,
    handler_cls: type[Any],
    stream_category: str,
    *,
    consumer_group_name: str | None = None,
) -> SubscriptionStatus:
    """Query Redis for consumer group info and stream length."""
    consumer_group = consumer_group_name or fqn(handler_cls)
    dlq_depth = 0

    try:
        with domain.domain_context():
            broker = domain.brokers.get("default")
            if broker is None:
                return _unknown_status(
                    name, handler_cls.__name__, "stream", stream_category
                )
            dlq_depth = _dlq_depth(broker, stream_dlq_streams(domain, stream_category))

            # A `sequential_by` category is published to `{category}:{key}`
            # streams, so the base stream stays empty and would report `unknown`,
            # the status of a stuck subscription. Read the partitions instead.
            if _is_partitioned_category(domain, stream_category):
                return _collect_partitioned_stream_status(
                    broker,
                    name,
                    handler_cls,
                    stream_category,
                    consumer_group,
                    dlq_depth=dlq_depth,
                )

            redis_conn: Any = redis_client(broker)
            if redis_conn is None:
                return _unknown_status(
                    name,
                    handler_cls.__name__,
                    "stream",
                    stream_category,
                    dlq_depth=dlq_depth,
                )

            return _redis_stream_status(
                redis_conn,
                name,
                handler_cls.__name__,
                "stream",
                stream_category,
                consumer_group,
                dlq_depth=dlq_depth,
            )
    except Exception as exc:  # noqa: BLE001 - status probe: any fault means unknown
        logger.debug(
            "Error collecting stream subscription status for %s: %s", name, exc
        )
        return _unknown_status(
            name,
            handler_cls.__name__,
            "stream",
            stream_category,
            dlq_depth=dlq_depth,
        )


class _GroupReading(NamedTuple):
    """What ``XINFO GROUPS`` reports for one consumer group on one stream."""

    pending: int = 0
    last_delivered_id: str | None = None
    lag: int | None = None
    consumer_count: int = 0


def _redis_stream_status(
    redis_conn: Any,
    name: str,
    handler_name: str,
    subscription_type: Literal["stream", "broker"],
    stream: str,
    consumer_group: str,
    *,
    dlq_depth: int,
) -> SubscriptionStatus:
    """Build a status from a Redis stream's length and consumer group."""
    stream_length = _stream_length(redis_conn, stream)
    group = _read_group(redis_conn, stream, consumer_group)

    lag = group.lag
    # Redis before 7.0 reports no native lag, and a later Redis can return a nil
    # lag.
    if lag is None:
        lag = _count_remaining(redis_conn, stream, group.last_delivered_id)

    return SubscriptionStatus(
        name=name,
        handler_name=handler_name,
        subscription_type=subscription_type,
        stream_category=stream,
        lag=lag,
        pending=group.pending,
        current_position=str(group.last_delivered_id)
        if group.last_delivered_id
        else None,
        head_position=str(stream_length),
        status=_classify_status(lag, group.pending),
        consumer_count=group.consumer_count,
        dlq_depth=dlq_depth,
    )


def _read_group(redis_conn: Any, stream: str, consumer_group: str) -> _GroupReading:
    """Read one consumer group's counters.

    A counter that cannot be read keeps its empty value. The counters read
    before a failure keep what they read.
    """
    # The Redis adapter module imports redis, an optional extra, so it is
    # imported only once a Redis client is known to exist.
    from protean.adapters.broker.redis import get_field_value  # noqa: PLC0415

    reading = _GroupReading()
    try:
        for g in redis_conn.xinfo_groups(stream):
            if get_field_value(g, "name") != consumer_group:
                continue
            # One field at a time, so a later field that fails to decode does
            # not throw away the ones already read.
            reading = reading._replace(
                pending=get_field_value(g, "pending", convert_to_int=True) or 0
            )
            reading = reading._replace(
                last_delivered_id=get_field_value(g, "last-delivered-id")
            )
            reading = reading._replace(
                lag=get_field_value(g, "lag", convert_to_int=True)
            )
            reading = reading._replace(
                consumer_count=get_field_value(g, "consumers", convert_to_int=True) or 0
            )
            break
    # A status probe logs the error and reports unknown lag.
    except Exception:
        logger.debug(
            "Could not read group %s on stream %s",
            consumer_group,
            stream,
            exc_info=True,
        )
    return reading


def _stream_length(redis_conn: Any, stream: str) -> int:
    try:
        length: int = redis_conn.xlen(stream)
        return length
    except Exception as exc:  # noqa: BLE001 - status probe: show length 0
        logger.debug("Could not read length of %s: %r", stream, exc)
        return 0


def _count_remaining(
    redis_conn: Any, stream: str, last_delivered_id: str | None
) -> int | None:
    if last_delivered_id is None:
        return None
    try:
        remaining = redis_conn.xrange(stream, min=f"({last_delivered_id}")
    except Exception as exc:  # noqa: BLE001 - status probe: lag stays unknown
        logger.debug("Could not count lag of %s: %r", stream, exc)
        # A fallback to `pending` would give lag 0 when nothing is pending. That
        # classifies as "ok" and reports a subscription whose lag could not be
        # read as healthy.
        return None
    return len(remaining)


def _dlq_depth(broker: Broker, dlq_streams: list[str]) -> int:
    """Return the number of entries in ``dlq_streams`` on ``broker``.

    A stream that cannot be read counts as 0, and so does every stream on a broker
    without ``DEAD_LETTER_QUEUE``.
    """
    # ``Broker.dlq_depth`` logs a warning when the capability is missing, and
    # monitoring collects the status every few seconds.
    if BrokerCapabilities.DEAD_LETTER_QUEUE not in broker.capabilities:
        return 0
    depth = 0
    for dlq_stream in dlq_streams:
        try:
            depth += broker.dlq_depth(dlq_stream)
        except Exception as exc:  # noqa: BLE001 - status probe: count it as 0
            logger.debug("Could not read depth of %s: %r", dlq_stream, exc)
    return depth


def _group_counts(broker: Broker, consumer_group: str) -> tuple[int, int]:
    """Return ``(pending, consumer_count)`` for ``consumer_group``.

    A count the broker does not report, or reports as ``None``, is 0.
    """
    info = broker._consumer_groups().get(consumer_group)
    if info is None:
        return 0, 0
    # A third-party adapter may leave out a key ``ConsumerGroupInfo`` requires.
    return info.get("pending") or 0, info.get("consumer_count") or 0


def _collect_broker_status(
    domain: Domain,
    name: str,
    handler_cls: type[Any],
    stream_name: str,
    broker_name: str,
) -> SubscriptionStatus:
    """Query the broker for consumer group info on an external subscriber stream."""
    consumer_group = fqn(handler_cls)
    dlq_depth = 0

    try:
        with domain.domain_context():
            base_broker = domain.brokers.get(broker_name)
            if not base_broker:
                return _unknown_status(
                    name, handler_cls.__name__, "broker", stream_name
                )

            # A subscriber has no backfill lane, so it has one DLQ stream.
            dlq_depth = _dlq_depth(base_broker, [f"{stream_name}:dlq"])

            redis_conn: Any = redis_client(base_broker)
            if redis_conn is not None:
                return _redis_stream_status(
                    redis_conn,
                    name,
                    handler_cls.__name__,
                    "broker",
                    stream_name,
                    consumer_group,
                    dlq_depth=dlq_depth,
                )

            pending, consumer_count = _group_counts(base_broker, consumer_group)
            status = "ok" if pending == 0 else "lagging"

            return SubscriptionStatus(
                name=name,
                handler_name=handler_cls.__name__,
                subscription_type="broker",
                stream_category=stream_name,
                lag=pending,
                pending=pending,
                current_position=None,
                head_position=None,
                status=status,
                consumer_count=consumer_count,
                dlq_depth=dlq_depth,
            )
    except Exception as exc:  # noqa: BLE001 - status probe: any fault means unknown
        logger.debug(
            "Error collecting broker subscription status for %s: %s", name, exc
        )
        return _unknown_status(
            name, handler_cls.__name__, "broker", stream_name, dlq_depth=dlq_depth
        )


def _outbox_processor_names(
    domain: Domain,
) -> list[tuple[str, str, str, str | None]]:
    """Return the Engine's outbox processors as ``(name, provider, label, broker)``.

    The list matches the processors ``Engine._wire_components`` starts. Each
    provider from ``_outbox_provider_names`` gets one processor for the primary
    broker. It also gets one for each broker in ``outbox.external_brokers``, named
    with an ``-external`` suffix.

    ``broker`` is the broker whose rows the processor claims. It is ``None`` when
    no external brokers are configured. The processor then claims every row, so
    the caller must not filter by broker.
    """
    outbox_config = domain.config.get("outbox", {})
    primary_broker = outbox_config.get("broker", "default")
    external_brokers: list[str] = outbox_config.get("external_brokers", []) or []

    providers = _outbox_provider_names(domain)

    # Same rule as ``OutboxProcessor._filter_by_broker``. With a single
    # processor, filtering would drop legacy rows that hold NULL in
    # ``target_broker``: ``_coerce_target_broker`` fills those in on read, in
    # Python, which a SQL predicate never sees.
    filter_by_broker = bool(external_brokers)

    names: list[tuple[str, str, str, str | None]] = [
        (
            f"outbox-processor-{provider_name}-to-{primary_broker}",
            provider_name,
            f"{provider_name} \u2192 {primary_broker}",
            primary_broker if filter_by_broker else None,
        )
        for provider_name in providers
    ]
    names.extend(
        (
            f"outbox-processor-{provider_name}-to-{broker_name}-external",
            provider_name,
            f"{provider_name} \u2192 {broker_name} (external)",
            broker_name,
        )
        for broker_name in external_brokers
        for provider_name in providers
    )
    return names


def _collect_outbox_statuses(domain: Domain) -> list[SubscriptionStatus]:
    """Collect outbox processor statuses, one per processor the Engine runs."""
    statuses: list[SubscriptionStatus] = []

    if not domain.has_outbox:
        return statuses

    for (
        name,
        database_provider_name,
        stream_label,
        target_broker,
    ) in _outbox_processor_names(domain):
        try:
            with domain.domain_context():
                outbox_repo = domain._get_outbox_repo(database_provider_name)
                counts = outbox_repo.count_by_status(target_broker)

                pending_count = counts.get("pending", 0)
                processing_count = counts.get("processing", 0)
                failed_count = counts.get("failed", 0)
                abandoned_count = counts.get("abandoned", 0)

                lag = pending_count + processing_count
                status = _classify_status(lag)

                statuses.append(
                    SubscriptionStatus(
                        name=name,
                        handler_name="OutboxProcessor",
                        subscription_type="outbox",
                        stream_category=stream_label,
                        lag=lag,
                        pending=pending_count,
                        current_position=None,
                        head_position=None,
                        status=status,
                        consumer_count=0,
                        dlq_depth=failed_count + abandoned_count,
                    )
                )
        except Exception as exc:  # noqa: BLE001 - status probe: one failure must not stop the others
            logger.debug(
                "Error collecting outbox processor status for %s: %s", name, exc
            )
            statuses.append(
                _unknown_status(name, "OutboxProcessor", "outbox", stream_label)
            )

    return statuses


def collect_subscription_statuses(domain: Domain) -> list[SubscriptionStatus]:
    """Collect status for the subscriptions the domain's Engine would run.

    The Engine does not need to be running. ``domain`` must be initialised.

    Returns:
        One :class:`SubscriptionStatus` for each event handler, broker subscriber
        and outbox processor, and one for each stream category of each command
        handler group, projector and process manager. A ``sequential_by``
        process manager on a partitioning broker still gets one status per
        category, though the Engine runs one subscription for it.
    """
    config_resolver = ConfigResolver(domain)

    return [
        *_collect_event_handler_statuses(domain, config_resolver),
        *_collect_command_handler_statuses(domain, config_resolver),
        *_collect_category_statuses(
            domain, config_resolver, domain.registry.projectors
        ),
        *_collect_category_statuses(
            domain, config_resolver, domain.registry.process_managers
        ),
        *_collect_subscriber_statuses(domain),
        *_collect_outbox_statuses(domain),
    ]


def _collect_handler_status(
    domain: Domain,
    config_resolver: ConfigResolver,
    name: str,
    handler_cls: type[Any],
    stream_category: str,
) -> SubscriptionStatus:
    config = config_resolver.resolve(handler_cls, stream_category=stream_category)
    if config.subscription_type == SubscriptionType.EVENT_STORE:
        return _collect_event_store_status(domain, name, handler_cls, stream_category)
    return _collect_stream_status(domain, name, handler_cls, stream_category)


def _collect_event_handler_statuses(
    domain: Domain, config_resolver: ConfigResolver
) -> list[SubscriptionStatus]:
    """Collect one status per event handler whose stream category is known."""
    statuses: list[SubscriptionStatus] = []
    for handler_name, record in domain.registry.event_handlers.items():
        handler_cls = record.cls
        try:
            stream_category = _infer_stream_category(handler_cls)
        except ValueError:
            logger.debug(
                "Leaving %s out of the subscription status", handler_name, exc_info=True
            )
            continue
        statuses.append(
            _collect_handler_status(
                domain, config_resolver, handler_name, handler_cls, stream_category
            )
        )
    return statuses


def _collect_command_handler_statuses(
    domain: Domain, config_resolver: ConfigResolver
) -> list[SubscriptionStatus]:
    """Collect one status per stream category that has command handlers."""
    handlers_by_stream: dict[str, list[tuple[str, type[Any]]]] = defaultdict(list)
    for handler_name, record in domain.registry.command_handlers.items():
        handler_cls = record.cls
        try:
            stream_category = _infer_stream_category(handler_cls)
        except ValueError:
            logger.debug(
                "Leaving %s out of the subscription status", handler_name, exc_info=True
            )
            continue
        handlers_by_stream[stream_category].append((handler_name, handler_cls))

    statuses: list[SubscriptionStatus] = []
    for stream_category, handlers in handlers_by_stream.items():
        _, first_handler_cls = handlers[0]
        display_name = f"commands:{stream_category}"

        # The Engine's CommandDispatcher sets __module__ and __qualname__
        # so that fqn() returns "protean.server.engine.Commands:{stream}"
        dispatcher_fqn = f"protean.server.engine.Commands:{stream_category}"

        config = config_resolver.resolve(
            first_handler_cls, stream_category=stream_category
        )
        if config.subscription_type == SubscriptionType.EVENT_STORE:
            statuses.append(
                _collect_event_store_status(
                    domain,
                    display_name,
                    first_handler_cls,
                    stream_category,
                    subscriber_name=dispatcher_fqn,
                )
            )
        else:
            statuses.append(
                _collect_stream_status(
                    domain,
                    display_name,
                    first_handler_cls,
                    stream_category,
                    consumer_group_name=dispatcher_fqn,
                )
            )
    return statuses


def _collect_category_statuses(
    domain: Domain, config_resolver: ConfigResolver, records: Mapping[str, Any]
) -> list[SubscriptionStatus]:
    """Collect one status per stream category of each projector or process manager."""
    return [
        _collect_handler_status(
            domain,
            config_resolver,
            f"{element_name}-{stream_category}",
            record.cls,
            stream_category,
        )
        for element_name, record in records.items()
        for stream_category in record.cls.meta_.stream_categories
    ]


def _collect_subscriber_statuses(domain: Domain) -> list[SubscriptionStatus]:
    statuses: list[SubscriptionStatus] = []
    for subscriber_name, record in domain.registry.subscribers.items():
        subscriber_cls = record.cls
        broker_name = subscriber_cls.meta_.broker
        stream = subscriber_cls.meta_.stream
        statuses.append(
            _collect_broker_status(
                domain, subscriber_name, subscriber_cls, stream, broker_name
            )
        )
    return statuses


def reset_checkpoint_to_head(domain: Domain, status: SubscriptionStatus) -> int:
    """Move an event-store subscription's checkpoint back to its stream head.

    Writes a ``Read`` position record to ``status.position_stream`` holding
    ``status.head_position``, the head read when ``status`` was collected. The
    head is not read again, so for a status flagged beyond head the checkpoint
    only moves back. When the stream is empty the head is ``-1``, and the
    subscription starts again from the beginning of the stream.

    Args:
        domain: The domain whose event store holds the checkpoint.
        status: The event-store subscription to reset, flagged beyond head.

    Returns:
        The head position written to the checkpoint stream.

    Raises:
        ValueError: If ``status`` is not an event-store subscription, has no known
            checkpoint stream or head position, or the domain has no event store.
    """
    if status.subscription_type != "event_store":
        raise ValueError(
            f"Cannot reset checkpoint for {status.name!r}: not an event-store "
            f"subscription."
        )
    if not status.position_stream:
        raise ValueError(
            f"Cannot reset checkpoint for {status.name!r}: no checkpoint stream "
            f"is known for it."
        )
    # The beyond-head check parses head_position, so a status it flags has a
    # numeric head. This guard covers a status built directly.
    if status.head_position is None:
        raise ValueError(
            f"Cannot reset checkpoint for {status.name!r}: its stream head is unknown."
        )
    try:
        head = int(status.head_position)
    except ValueError as exc:
        raise ValueError(
            f"Cannot reset checkpoint for {status.name!r}: its stream head "
            f"{status.head_position!r} is not a number."
        ) from exc

    with domain.domain_context():
        event_store = domain.event_store
        if event_store._adapter is None:
            raise ValueError(
                f"Cannot reset checkpoint for {status.name!r}: the domain has no "
                f"event store configured."
            )

        event_store._write_message(
            status.position_stream,
            "Read",
            {"position": head},
            metadata={
                "headers": {
                    "id": str(uuid4()),
                    "type": "Read",
                    "time": domain.clock.now().isoformat(),
                    "stream": status.position_stream,
                },
                "domain": {
                    "kind": MessageType.READ_POSITION.value,
                    "origin_stream": status.stream_category,
                },
            },
        )
    return head


@dataclass
class RecoveryCheckpointStatus:
    """A recovery-tracking finding for one event-store subscription.

    An event-store subscription keeps the failed positions it still has to retry
    in its recovery-checkpoint and failed-positions streams. A restore can leave
    that set naming positions whose message the restored store no longer holds.
    The subscription then retries those positions on every pass and never
    resolves them. :func:`reset_recovery_checkpoint` drops them from a ``"stale"``
    finding.
    """

    name: str
    """Subscription key, the same as ``SubscriptionStatus.name``."""

    handler_name: str
    """Short class name, such as ``"OrderProjector"``."""

    stream_category: str
    """The category stream the failed positions belong to."""

    recovery_checkpoint_stream: str
    """The durable recovery-checkpoint stream the reset rewrites."""

    head_position: int
    """Category stream head at collection time, reported as context only.

    The check re-reads each position to decide staleness, and compares no position
    to this head.
    """

    verdict: str
    """``"stale"`` when the subscription tracks a position whose message is gone.

    ``"unknown"`` when its recovery streams could not be read, so the subscription
    could not be verified.
    """

    stale_positions: list[int]
    """The ``unresolved`` ``global_position`` values whose message the restored
    store no longer holds, sorted ascending. Empty for an ``"unknown"`` finding."""

    unresolved: dict[int, dict[str, Any]] = field(repr=False, compare=False)
    """Full rebuilt unresolved set, mapping ``global_position`` to its info.

    The reset rewrites the checkpoint from it without a second store read. It is
    not part of the reported payload.
    """

    watermark: int = field(repr=False, compare=False)
    """Failed-stream position the rebuild read up to.

    The reset writes it back, so the next restart's rebuild resumes past the
    records already read. It is not part of the reported payload.
    """


def _collect_one_recovery_checkpoint(
    domain: Domain, status: SubscriptionStatus
) -> RecoveryCheckpointStatus | None:
    """Find the recovery-tracking entries a restore left pointing at a missing message.

    ``status`` need not carry a head position. When it has none, the head is
    read from the store.

    Returns:
        A ``"stale"`` finding when at least one tracked position's message is
        missing, even if another position could not be re-read. An
        ``"unknown"`` finding when the store or the recovery streams could not
        be read, when the recovery checkpoint is ahead of its failed stream, or
        when no position was confirmed stale and a re-read failed.
        ``None`` when the subscription is not an event-store one, has no
        recovery-tracking streams, or every tracked message is still present.
    """
    if status.subscription_type != "event_store":
        return None
    if not status.recovery_checkpoint_stream or not status.failed_positions_stream:
        return None

    # The head is context only. The function reuses the head that the
    # read-position collection read. It reads the store only when that collection
    # failed and recorded no head, so a domain with many subscriptions on a large
    # category pays one head read per subscription, not two.
    parsed_head = _parse_position(status.head_position)
    head = parsed_head if parsed_head is not None else -1
    try:
        with domain.domain_context():
            event_store = domain.event_store
            if event_store._adapter is None:
                return _recovery_unknown(status, head)
            # When the read-position checkpoint could not be read, ``status`` has
            # no head. The function reads the head here, so the recovery check
            # still runs.
            if parsed_head is None:
                head = _read_recovery_head(event_store, status, head)
            if _recovery_checkpoint_ahead(
                event_store,
                status.name,
                status.recovery_checkpoint_stream,
                status.failed_positions_stream,
            ):
                return _recovery_unknown(status, head)
            unresolved, _watermark, _read = reconstruct_unresolved(
                event_store,
                status.recovery_checkpoint_stream,
                status.failed_positions_stream,
            )
            stale_positions, any_unverified = _find_stale_positions(
                event_store, status, unresolved
            )
    except Exception as exc:  # noqa: BLE001 - report any failure as unverified
        # The rebuild or a store-wide failure raises on a store error, or on a
        # corrupt checkpoint record from a partial restore. A clean verdict would
        # hide the fault the scan looks for, so the function reports the
        # subscription as unverified.
        logger.warning(
            "Could not verify recovery tracking for %s (stream %s): %s",
            status.name,
            status.recovery_checkpoint_stream,
            exc,
        )
        return _recovery_unknown(status, head)

    # Confirmed stale entries are reported (and reset) even when a sibling could
    # not be re-read. Only when nothing was confirmed stale does a read error make
    # the whole subscription unverified.
    if not stale_positions:
        return _recovery_unknown(status, head) if any_unverified else None

    return RecoveryCheckpointStatus(
        name=status.name,
        handler_name=status.handler_name,
        stream_category=status.stream_category,
        recovery_checkpoint_stream=status.recovery_checkpoint_stream,
        head_position=head,
        verdict="stale",
        stale_positions=stale_positions,
        unresolved=unresolved,
        watermark=_watermark,
    )


def _read_recovery_head(
    event_store: EventStore, status: SubscriptionStatus, head: int
) -> int:
    try:
        position: int = event_store.category_head_position(status.stream_category)
        return position
    except Exception as exc:  # noqa: BLE001 - a head-read failure must not block the scan
        logger.debug("Could not read stream head for %s: %s", status.name, exc)
        return head


def _recovery_checkpoint_ahead(
    event_store: EventStore, name: str, checkpoint_stream: str, failed_stream: str
) -> bool:
    """Return whether the recovery checkpoint is ahead of its failed stream.

    Logs a warning when it is.
    """
    if not checkpoint_ahead_of_failed_stream(
        event_store, checkpoint_stream, failed_stream
    ):
        return False
    # A restore left the recovery checkpoint ahead of the failed stream it
    # references. The checkpoint was captured after that stream. After such a
    # truncation the failed stream reuses per-stream positions. The snapshot
    # records only the unresolved positions. A re-read of the surviving records
    # could bring back a resolved position or miss one appended after the
    # restore, so the function cannot rebuild the tracked set reliably and reports
    # it as unverifiable. ``reset_recovery_checkpoint`` refuses any finding that is
    # not stale.
    logger.warning(
        "Recovery checkpoint for %s is ahead of its failed-positions "
        "stream; a restore left it inconsistent, so its recovery "
        "tracking cannot be verified.",
        name,
    )
    return True


def _find_stale_positions(
    event_store: EventStore, status: SubscriptionStatus, unresolved: Mapping[int, Any]
) -> tuple[list[int], bool]:
    """Return the sorted stale positions, and whether any re-read failed."""
    stale_positions: list[int] = []
    any_unverified = False
    # A position is stale when the recovery pass's own re-read finds nothing. A
    # removed specific stream can have a position below the category head, because
    # another aggregate has a later event. A comparison with the head alone would
    # miss it. The loop re-reads each position on its own, so a read error on one
    # position, such as a corrupt message, keeps the stale entries already
    # confirmed. In a comprehension, the first error would stop the whole scan.
    for pos, info in unresolved.items():
        try:
            found = read_recovery_message(
                event_store, status.stream_category, pos, info
            )
        except Exception as exc:  # noqa: BLE001 - one bad position must not discard the rest
            logger.warning(
                "Could not re-read recovery position %s for %s: %s",
                pos,
                status.name,
                exc,
            )
            any_unverified = True
            continue
        if not found:
            stale_positions.append(pos)
    stale_positions.sort()
    return stale_positions, any_unverified


def _recovery_unknown(
    status: SubscriptionStatus, head: int
) -> RecoveryCheckpointStatus:
    """Return an ``unknown`` finding for a subscription with unreadable tracking.

    ``head`` is the best head the caller knows. That is a fresh read when one
    succeeded, else the read-position collection's head, else ``-1``. The finding
    reports ``head`` as context, and the verdict ignores it.
    """
    return RecoveryCheckpointStatus(
        name=status.name,
        handler_name=status.handler_name,
        stream_category=status.stream_category,
        recovery_checkpoint_stream=status.recovery_checkpoint_stream or "",
        head_position=head,
        verdict="unknown",
        stale_positions=[],
        unresolved={},
        watermark=0,
    )


def collect_recovery_checkpoint_statuses(
    domain: Domain, statuses: list[SubscriptionStatus]
) -> list[RecoveryCheckpointStatus]:
    """Return the recovery-tracking findings for the given subscriptions.

    The list holds one :class:`RecoveryCheckpointStatus` for each event-store
    subscription with a ``"stale"`` or ``"unknown"`` verdict. A subscription that
    verifies clean gets no finding. It writes nothing to the recovery-tracking
    streams.
    """
    findings: list[RecoveryCheckpointStatus] = []
    for status in statuses:
        finding = _collect_one_recovery_checkpoint(domain, status)
        if finding is not None:
            findings.append(finding)
    return findings


def _parse_position(position: str | None) -> int | None:
    """Return a stored position as an int, or ``None`` when it is not a number.

    A restored or foreign store can hold a missing or non-numeric position.
    """
    if position is None:
        return None
    try:
        return int(position)
    except (TypeError, ValueError):
        return None


def reset_recovery_checkpoint(
    domain: Domain, finding: RecoveryCheckpointStatus
) -> list[int]:
    """Remove the stale positions from a subscription's recovery checkpoint.

    Writes one ``Checkpoint`` record to ``finding.recovery_checkpoint_stream``.
    The record holds the finding's unresolved set without
    ``finding.stale_positions``, and ``finding.watermark``. Every other tracked position is kept.
    After a restart, the subscription does not add the dropped positions back.

    Args:
        domain: The domain whose event store holds the recovery checkpoint.
        finding: A ``"stale"`` recovery finding, from
            :func:`collect_recovery_checkpoint_statuses`.

    Returns:
        The positions removed (``finding.stale_positions``).

    Raises:
        ValueError: If ``finding`` is not a ``"stale"`` finding, or the domain
            has no event store.
    """
    if finding.verdict != "stale":
        # An "unknown" finding could not be rebuilt, so its `unresolved` is empty.
        # Writing it would replace the subscription's real snapshot with an empty
        # one.
        raise ValueError(
            f"Cannot reset recovery checkpoint for {finding.name!r}: its verdict "
            f"is {finding.verdict!r}, not 'stale'."
        )

    stale = set(finding.stale_positions)
    pruned = {pos: info for pos, info in finding.unresolved.items() if pos not in stale}

    with domain.domain_context():
        event_store = domain.event_store
        if event_store._adapter is None:
            raise ValueError(
                f"Cannot reset recovery checkpoint for {finding.name!r}: the "
                f"domain has no event store configured."
            )

        # The watermark sits past the failed-stream records the reconstruction
        # already read, so the rebuild on restart does not read the record that
        # names a stale position again and add it back.
        write_recovery_checkpoint_record(
            event_store,
            finding.recovery_checkpoint_stream,
            finding.stream_category,
            domain.clock.now().isoformat(),
            finding.watermark,
            pruned,
        )
    return finding.stale_positions


def _as_dict(value: object) -> dict[str, Any] | None:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            return None
    return value if isinstance(value, dict) else None


def _extract_position_time(last_msg: Mapping[str, Any] | None) -> str | None:
    """Return the ISO timestamp of a stored position write, or ``None`` if absent.

    ``write_position`` stamps ``metadata.headers.time``. Some stores also expose
    a top-level ``time``. Some adapters return the value as a ``datetime``, and the
    function converts it to ISO format.
    """
    if not last_msg:
        return None
    raw = last_msg.get("time")
    if not raw:
        metadata = _as_dict(last_msg.get("metadata"))
        headers = _as_dict(metadata.get("headers")) if metadata else None
        raw = headers.get("time") if headers else None
    if isinstance(raw, datetime):
        return raw.isoformat()
    return raw if isinstance(raw, str) else None


def _parse_time(iso_value: str | None) -> datetime | None:
    if not iso_value:
        return None
    try:
        # ``fromisoformat`` accepts a trailing ``Z`` on Python 3.11+.
        parsed = datetime.fromisoformat(iso_value)
    except (ValueError, TypeError):
        return None
    return ensure_utc_aware(parsed)


def _lag_seconds(
    lag: int | None, last_updated: str | None, now: datetime
) -> float | None:
    """Return how many seconds a subscription is behind head.

    It uses the same rule as projection staleness. ``None`` lag gives ``None``,
    and a caught-up subscription (``lag == 0``) gives ``0.0``. Otherwise the
    result is the wall-clock time since ``last_updated``, clamped to ``0.0`` for
    clock skew. A missing or unparseable ``last_updated`` gives ``None``.
    """
    if lag is None:
        return None
    if lag == 0:
        return 0.0
    parsed = _parse_time(last_updated)
    if parsed is None:
        return None
    return max(0.0, (now - parsed).total_seconds())


def _classify_status(lag: int | None, pending: int = 0) -> str:
    if lag is None:
        return "unknown"
    if lag == 0 and pending == 0:
        return "ok"
    return "lagging"


def _unknown_status(
    name: str,
    handler_name: str,
    subscription_type: str,
    stream_category: str,
    *,
    dlq_depth: int = 0,
) -> SubscriptionStatus:
    return SubscriptionStatus(
        name=name,
        handler_name=handler_name,
        subscription_type=subscription_type,
        stream_category=stream_category,
        lag=None,
        pending=0,
        current_position=None,
        head_position=None,
        status="unknown",
        consumer_count=0,
        dlq_depth=dlq_depth,
    )
