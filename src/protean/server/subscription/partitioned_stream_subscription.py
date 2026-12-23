"""Stream consumer that processes each key's events in order, for ``sequential_by``."""

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any, override

from protean.core.command_handler import BaseCommandHandler
from protean.core.event_handler import BaseEventHandler
from protean.port.broker import LeaseLostError
from protean.utils.eventing import Message
from protean.utils.telemetry import get_domain_metrics

from .command_idempotency import handle_once
from .stream_subscription import StreamSubscription

if TYPE_CHECKING:
    from protean.server.engine import Engine

    from .profiles import SubscriptionConfig

logger = logging.getLogger(__name__)

# Key suffixes for the ownership lease and its generation counter. Both are
# reserved ``__name__`` sentinels that record creation rejects as a partition
# key, so they never collide with a partition stream.
LEASE_SUFFIX = "__lease__"
GENERATION_SUFFIX = "__generation__"


class _OwnedPartition:
    """Runtime state of one partition that this instance owns.

    A partition is a single stream for an event or command handler, or a set of
    streams that share one correlation value for a process manager.
    ``partition_id`` is the partition key for a handler, or the correlation value
    for a process manager.
    """

    __slots__ = (
        "consumer_name",
        "fence_token",
        "generation",
        "halted",
        "lease_key",
        "partition_id",
        "retry_counts",
        "streams",
        "task",
    )

    def __init__(
        self,
        partition_id: str,
        streams: list[tuple[str, str]],
        lease_key: str,
        generation: int,
        fence_token: str,
    ) -> None:
        self.partition_id = partition_id
        # ``(category, physical_stream)`` pairs, one for a handler and several for
        # a process manager.
        self.streams = streams
        self.lease_key = lease_key
        self.generation = generation
        # The fence token is also the Redis consumer name, so each generation
        # owns its own pending entries list. A new generation reclaims the old
        # one's entries.
        self.fence_token = fence_token
        self.consumer_name = fence_token
        self.task: asyncio.Task[None] | None = None
        self.halted = False
        self.retry_counts: dict[str, int] = {}


class PartitionedStreamSubscription(StreamSubscription):
    """Stream subscription that owns per-key partitions and drains each in order.

    :class:`~protean.server.subscription.factory.SubscriptionFactory` builds one
    for any handler on a partitioned category. A partitioned category is one that
    some handler declares ``sequential_by`` on. The subscription reads every live
    partition stream of the category and processes each key's events in strict
    order. A single consumer is active per partition, across engine instances.
    An ownership lease and a fencing token enforce that guarantee, with no
    per-message lock (ADR-0028, decision 5). A slow handler therefore can never
    let two different events of one key run at the same time or land out of
    order.

    - Discovery: each cycle, the consumer reads the partition index
      ``{category}:__partitions__``. The publisher maintains the index. The
      consumer never scans the keyspace (decision 7). It picks up new
      partitions with no restart.
    - Ownership: the consumer tries to take a lease on each discovered partition
      (``acquire_partition_lease``). The lease carries a generation that only
      increases. The owner's consumer name and every read and ack encode that
      generation. An owner that stalls, loses its lease and then resumes is
      fenced out of reading the next message and out of acking.
    - Per-partition workers: each owned partition runs its own async task.
      Different keys are processed in parallel, and each key stays strictly
      serial.
    - Crash reclaim: on takeover, the new owner reclaims the dead owner's
      pending entries with ``XAUTOCLAIM``, so no entry is lost or skipped.
    - Halt on poison: a partition that cannot process its head message halts,
      with no automatic DLQ and no advance past the poison message. The halt
      covers that one partition (decision 6). Clearing the halt is an explicit
      operator action.
    - Cold-partition retirement: the owner reaps a partition that has drained
      and gone idle, which keeps the index bounded (decision 7).

    A process manager partitions by correlation value across its subscribed
    categories. One instance leases a correlation value. That instance is the
    only processor of every category's partition for the value (decision 2). The
    subscription models that as a partition unit that spans several physical
    streams under one lease.
    """

    # Partitions drain in per-partition worker tasks, outside the poll loop, so
    # the loop cannot tell when the work is done.
    reports_idle = False

    def __init__(
        self,
        engine: "Engine",
        stream_category: str,
        handler: type[BaseEventHandler | BaseCommandHandler],
        stream_categories: list[str] | None = None,
        correlated: bool = False,
        messages_per_tick: int | None = None,
        blocking_timeout_ms: int | None = None,
        max_retries: int | None = None,
        retry_delay_seconds: float | None = None,
        enable_dlq: bool | None = None,
    ) -> None:
        super().__init__(
            engine,
            stream_category,
            handler,
            messages_per_tick=messages_per_tick,
            blocking_timeout_ms=blocking_timeout_ms,
            max_retries=max_retries,
            retry_delay_seconds=retry_delay_seconds,
            enable_dlq=enable_dlq,
        )

        # A handler owns one category. A ``sequential_by`` process manager owns
        # several and leases by a correlation value that spans them (ADR-0028,
        # decision 2).
        self._categories = stream_categories or [stream_category]
        self._correlated = correlated

        server_config = engine.domain.config.get("server", {})
        part_config = server_config.get("partitioning", {})
        # The heartbeat must fire several times per TTL, so a live owner never
        # lets its lease lapse. The default keeps a margin of about 5 times. A
        # shorter TTL gives faster failover and more reclaims.
        self.lease_ttl_ms: int = int(part_config.get("lease_ttl_ms", 15000))
        self.heartbeat_interval: float = float(
            part_config.get("heartbeat_interval_seconds", self.lease_ttl_ms / 5000)
        )
        # Seconds a partition worker waits between empty reads.
        self.poll_interval: float = float(
            part_config.get("poll_interval_seconds", 0.25)
        )
        # A partition drained and idle for this many milliseconds is retired and
        # pruned from the index.
        self.reap_idle_ms: int = int(part_config.get("reap_idle_ms", 3_600_000))

        # The lease owner identity, unique per engine instance.
        self.owner_id = self.subscription_id

        self._owned: dict[str, _OwnedPartition] = {}

        # When False, ``_acquire_new`` records ownership without starting a
        # worker task, so tests can drive draining deterministically. Production
        # leaves it True, so each owned partition runs its own loop.
        self._auto_workers = True

    @classmethod
    def from_partitioned_config(
        cls,
        engine: "Engine",
        stream_category: str,
        handler: type[BaseEventHandler | BaseCommandHandler],
        config: "SubscriptionConfig",
        stream_categories: list[str] | None = None,
        correlated: bool = False,
    ) -> "PartitionedStreamSubscription":
        """Build a partitioned subscription from a resolved config.

        It is a separate constructor because the ``from_config`` signature does
        not carry the ``stream_categories`` and ``correlated`` inputs.
        """
        subscription = cls(
            engine=engine,
            stream_category=stream_category,
            handler=handler,
            stream_categories=stream_categories,
            correlated=correlated,
            messages_per_tick=config.messages_per_tick,
            blocking_timeout_ms=config.blocking_timeout_ms,
            max_retries=config.max_retries,
            retry_delay_seconds=config.retry_delay_seconds,
            enable_dlq=config.enable_dlq,
        )
        subscription.config = config
        return subscription

    @override
    async def initialize(self) -> None:
        """Bind the default broker and create no consumer group yet.

        This method creates no consumer group on the base category stream. A
        partitioned category's events go to ``{category}:{key}`` streams, so the
        base stream stays empty. A group on the base stream would suggest that
        events arrive there. On its first read or reclaim of a partition, the
        owner creates the partition's group if it is missing.
        """
        self.broker = self.engine.domain.brokers.get("default")
        if not self.broker:
            raise RuntimeError(
                f"No default broker configured for "
                f"PartitionedStreamSubscription {self.subscriber_name}"
            )
        logger.debug(
            "partition.initialized",
            extra={
                "subscriber": self.subscriber_name,
                "categories": self._categories,
                "correlated": self._correlated,
            },
        )

    @override
    async def poll(self) -> None:
        """Run the discovery and heartbeat loop until shutdown.

        Each cycle renews the held leases, discovers partitions from the index,
        and takes leases on the partitions not yet owned. Each newly owned
        partition gets a worker task, and the workers drain different keys in
        parallel.

        The loop keeps renewing leases while the engine drains, so owned
        partitions do not lapse in the middle of the drain. It stops only on
        shutdown.
        While draining, ``_acquire_new`` takes no new partitions and
        ``_run_partition`` stops processing. The worker holds its leases idle
        until the SIGTERM shutdown releases them.
        """
        consecutive_errors = 0
        while self.keep_going and not self.engine.shutting_down:
            try:
                await self._discovery_pass()
                consecutive_errors = 0
                await asyncio.sleep(self.heartbeat_interval)
            except asyncio.CancelledError:
                logger.info(
                    "partition.discovery_cancelled",
                    extra={"subscriber": self.subscriber_name},
                )
                break
            except Exception:  # keep discovery running; logged, then back off
                consecutive_errors += 1
                logger.exception(
                    "partition.discovery_error",
                    extra={
                        "subscriber": self.subscriber_name,
                        "attempt": consecutive_errors,
                    },
                )
                backoff = min(2 ** (consecutive_errors - 1), 30)
                await asyncio.sleep(backoff)

    @override
    async def cleanup(self) -> None:
        """Cancel worker tasks and release held leases on shutdown."""
        for owned in list(self._owned.values()):
            if owned.task is not None:
                owned.task.cancel()
        for owned in list(self._owned.values()):
            await self._release_lease(owned)
        self._owned.clear()
        await super().cleanup()

    async def _discovery_pass(self) -> None:
        await self._renew_owned()
        units = await asyncio.to_thread(self._discover_units)
        await self._acquire_new(units)

    def _discover_units(self) -> dict[str, list[tuple[str, str]]]:
        """Return the index's partition units, keyed by ``partition_id``.

        Each unit is a list of ``(category, physical_stream)`` pairs. A handler
        gets one entry per key on its single category. For a process manager,
        the method unions the index across every subscribed category and groups
        by correlation value. One unit then spans that value's streams across
        categories (ADR-0028, decision 2).
        """
        assert self.broker is not None, "Broker not initialized"
        units: dict[str, list[tuple[str, str]]] = {}
        for category in self._categories:
            try:
                keys = self.broker._partition_keys(category)
            except Exception:  # one unreadable category must not stop discovery; logged
                logger.exception(
                    "partition.discovery_read_failed",
                    extra={"category": category},
                )
                continue
            for key in keys:
                units.setdefault(key, []).append((category, f"{category}:{key}"))
        return units

    async def _renew_owned(self) -> None:
        assert self.broker is not None, "Broker not initialized"
        for partition_id, owned in list(self._owned.items()):
            renewed = await asyncio.to_thread(
                self.broker._renew_partition_lease,
                owned.lease_key,
                owned.fence_token,
                self.lease_ttl_ms,
            )
            if not renewed:
                logger.warning(
                    "partition.lease_renew_failed",
                    extra={
                        "subscriber": self.subscriber_name,
                        "partition": partition_id,
                    },
                )
                await self._drop_owned(partition_id)

    async def _acquire_new(self, units: dict[str, list[tuple[str, str]]]) -> None:
        """Take leases on the discovered partitions this instance does not own yet."""
        assert self.broker is not None, "Broker not initialized"
        # While draining or shutting down, the worker takes no new partitions. It
        # is quiescing, so a lease it will not process only blocks a healthy
        # peer. Owned partitions still get their renewals.
        if self._quiescing():
            return
        for partition_id, streams in units.items():
            if partition_id in self._owned:
                # A partition unit can grow. A process manager's correlation
                # value gains a new category stream when a later event type for
                # it is first published. The newly discovered streams join the
                # owned unit, or the owner would never read the late stream.
                self._merge_streams(self._owned[partition_id], streams)
                continue
            lease_key = self._lease_key(partition_id)
            generation_key = self._generation_key(partition_id)
            generation = await asyncio.to_thread(
                self.broker._acquire_partition_lease,
                lease_key,
                generation_key,
                self.owner_id,
                self.lease_ttl_ms,
            )
            if generation is None:
                continue  # Another instance owns the partition.
            fence_token = f"{self.owner_id}:{generation}"
            owned = _OwnedPartition(
                partition_id,
                streams,
                lease_key,
                generation,
                fence_token,
            )
            if self._quiescing():
                # The acquisition above awaits, so a drain can start while it is
                # in flight. Registering the partition now would start a worker
                # that processes nothing. It would also keep the lease from a
                # healthy peer for the whole drain window.
                await self._release_lease(owned)
                return
            self._owned[partition_id] = owned
            logger.info(
                "partition.acquired",
                extra={
                    "subscriber": self.subscriber_name,
                    "partition": partition_id,
                    "generation": generation,
                },
            )
            if self._auto_workers:
                # The task runs on the loop that drives ``poll``: the engine loop
                # in production, and the test loop under pytest.
                owned.task = asyncio.create_task(self._run_partition(owned))

    def _lease_key(self, partition_id: str) -> str:
        """Return the lease key of a partition, namespaced by consumer group.

        The key uses the consumer group, which is the handler FQN, in place of
        the raw stream. Two different handlers on the same partitioned category
        can then each own the partition independently. The group is a dotted FQN.
        Record creation rejects a colon in a partition id. Neither contains a
        colon, so the key composes unambiguously.
        """
        return f"{self.consumer_group}:{partition_id}:{LEASE_SUFFIX}"

    def _generation_key(self, partition_id: str) -> str:
        """Return the durable generation counter key of a partition."""
        return f"{self.consumer_group}:{partition_id}:{GENERATION_SUFFIX}"

    @staticmethod
    def _merge_streams(
        owned: _OwnedPartition, discovered: list[tuple[str, str]]
    ) -> None:
        """Add newly discovered streams to an owned unit, keeping their order.

        A process manager unit keyed by a correlation value spans one stream per
        subscribed category. Each stream appears when an event type is first
        published for that value, so the unit must take in late streams. A
        stream list frozen at creation would miss them.
        """
        existing = {stream for _category, stream in owned.streams}
        for category, stream in discovered:
            if stream not in existing:
                owned.streams.append((category, stream))
                existing.add(stream)

    async def _drop_owned(self, partition_id: str) -> None:
        owned = self._owned.pop(partition_id, None)
        if owned is None:
            return
        if owned.task is not None and owned.task is not asyncio.current_task():
            owned.task.cancel()

    async def _release_lease(self, owned: _OwnedPartition) -> None:
        """Release a held lease at best effort, as a graceful handoff."""
        assert self.broker is not None, "Broker not initialized"
        try:
            await asyncio.to_thread(
                self.broker._release_partition_lease,
                owned.lease_key,
                owned.fence_token,
            )
        except Exception as exc:  # noqa: BLE001 - best effort: the lease expires anyway
            logger.debug(
                "partition.lease_release_failed",
                extra={"partition": owned.partition_id, "error": repr(exc)},
            )

    async def _run_partition(self, owned: _OwnedPartition) -> None:
        """Reclaim one owned partition, then drain it in strict order until idle.

        Exits when the partition is retired after it drains and goes idle, the
        lease is lost because the owner was fenced out, the partition halts on
        poison, or the engine shuts down. The discovery and heartbeat loop keeps
        the lease alive while this runs.
        """
        idle_since: float | None = None
        try:
            await self._reclaim(owned)
            while (
                self.keep_going
                and not self._quiescing()
                and not owned.halted
                and owned.partition_id in self._owned
            ):
                with self._batch_in_flight():
                    processed = await self._drain_once(owned)
                if processed > 0:
                    idle_since = None
                    continue
                now = time.monotonic()
                if idle_since is None:
                    idle_since = now
                elif (now - idle_since) * 1000 >= self.reap_idle_ms:
                    if await self._retire(owned):
                        return
                    idle_since = None
                await asyncio.sleep(self.poll_interval)
        except asyncio.CancelledError:
            raise
        except LeaseLostError:
            logger.info(
                "partition.fenced_out",
                extra={
                    "subscriber": self.subscriber_name,
                    "partition": owned.partition_id,
                },
            )
            await self._drop_owned(owned.partition_id)
        except Exception:
            # A transient broker error, such as a dropped connection or a failed
            # reclaim, must not leave the partition stuck unnoticed. Giving up
            # local ownership lets the lease lapse, so this instance or another
            # acquires it again and retries. Otherwise the heartbeat would renew
            # the lease of a dead worker forever.
            logger.exception(
                "partition.worker_error",
                extra={
                    "subscriber": self.subscriber_name,
                    "partition": owned.partition_id,
                },
            )
            await self._drop_owned(owned.partition_id)

    async def _reclaim(self, owned: _OwnedPartition) -> None:
        """Reclaim a dead owner's pending entries into this generation with XAUTOCLAIM.

        The method moves every pending entry of a previous owner to this owner's
        consumer name. The entries are then read and processed again in order,
        and none is lost. :meth:`_drain_once` reads these entries in its
        pending-first read. This method only moves their ownership.

        Correct order depends on reclaim, so reclaim is not best effort. After a
        failed reclaim, the new owner must not drain new messages ahead of the
        old pending entries, because that would reorder the key. A broker error
        therefore propagates to :meth:`_run_partition`. That method drops
        ownership and lets the lease cycle, so reclaim runs again from a clean
        start.
        """
        assert self.broker is not None, "Broker not initialized"
        for _category, stream in owned.streams:
            lanes = [stream]
            if self._lanes_enabled:
                lanes.append(self._backfill_stream(stream))
            for lane in lanes:
                await asyncio.to_thread(
                    self.broker._reclaim_partition_pending,
                    lane,
                    self.consumer_group,
                    owned.consumer_name,
                )

    def _backfill_stream(self, primary: str) -> str:
        return f"{primary}:{self._backfill_suffix}"

    async def _drain_once(self, owned: _OwnedPartition) -> int:
        """Process at most one message per stream in the unit, in strict order.

        The method reads this consumer's pending entries before any new message,
        so the head is never skipped. Pending entries are retries and reclaimed
        entries. With priority lanes on, a key also has a backfill lane, drained
        only when its primary lane is empty. Production comes before backfill, as
        in ``StreamSubscription``. Partitioned events routed to backfill are
        therefore consumed, and none is left unread.
        On a processing failure, the method stops advancing that stream, and the
        failed message stays pending as the head. It then schedules a retry, or
        halts the partition once retries are exhausted (ADR-0028, decision 6).

        Returns:
            The number of messages processed successfully in this pass.
        """
        assert self.broker is not None, "Broker not initialized"
        processed = 0
        for category, stream in owned.streams:
            # The read and the handler of each stream await, so a drain can begin
            # in the middle of a pass. The check runs before each stream's read,
            # and not only between passes. The message just handled was in
            # flight, and the next read would take in a new message.
            if owned.halted or self._quiescing():
                break
            head = await self._read_head(owned, stream)
            if head is None and self._lanes_enabled and not self._quiescing():
                head = await self._read_head(owned, self._backfill_stream(stream))
            if head is None:
                continue
            physical_stream, identifier, payload = head
            succeeded = await self._process_message(
                owned, category, physical_stream, identifier, payload
            )
            if succeeded:
                processed += 1
            else:
                # Advancing past a failed head would reorder the key.
                await self._on_failure(owned, physical_stream, identifier)
        return processed

    async def _read_head(
        self, owned: _OwnedPartition, stream: str
    ) -> tuple[str, str, dict[str, Any]] | None:
        """Read the head of ``stream`` with a fenced read, or return ``None``.

        Pending entries come before new ones. The method needs two reads, because
        XREADGROUP cannot ask for "0 then >" in one call. Returns ``(stream,
        identifier, payload)``, so the caller acks and tracks retries against the
        exact physical stream, primary or backfill lane.
        """
        assert self.broker is not None, "Broker not initialized"
        for new_messages in (False, True):
            if new_messages and self._quiescing():
                # The pending read above awaits, so a drain can start between the
                # two reads. A pending entry is work already handed to this
                # consumer, so it still finishes. A `>` read would take in a new
                # message after the drain began, so the method stops here.
                return None
            messages = await asyncio.to_thread(
                self.broker._read_partition_fenced,
                stream,
                self.consumer_group,
                owned.consumer_name,
                owned.lease_key,
                owned.fence_token,
                limit=1,
                new_messages=new_messages,
            )
            if messages:
                identifier, payload = messages[0]
                return stream, identifier, payload
        return None

    async def _process_message(
        self,
        owned: _OwnedPartition,
        category: str,
        stream: str,
        identifier: str,
        payload: dict[str, Any],
    ) -> bool:
        """Deserialize, handle and fence-ack a single partition message.

        A deserialization failure counts as a processing failure. The caller
        retries it and then halts the partition. Sending the message to the DLQ
        would move the partition past the poison message at its head and reorder
        the key.
        """
        assert self.broker is not None, "Broker not initialized"
        try:
            message = Message.deserialize(payload)
        except Exception as exc:  # noqa: BLE001 - a bad payload is a failed message, not a crash
            logger.error(
                "partition.deserialize_failed",
                extra={
                    "partition": owned.partition_id,
                    "message_id": identifier,
                    "error": repr(exc),
                },
            )
            return False

        metrics = get_domain_metrics(self.engine.domain)
        attrs = {
            "subscription": self.subscriber_class_name,
            "handler": self.subscriber_class_name,
            "stream": stream,
        }
        start = time.monotonic()
        is_successful = await handle_once(
            self.engine, self.handler, message, worker_id=owned.consumer_name
        )
        metrics.subscription_processing_duration.record(time.monotonic() - start, attrs)
        metrics.subscription_messages_processed.add(
            1, {**attrs, "status": "ok" if is_successful else "error"}
        )

        if not is_successful:
            return False

        # The fenced ack raises LeaseLostError when this owner no longer holds the
        # lease, and the error stops the worker. A stale owner that was fenced
        # out therefore cannot ack.
        acked = await asyncio.to_thread(
            self.broker._ack_partition_fenced,
            stream,
            identifier,
            self.consumer_group,
            owned.lease_key,
            owned.fence_token,
        )
        if acked:
            owned.retry_counts.pop(f"{stream}:{identifier}", None)
        else:
            # The owner held the lease, since no LeaseLostError was raised, yet
            # XACK removed nothing. The entry left this consumer's pending list
            # unexpectedly. The handler already ran, so the message still counts
            # as processed.
            logger.warning(
                "partition.ack_noop",
                extra={"partition": owned.partition_id, "message_id": identifier},
            )
        return True

    async def _on_failure(
        self, owned: _OwnedPartition, stream: str, identifier: str
    ) -> None:
        """Retry a failed head message, or halt the partition once retries run out.

        Redis keeps an unacked entry pending. A retry therefore reads the same
        head again. After ``max_retries``, the partition stops advancing and
        leaves the poison message as the pending head for an operator to resolve.
        The halt covers only this partition.
        """
        # The retry key includes the stream name. The primary stream and its
        # backfill stream can hand out the same Redis entry id, and the two entries
        # must not share a counter.
        retry_key = f"{stream}:{identifier}"
        count = owned.retry_counts.get(retry_key, 0) + 1
        owned.retry_counts[retry_key] = count
        if count < self.max_retries:
            logger.warning(
                "partition.retry",
                extra={
                    "subscriber": self.subscriber_name,
                    "partition": owned.partition_id,
                    "message_id": identifier,
                    "attempt": count,
                    "max_retries": self.max_retries,
                },
            )
            await asyncio.sleep(self.retry_delay_seconds)
        else:
            owned.halted = True
            logger.error(
                "partition.halted_on_poison",
                extra={
                    "subscriber": self.subscriber_name,
                    "partition": owned.partition_id,
                    "stream": stream,
                    "message_id": identifier,
                    "max_retries": self.max_retries,
                },
            )

    async def _retire(self, owned: _OwnedPartition) -> bool:
        """Reap a drained, idle partition and release its lease.

        Only the owner retires a partition, and only after a full drain, so no
        in-flight work is dropped. The broker reaps a stream only when no group
        has a pending entry and the stream has been idle for ``reap_idle_ms``. A
        partition that received new work in the meantime is therefore not
        reaped. Returns ``True`` when every stream in the unit was reaped and the
        lease released.
        """
        assert self.broker is not None, "Broker not initialized"
        # With lanes on, the reap checks the backfill lane too, so the index keeps
        # every key with unconsumed backfill work.
        backfill_suffix = self._backfill_suffix if self._lanes_enabled else None
        all_reaped = True
        for category, _stream in owned.streams:
            try:
                reaped = await asyncio.to_thread(
                    self.broker._reap_partition,
                    category,
                    owned.partition_id,
                    self.reap_idle_ms,
                    backfill_suffix,
                )
            except Exception:  # a failed reap keeps the partition owned; logged
                logger.exception(
                    "partition.reap_failed",
                    extra={"partition": owned.partition_id, "category": category},
                )
                reaped = False
            all_reaped = all_reaped and reaped
        if not all_reaped:
            return False
        await self._release_lease(owned)
        self._owned.pop(owned.partition_id, None)
        logger.info(
            "partition.retired",
            extra={
                "subscriber": self.subscriber_name,
                "partition": owned.partition_id,
            },
        )
        return True


__all__ = ["PartitionedStreamSubscription"]
