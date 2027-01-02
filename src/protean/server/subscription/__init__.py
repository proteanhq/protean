"""Base class for subscriptions, and the guard against multi-worker event-store use."""

import asyncio
import contextlib
import logging
import time
from abc import ABC, abstractmethod
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any

from protean.server.subscription.config_resolver import ConfigResolver
from protean.server.subscription.profiles import SubscriptionType

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.server.engine import Engine

logger = logging.getLogger(__name__)

# The longest a poll loop pauses between ticks when the engine runs in test
# mode, whatever its ``tick_interval``. Test mode stops the engine as soon as
# every loop runs out of work, so a loop must not sit out a long interval.
TEST_MODE_MAX_TICK_PAUSE = 0.01


class BaseSubscription(ABC):
    """Poll one stream and process its messages in batches for one subscriber.

    Args:
        engine: The engine that runs the subscription.
        messages_per_tick: The number of messages to process in one tick.
        tick_interval: The seconds between ticks.
    """

    # Each concrete subscription sets this in ``__init__``, usually to
    # ``fqn(self.handler)``. The base class writes it into its log records.
    subscriber_name: str

    # Message subscriptions pause on drain to let in-flight work finish. The outbox
    # processor sets this to False
    # and keeps flushing committed rows during the drain window. Otherwise the rows
    # would wait for the replacement process to start.
    pauses_on_drain: bool = True

    # ``Engine.run`` reads these in test mode. The poll loop records when it last
    # *started* a tick that found no work. It also records when it last *finished* a
    # tick that did. Both hold a ``time.monotonic()`` value, or ``None`` until then.
    # The engine is idle once every loop has started an empty tick after the last
    # work finished anywhere. A tick that cannot tell whether it found work (it
    # returned ``None``, its read failed, or it raised) forgets the loop's last empty
    # tick. The loop then counts as idle only after it completes another. Test mode
    # does not wait for a message that a broker holds back for a later redelivery.
    # A subscription whose poll loop does not record ticks, or that hands its work
    # to other tasks, sets ``reports_idle`` to False.
    reports_idle: bool = True
    last_idle_tick_started: float | None = None
    last_work_tick_finished: float | None = None

    def __init__(
        self,
        engine: "Engine",
        messages_per_tick: int = 10,
        tick_interval: float = 1,
    ) -> None:
        self.engine = engine
        self.loop = engine.loop

        self.messages_per_tick = messages_per_tick
        self.tick_interval = tick_interval

        self.keep_going = True

    async def start(self) -> None:
        """Initialize the backend and schedule the poll loop on the engine loop."""
        logger.info(
            "subscription.started",
            extra={"subscriber": self.subscriber_name},
        )

        await self.initialize()
        self.loop.create_task(self.poll())

    def _quiescing(self) -> bool:
        if self.engine.shutting_down:
            return True
        return self.engine.draining and self.pauses_on_drain

    async def poll(self) -> None:
        """Run ticks until the subscription or the engine stops pulling new work."""
        consecutive_errors = 0

        while self.keep_going and not self._quiescing():
            try:
                with self.engine.domain.domain_context():
                    started = time.monotonic()
                    with self._batch_in_flight():
                        had_work = await self.tick()
                    self._record_tick(started, had_work)
                    consecutive_errors = 0
                    await self._pause_between_ticks()

            except asyncio.CancelledError:
                logger.info(
                    "subscription.cancelled",
                    extra={"subscriber": self.subscriber_name},
                )
                break

            # One bad tick must not stop the subscription, so the loop logs it and
            # retries.
            except Exception:
                self._forget_idle_tick()
                consecutive_errors += 1
                logger.exception(
                    "subscription.error",
                    extra={
                        "subscriber": self.subscriber_name,
                        "attempt": consecutive_errors,
                    },
                )
                backoff = min(2 ** (consecutive_errors - 1), 30)
                await asyncio.sleep(backoff)

    def _batch_in_flight(self) -> AbstractContextManager[None]:
        """Count the enclosed read and processing as a batch in flight.

        A subscription that does not pause on drain gets a null context. The outbox
        keeps running through the drain. If it counted, the engine would never report
        its batches drained.
        """
        if self.pauses_on_drain:
            return self.engine.batch_in_flight()
        return contextlib.nullcontext()

    def _next_tick_wait(self) -> float:
        """Return the seconds to wait before the next tick, before the test-mode clamp."""
        return float(self.tick_interval)

    async def _pause_between_ticks(self) -> None:
        """Sleep ``_next_tick_wait()`` (shorter in test mode), always yielding control."""
        pause = self._next_tick_wait()
        if self.engine.test_mode is True:
            pause = min(pause, TEST_MODE_MAX_TICK_PAUSE)
        await asyncio.sleep(max(0, pause))

    def _record_tick(self, started: float, had_work: bool | None) -> None:
        """Note one pass of the poll loop for the engine's test-mode idle check.

        ``had_work`` is ``None`` when the tick cannot tell whether there was
        work, for example a ``tick()`` override written before it returned a
        bool, or a read that failed. An earlier empty tick no longer counts
        then, so the loop is not idle until it completes another empty tick.
        """
        if had_work is None:
            self._forget_idle_tick()
            return
        if had_work:
            self.last_work_tick_finished = time.monotonic()
        else:
            self.last_idle_tick_started = started

    def _forget_idle_tick(self) -> None:
        """Stop counting the last empty tick, so the loop is not idle.

        The poll loop calls this when a tick raises. The loop then backs off
        and retries, and it must not count as idle in the meantime.
        """
        self.last_idle_tick_started = None

    async def tick(self) -> bool | None:
        """Process the next batch of messages.

        Returns:
            Whether the tick found any messages. An override may return ``None`` when
            it cannot tell. Test mode then never counts the subscription as idle.
        """
        messages = await self.get_next_batch_of_messages()
        if messages:
            await self.process_batch(messages)
        return bool(messages)

    async def shutdown(self) -> None:
        """Stop the poll loop and run the backend cleanup."""
        self.keep_going = False
        await self.cleanup()
        logger.info(
            "subscription.shutdown",
            extra={"subscriber": self.subscriber_name},
        )

    async def initialize(self) -> None:
        """Run backend-specific setup before the poll loop starts."""

    @abstractmethod
    async def get_next_batch_of_messages(self) -> list[Any]:
        """Return the next batch of messages to process.

        The element type depends on the backend, for example a domain ``Message``, a
        broker ``(id, payload)`` tuple or an ``Outbox`` row.
        """

    @abstractmethod
    async def process_batch(self, messages: Any) -> int:
        """Process a batch of messages.

        Args:
            messages: A batch from :meth:`get_next_batch_of_messages`, in the
                backend's own message type.

        Returns:
            The number of messages processed successfully.
        """

    async def cleanup(self) -> None:
        """Run backend-specific cleanup during shutdown."""


def event_store_subscription_handlers(domain: "Domain") -> list[str]:
    """Return the names of handlers whose subscriptions resolve to EVENT_STORE.

    Checks event handlers, command handlers, projectors and process managers.
    Broker subscribers are not checked.

    Args:
        domain: An initialized domain whose registry has been populated.

    Returns:
        The handler names in registry order. Empty when every handler resolves to a
        stream subscription or the domain has no handlers.
    """
    resolver = ConfigResolver(domain)
    registry = domain.registry
    # Keep these groups in sync with the ones that
    # ``Engine._register_handler_subscriptions`` turns into subscriptions. The guard
    # leaves out broker subscribers. Whether their ``BrokerSubscription`` is safe
    # with several workers depends on the broker adapter.
    handler_groups = (
        registry.event_handlers,
        registry.command_handlers,
        registry.projectors,
        registry.process_managers,
    )

    offenders: list[str] = []
    for group in handler_groups:
        for record in group.values():
            # The engine resolves one subscription per command-handler stream
            # category, from the group's first handler. Resolving each class on
            # its own can over-report a command handler, but never misses an
            # event-store subscription.
            config = resolver.resolve(record.cls)
            if config.subscription_type == SubscriptionType.EVENT_STORE:
                offenders.append(record.name)

    return offenders


def event_store_multi_worker_error(handler_names: list[str], num_workers: int) -> str:
    """Return the error message for a refused multi-worker start.

    The ``protean server`` CLI guard and the
    :class:`~protean.server.supervisor.Supervisor` guard both build their message
    here. The message names the offending handlers
    and the ways to resolve the conflict.

    Args:
        handler_names: The offending event-store handler names.
        num_workers: The requested worker count (``> 1``).
    """
    listed = "\n".join(f"  - {name}" for name in handler_names)
    return (
        f"Refusing to start {num_workers} workers: the following handler(s) use "
        f"event-store subscriptions, which are single-writer (they read directly "
        f"from the event store with no cluster-wide ownership). Running more than "
        f"one worker would process the same events in every worker, "
        f"double-processing them:\n"
        f"{listed}\n"
        f"Resolve this by either:\n"
        f"  - running a single worker,\n"
        f'  - switching these handlers to stream subscriptions (subscription_type = "stream"), '
        f"which coordinate across workers via Redis consumer groups, and setting "
        f"`[outbox] enabled = true`, or\n"
        f"  - explicitly acknowledging the risk (CLI: --allow-event-store-multiworker; "
        f"Supervisor: acknowledge_event_store_risk=True)."
    )


__all__ = [
    "BaseSubscription",
    "event_store_multi_worker_error",
    "event_store_subscription_handlers",
]
