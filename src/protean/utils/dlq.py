"""Find each subscription and its DLQ streams from the domain registry.

Discovery reads the registry and needs no Redis keyspace scan. It finds the
subscriptions the same way the Engine creates them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from protean.utils import DomainObjects, fqn
from protean.utils.outbox import backfill_suffix_from_config

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.infra.event_store import EventStore
    from protean.utils.eventing import Message


@dataclass
class SubscriptionInfo:
    """One handler subscription and its DLQ streams."""

    handler_name: str
    handler_fqn: str
    stream_category: str
    dlq_stream: str
    backfill_dlq_stream: str | None
    # The config name of the broker that holds the DLQ streams. Only a subscriber can
    # name a broker other than ``default``.
    broker_name: str
    is_broker: bool = False
    is_command_handler: bool = False
    is_projector: bool = False
    is_process_manager: bool = False

    @property
    def dlq_streams(self) -> list[str]:
        """The DLQ stream, then the backfill DLQ stream when there is one."""
        return _in_lane_order(self.dlq_stream, self.backfill_dlq_stream)

    @property
    def subscription_fqn(self) -> str:
        """The fqn of the subscription that owns the failed-positions stream.

        The engine puts every command handler on a stream category into one
        ``CommandDispatcher`` subscription, so a command handler gets the fqn of the
        dispatcher. Event handlers, projectors and process managers own their
        subscription and get their own fqn. The CLI uses the value both to find the
        stream and to name the subscription in its output.
        """
        if self.is_command_handler:
            return command_dispatcher_fqn(self.stream_category)
        return self.handler_fqn


# The CommandDispatcher holds the handlers of a command stream. The engine builds the
# name of the dispatcher from this module and the two helpers below. The subscription
# then writes to the stream name the CLI reads.
COMMAND_DISPATCHER_MODULE = "protean.server.engine"


def command_dispatcher_name(stream_category: str) -> str:
    """Return the short name of the CommandDispatcher for a command stream category."""
    return f"Commands:{stream_category}"


def command_dispatcher_fqn(stream_category: str) -> str:
    """Return the fully qualified name of the CommandDispatcher of a stream category."""
    return f"{COMMAND_DISPATCHER_MODULE}.{command_dispatcher_name(stream_category)}"


def failed_positions_stream(handler_fqn: str, stream_category: str) -> str:
    """Return the name of the failed-positions stream of a subscription.

    The ``EventStoreSubscription`` writes its ``Failed`` and ``Exhausted`` records to
    this stream. The subscription and the CLI both call this function to get the
    stream name.
    """
    return f"failed-{handler_fqn}-{stream_category}"


def exhausted_records(
    event_store: EventStore, failed_stream: str
) -> dict[int, Message]:
    """Return each position whose latest record in *failed_stream* is ``Exhausted``.

    The function reads the whole stream. The last record for a position sets its
    status. A position later resolved, purged or failed again is left out. Records
    without a ``position`` or a header type are skipped. The dict maps each global
    position to its ``Exhausted`` record. A missing or empty stream gives an empty
    dict.
    """
    # ``event_store_subscription`` imports this module at load time, so a module-level
    # import would be circular.
    from protean.server.subscription.event_store_subscription import (  # noqa: PLC0415
        FailedPositionStatus,
    )

    latest: dict[int, tuple[str, Message]] = {}
    for message in event_store.read_all(failed_stream):
        position = message.data.get("position")
        headers = message.metadata.headers if message.metadata else None
        status = headers.type if headers else None
        if position is None or status is None:
            continue
        latest[position] = (status, message)

    return {
        position: message
        for position, (status, message) in latest.items()
        if status == FailedPositionStatus.EXHAUSTED.value
    }


def recovery_checkpoint_stream(subscriber_name: str, stream_category: str) -> str:
    """Return the name of the recovery-checkpoint stream of a subscription.

    The ``EventStoreSubscription`` writes its recovery checkpoint to this stream. The
    checkpoint is the ``watermark`` and ``unresolved`` snapshot that the recovery
    pass rebuilds from on restart. The subscription and the CLI both call this
    function to get the stream name.
    """
    return f"recovery-checkpoint-{subscriber_name}-{stream_category}"


def _infer_stream_category(handler_cls: type) -> str | None:
    """Return the stream category of a handler class, or None.

    The order matches ``Engine._infer_stream_category``.
    """
    meta = getattr(handler_cls, "meta_", None)
    if meta is None:
        return None

    stream_category: str | None = getattr(meta, "stream_category", None)
    if stream_category:
        return stream_category

    part_of = getattr(meta, "part_of", None)
    if part_of:
        aggregate_meta = getattr(part_of, "meta_", None)
        if aggregate_meta:
            return getattr(aggregate_meta, "stream_category", None)

    return None


def _is_partitioned_process_manager(domain: Domain, pm_cls: type) -> bool:
    """Return whether the engine gives the process manager one partitioned subscription.

    The check matches ``Engine._is_partitioned_process_manager``. A ``sequential_by``
    process manager gets a single ``PartitionedStreamSubscription`` across its
    categories only when the default broker advertises ``STREAM_PARTITIONING``
    (ADR-0028 decision 8). That subscription reads from the broker and writes no
    failed-positions stream. Its one DLQ stream belongs to its primary category only.
    Discovery returns per-category pairs. Neither shape fits them, so discovery
    leaves such a process manager out.
    """
    from protean.server.subscription.factory import (  # noqa: PLC0415
        broker_supports_partitioning,
    )

    meta = getattr(pm_cls, "meta_", None)
    if not getattr(meta, "sequential_by", None):
        return False
    if not getattr(meta, "stream_categories", None):
        return False
    return broker_supports_partitioning(domain)


def stream_dlq_streams(domain: Domain, stream_category: str) -> list[str]:
    """Return the DLQ streams of a handler subscription on ``stream_category``.

    The backfill DLQ stream follows the primary one when priority lanes are on.
    """
    return _in_lane_order(
        f"{stream_category}:dlq", _backfill_dlq_stream(domain, stream_category)
    )


def _in_lane_order(dlq_stream: str, backfill_dlq_stream: str | None) -> list[str]:
    return [dlq_stream, backfill_dlq_stream] if backfill_dlq_stream else [dlq_stream]


def _backfill_dlq_stream(domain: Domain, stream_category: str) -> str | None:
    lanes_config = domain.config.get("server", {}).get("priority_lanes", {})
    if not lanes_config.get("enabled", False):
        return None
    return f"{stream_category}:{backfill_suffix_from_config(domain.config)}:dlq"


def discover_subscriptions(domain: Domain) -> list[SubscriptionInfo]:
    """Return each subscription of the domain with its stream category and DLQ streams.

    The function covers event handlers, command handlers, projectors, process
    managers, and subscribers with an external stream. Each pair of handler and
    stream appears once.
    """
    candidates = [
        _event_store_subscription_info(domain, target)
        for target in _single_category_targets(domain) + _multi_category_targets(domain)
    ]
    candidates += _broker_subscription_infos(domain)

    seen_streams: dict[str, SubscriptionInfo] = {}
    for info in candidates:
        seen_streams.setdefault(f"{info.handler_fqn}:{info.stream_category}", info)
    return list(seen_streams.values())


# A handler that the engine subscribes to one stream category, paired with the
# ``SubscriptionInfo`` flags that mark its kind.
_SubscriptionTarget = tuple[type, str, dict[str, bool]]


def _registered_classes(domain: Domain, element_type: DomainObjects) -> list[type]:
    """Return the classes registered in *domain* as *element_type*."""
    return [
        record.cls
        for record in domain.registry._elements.get(element_type.value, {}).values()
    ]


def _declared_stream_categories(handler_cls: type) -> list[str]:
    """Return the ``meta_.stream_categories`` of *handler_cls*, or an empty list."""
    return getattr(getattr(handler_cls, "meta_", None), "stream_categories", None) or []


def _single_category_targets(domain: Domain) -> list[_SubscriptionTarget]:
    """Return each event handler and command handler with its stream category."""
    targets: list[_SubscriptionTarget] = []
    for element_type, flags in (
        (DomainObjects.EVENT_HANDLER, {}),
        (DomainObjects.COMMAND_HANDLER, {"is_command_handler": True}),
    ):
        for handler_cls in _registered_classes(domain, element_type):
            stream_cat = _infer_stream_category(handler_cls)
            if stream_cat:
                targets.append((handler_cls, stream_cat, flags))
    return targets


def _multi_category_targets(domain: Domain) -> list[_SubscriptionTarget]:
    """Return a target per stream category of each projector and process manager."""
    targets: list[_SubscriptionTarget] = []
    for handler_cls in _registered_classes(domain, DomainObjects.PROJECTOR):
        targets.extend(
            (handler_cls, stream_cat, {"is_projector": True})
            for stream_cat in _declared_stream_categories(handler_cls)
        )

    for handler_cls in _registered_classes(domain, DomainObjects.PROCESS_MANAGER):
        if _is_partitioned_process_manager(domain, handler_cls):
            continue
        targets.extend(
            (handler_cls, stream_cat, {"is_process_manager": True})
            for stream_cat in _declared_stream_categories(handler_cls)
        )
    return targets


def _event_store_subscription_info(
    domain: Domain, target: _SubscriptionTarget
) -> SubscriptionInfo:
    """Build the ``SubscriptionInfo`` for one event-store subscription."""
    handler_cls, stream_cat, flags = target
    return SubscriptionInfo(
        handler_name=handler_cls.__name__,
        handler_fqn=fqn(handler_cls),
        stream_category=stream_cat,
        dlq_stream=f"{stream_cat}:dlq",
        backfill_dlq_stream=_backfill_dlq_stream(domain, stream_cat),
        broker_name="default",
        **flags,
    )


def _broker_subscription_infos(domain: Domain) -> list[SubscriptionInfo]:
    """Return a ``SubscriptionInfo`` for each subscriber with an external stream."""
    infos: list[SubscriptionInfo] = []
    for record in domain.registry.subscribers.values():
        meta = record.cls.meta_
        infos.append(
            SubscriptionInfo(
                handler_name=record.cls.__name__,
                handler_fqn=fqn(record.cls),
                stream_category=meta.stream,
                dlq_stream=f"{meta.stream}:dlq",
                backfill_dlq_stream=None,  # Broker subscriptions have no lanes.
                broker_name=meta.broker,
                is_broker=True,
            )
        )
    return infos


def collect_dlq_streams(domain: Domain) -> list[str]:
    """Return every DLQ stream name of the domain, each once, in discovery order."""
    return list(
        dict.fromkeys(stream for stream, _ in collect_dlq_stream_brokers(domain))
    )


def collect_dlq_stream_brokers(
    domain: Domain, stream_category: str | None = None
) -> list[tuple[str, str]]:
    """Return each DLQ stream paired with the name of the broker that holds it.

    Each pair appears once, in discovery order. A stream name appears once per broker
    that holds it. With ``stream_category``, only the DLQ streams of the subscriptions
    on that category are returned.
    """
    return list(
        dict.fromkeys(
            (stream, info.broker_name)
            for info in discover_subscriptions(domain)
            if stream_category is None or info.stream_category == stream_category
            for stream in info.dlq_streams
        )
    )


def collect_failed_streams(domain: Domain) -> list[tuple[SubscriptionInfo, str]]:
    """Return each event-store subscription paired with its failed-positions stream.

    Broker subscribers have no failed-positions stream and are left out. A projector
    or process manager on several stream categories gives one pair per category. The
    engine creates one subscription per handler and category. The
    command handlers on one stream category share one ``CommandDispatcher``
    subscription, so they give one pair for that category.
    """
    pairs: list[tuple[SubscriptionInfo, str]] = []
    seen: set[str] = set()
    for info in discover_subscriptions(domain):
        if info.is_broker:
            continue
        failed_stream = failed_positions_stream(
            info.subscription_fqn, info.stream_category
        )
        if failed_stream in seen:
            continue
        seen.add(failed_stream)
        pairs.append((info, failed_stream))
    return pairs
