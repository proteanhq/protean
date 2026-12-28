"""Run the async engine that passes messages from subscriptions to their handlers."""

import asyncio
import contextlib
import logging
import math
import platform
import signal
import time
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping
from signal import Signals
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, NamedTuple

from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.process_manager import BaseProcessManager
from protean.core.subscriber import BaseSubscriber
from protean.exceptions import ConfigurationError
from protean.port.broker import BrokerCapabilities
from protean.utils.consume_idempotency import (
    dispatch_to_subscriber,
    extract_payload_message_id,
)
from protean.utils.dlq import COMMAND_DISPATCHER_MODULE, command_dispatcher_name
from protean.utils.eventing import (
    DomainMeta,
    Message,
    MessageHeaders,
    Metadata,
    new_correlation_id,
)
from protean.utils.globals import g
from protean.utils.logging import _mark_serving
from protean.utils.outbox import OutboxStatus, _outbox_provider_names
from protean.utils.processing import processing_priority
from protean.utils.telemetry import (
    create_observation,
    describe_exception,
    extract_context_from_traceparent,
    get_domain_metrics,
    get_meter,
    get_tracer,
    set_span_error,
)

from .dlq_maintenance import DLQMaintenanceTask, _dlq_maintenance_enabled
from .health import HealthServer
from .outbox_processor import OutboxProcessor
from .subscription.broker_subscription import BrokerSubscription
from .subscription.event_store_subscription import EventStoreSubscription
from .subscription.factory import (
    SubscriptionFactory,
    broker_supports_partitioning,
)
from .tracing import TraceEmitter

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.server.subscription import BaseSubscription

logger = logging.getLogger(__name__)

TEST_MODE_IDLE_CHECK_INTERVAL = 0.01


class CommandDispatcher:
    """Route each command on one stream category to its command handler.

    The engine runs one subscription with a dispatcher per stream category, in place
    of one subscription per command handler on that category.

    Args:
        stream_category: The stream category the dispatcher reads.
        handler_map: Command ``__type__`` to handler class.
        source_handler_cls: Any one of the handlers in *handler_map*. Its ``meta_``
            gives the subscription its configuration.
    """

    def __init__(
        self,
        stream_category: str,
        handler_map: dict[str, type[BaseCommandHandler]],
        source_handler_cls: type[BaseCommandHandler],
    ) -> None:
        self._stream_category = stream_category
        self._handler_map = handler_map
        self._last_resolved_handler: type[BaseCommandHandler] | None = None
        self._last_resolved_item: BaseCommand | BaseEvent | None = None

        # ``fqn()`` and logging read these. The ``eventstore dlq`` CLI derives its
        # failed-positions stream name from the same ``protean.utils.dlq`` helpers,
        # so it matches the stream this subscription writes to.
        self.__name__ = command_dispatcher_name(stream_category)
        self.__qualname__ = self.__name__
        self.__module__ = COMMAND_DISPATCHER_MODULE

        # ``ConfigResolver`` reads the subscription settings, such as type, profile
        # and tick interval, from ``meta_``.
        self.meta_ = source_handler_cls.meta_

    def _to_domain_object(
        self, message: "Message | BaseCommand | BaseEvent"
    ) -> "BaseCommand | BaseEvent | None":
        """Pop the item ``resolve_handler`` cached, or convert *message*."""
        if self._last_resolved_item is not None:
            item = self._last_resolved_item
            self._last_resolved_item = None
            return item
        return message.to_domain_object() if isinstance(message, Message) else message

    def resolve_handler(
        self, message: "Message | BaseCommand | BaseEvent"
    ) -> type[BaseCommandHandler] | None:
        """Return the handler class registered for the message's command type.

        The method caches the converted domain object, so ``_handle`` does not
        convert the message twice.

        Returns:
            The handler class, or None if no handler is registered for this command
            type.
        """
        item = message.to_domain_object() if isinstance(message, Message) else message
        if item is None:
            logger.warning(
                f"Failed to deserialize message in stream '{self._stream_category}'"
            )
            return None
        self._last_resolved_item = item
        command_type = item.__class__.__type__
        return self._handler_map.get(command_type)

    def _handle(self, message: "Message | BaseCommand | BaseEvent") -> object | None:
        """Pass the message to the command handler registered for its type."""
        item = self._to_domain_object(message)
        if item is None:
            logger.warning(
                f"Failed to deserialize message in stream '{self._stream_category}'"
            )
            return None
        command_type = item.__class__.__type__
        handler_cls = self._handler_map.get(command_type)
        self._last_resolved_handler = handler_cls

        if handler_cls is None:
            logger.warning(
                f"No command handler registered for '{command_type}' "
                f"in stream '{self._stream_category}'"
            )
            return None

        result: object = handler_cls._handle(item)
        return result

    def handle_error(self, exc: Exception, message: Message) -> None:
        """Pass the error to ``handle_error`` on the handler ``_handle`` ran last."""
        handler_cls = self._last_resolved_handler
        if handler_cls and hasattr(handler_cls, "handle_error"):
            handler_cls.handle_error(exc, message)


def _extract_correlation_id(message: dict[str, Any]) -> str:
    """Return the correlation id of an incoming broker message.

    The function checks ``metadata.domain.correlation_id``, then
    ``metadata.correlation_id``, then the top-level ``correlation_id``. An empty or
    whitespace-only value counts as missing. When no path holds a value, the function
    returns a new UUID. The subscriber acts as an anti-corruption layer and starts a
    new causal chain.
    """

    def _normalize(value: object) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    for path in (
        ("metadata", "domain", "correlation_id"),
        ("metadata", "correlation_id"),
        ("correlation_id",),
    ):
        try:
            current: object = message
            for key in path:
                current = current[key]  # type: ignore[index]
        except (KeyError, TypeError):
            current = None

        normalized = _normalize(current)
        if normalized is not None:
            return normalized

    return new_correlation_id()


DEFAULT_RECLAIM_IDLE_SECONDS = 120


def _positive_server_setting(domain: "Domain", key: str, default: float) -> float:
    """Read ``[server].<key>`` as a positive, finite number of seconds.

    Logs ``engine.<key>_invalid_using_default`` and returns ``default`` when
    the value is not a number (a boolean included), or is nan or infinite.
    Logs ``engine.<key>_not_positive_using_default`` and returns ``default``
    when the value is zero or negative.
    """
    raw: Any = default
    try:
        raw = domain.config.get("server", {}).get(key, default)
        if isinstance(raw, bool):
            # ``bool`` subclasses ``int``, so ``float(True)`` is 1.0. A TOML
            # ``drain_timeout = true`` would otherwise become one second with no
            # warning.
            raise TypeError(f"{key} must be a number, not a boolean")
        value = float(raw)
        if not math.isfinite(value):
            # nan and inf pass ``float()`` and the range check below, because every
            # comparison against nan is False. A nan drain window makes
            # ``asyncio.wait`` return on the next loop step and cancel in-flight
            # handlers with no grace period. An inf window never ends.
            raise ValueError(f"{key} must be a finite number")
    except (AttributeError, TypeError, ValueError, OverflowError):
        logger.warning(
            f"engine.{key}_invalid_using_default",
            extra={key: raw, "default": default},
        )
        return float(default)
    # Zero or a negative value gives no window. A zero drain window cancels every
    # unfinished task at once. A zero reclaim threshold claims the entries of
    # consumers that are still running.
    if value <= 0:
        logger.warning(
            f"engine.{key}_not_positive_using_default",
            extra={key: value, "default": default},
        )
        return float(default)
    return value


class Engine:
    """Run a domain's subscriptions, broker subscriptions and outbox processors.

    Args:
        domain: The domain whose handlers the engine runs.
        test_mode: Exit after all tasks are completed, in place of running until a
            shutdown signal.
        debug: Log at debug level.
    """

    def __init__(
        self, domain: "Domain", test_mode: bool = False, debug: bool = False
    ) -> None:
        self.domain = domain
        self.test_mode = test_mode
        self.debug = debug
        self.exit_code = 0
        self.shutting_down = False
        # POST /drainz sets this flag. Draining stops the fetch of new work and lets
        # in-flight work finish while the process stays alive. An orchestrator can
        # then quiesce the process before it sends SIGTERM. ``shutting_down`` tears
        # everything down.
        #
        # Neither flag gates ``handle_message`` or ``handle_broker_message``. Both
        # stop only the subscription poll loops from reading new batches. A message
        # already read into an in-flight batch runs to completion. A False return
        # from those methods takes the failure path (NACK, retry or DLQ) and would
        # strand the message. On shutdown the batch gets the ``drain_timeout``
        # window. Shutdown cancels a batch still running after that window. Its
        # unhandled messages stay pending for a later consumer to claim.
        self.draining = False

        # Seconds that ``shutdown()`` waits for in-flight handlers before it cancels
        # them.
        self.drain_timeout = _positive_server_setting(domain, "drain_timeout", 10)

        # A stream or broker subscription claims an entry on startup once the entry
        # has stayed unacknowledged this many seconds under another consumer of its
        # group.
        self.reclaim_idle_seconds = _positive_server_setting(
            domain, "reclaim_idle_seconds", DEFAULT_RECLAIM_IDLE_SECONDS
        )

        # Message batches read or in processing, across every subscription that
        # pauses on drain. POST /drainz reports the engine drained once the count is
        # back to zero.
        self._batches_in_flight = 0

        # A strong reference keeps the running shutdown task from garbage
        # collection (RUF006).
        self._shutdown_task: asyncio.Task[Any] | None = None

        self._original_signal_handlers: dict[signal.Signals, Any] = {}

        if self.debug:
            logger.setLevel(logging.DEBUG)

        try:
            observatory_config = domain.config.get("observatory", {})
            trace_retention_days = int(
                observatory_config.get("trace_retention_days", 7)
            )
        except (AttributeError, OverflowError, TypeError, ValueError):
            trace_retention_days = 7
        self.emitter = TraceEmitter(domain, trace_retention_days=trace_retention_days)

        # The engine creates its own loop, because the caller can already be
        # running one.
        self.loop = asyncio.new_event_loop()

        # When ``_wire_components`` raises, no other code can close the loop opened
        # above. The caller binds its name to the engine only after ``__init__``
        # returns, so it never gets the half-built engine.
        try:
            self._wire_components()
        except BaseException:
            self.loop.close()
            raise

    def _wire_components(self) -> None:
        """Wire the health server, subscriptions, outbox processors and DLQ task."""
        self._health_server = HealthServer(self)

        self._start_time = time.monotonic()

        self._register_engine_gauges()

        self._subscription_factory = SubscriptionFactory(self)

        self._subscriptions: dict[str, BaseSubscription] = {}
        self._register_handler_subscriptions()

        self._broker_subscriptions: dict[str, BrokerSubscription] = {}
        _wire_broker_subscriptions(self)

        self._outbox_processors: dict[str, OutboxProcessor] = {}

        if self.domain.has_outbox:
            _wire_outbox_processors(self)
        else:
            logger.debug("engine.outbox_disabled")

        self._dlq_maintenance = self._build_dlq_maintenance()

    def _build_dlq_maintenance(self) -> DLQMaintenanceTask | None:
        """Return the DLQ maintenance task.

        Returns ``None`` when the task is off or when it fails to build.

        Raises:
            ConfigurationError: ``[server.dlq]`` is invalid, or it is enabled, and the
                domain is not initialized or no configured broker supports
                dead-letter queues.
        """
        # Both checks stay outside the ``try``, so an invalid setting stops the
        # engine.
        if not _dlq_maintenance_enabled(self.domain):
            return None

        self._require_dlq_capable_broker(self.domain.config["server"]["dlq"]["enabled"])

        try:
            return DLQMaintenanceTask(self)
        # The import of the callback's module can raise any error. DLQ
        # maintenance is optional, so the engine starts without it.
        except Exception:
            logger.exception("engine.dlq_maintenance_init_skipped")
            return None

    def _require_dlq_capable_broker(self, enabled: Any) -> None:
        """Raise ``ConfigurationError`` when no broker supports dead-letter queues.

        When brokers are configured, the message shows an ``enabled`` value that is
        not a boolean. When the domain is not initialized, the message asks for
        ``domain.init()``.
        """
        # ``domain.init()`` rejects a config with no broker, so an empty registry
        # means that it has not run.
        if not self.domain.brokers:
            raise ConfigurationError(
                "[server.dlq] is enabled, but the domain has no brokers yet. "
                "Call `domain.init()` before you create the engine."
            )

        if self._has_dlq_capable_broker():
            return

        broker_names = ", ".join(f"'{name}'" for name in self.domain.brokers)
        message = (
            "[server.dlq] is enabled, but no configured broker supports "
            f"dead-letter queues. Configured brokers: {broker_names}. "
            "Set 'enabled = false' under [server.dlq], or configure a broker "
            "that supports dead-letter queues, such as 'inline' or 'redis'."
        )
        if not isinstance(enabled, bool):
            message += (
                f" The value of 'enabled' is {enabled!r}, which is not a boolean. "
                "Any non-empty string counts as enabled."
            )
        raise ConfigurationError(message)

    def _has_dlq_capable_broker(self) -> bool:
        for broker in self.domain.brokers.values():
            if BrokerCapabilities.DEAD_LETTER_QUEUE in broker.capabilities:
                return True
        return False

    @property
    def subscription_factory(self) -> SubscriptionFactory:
        """Return the factory that builds this engine's subscriptions."""
        return self._subscription_factory

    @property
    def subscriptions(self) -> "Mapping[str, BaseSubscription]":
        """Return the event-store subscriptions, keyed by subscription key.

        Tooling such as ``protean eventstore dlq replay`` reads the wired handlers
        here without running the engine. A command stream's handler is a
        ``CommandDispatcher``, and any other stream's is the handler class. Broker
        subscriptions are not included. The view follows the live dict and rejects
        writes.
        """
        return MappingProxyType(self._subscriptions)

    def _register_handler_subscriptions(self) -> None:
        """Register a subscription for every registered handler."""
        for handler_name, handler_record in self.domain.registry.event_handlers.items():
            handler_cls = handler_record.cls
            stream_category = self._infer_stream_category(handler_cls)

            self._subscriptions[handler_name] = (
                self._subscription_factory.create_subscription(
                    handler=handler_cls,
                    stream_category=stream_category,
                )
            )
            logger.debug(
                f"Registered subscription for event handler '{handler_name}' "
                f"on stream '{stream_category}'"
            )

        _register_command_subscriptions(self)

        for handler_name, handler_record in self.domain.registry.projectors.items():
            handler_cls = handler_record.cls

            for stream_category in handler_cls.meta_.stream_categories:
                subscription_key = f"{handler_name}-{stream_category}"

                self._subscriptions[subscription_key] = (
                    self._subscription_factory.create_subscription(
                        handler=handler_cls,
                        stream_category=stream_category,
                    )
                )
                logger.debug(
                    f"Registered subscription for projector '{handler_name}' "
                    f"on stream '{stream_category}'"
                )

        _register_process_manager_subscriptions(self)

    def _is_partitioned_process_manager(self, pm_cls: type[BaseProcessManager]) -> bool:
        """Return True when a process manager runs on one partitioned subscription.

        The subscription factory makes the same check. A process manager with
        ``sequential_by`` reads partition streams only when the default broker
        advertises ``STREAM_PARTITIONING``. The inline broker ignores the option, and
        the process manager keeps one subscription per category (ADR-0028,
        decision 8).
        """
        if not getattr(pm_cls.meta_, "sequential_by", None):
            return False
        if not pm_cls.meta_.stream_categories:
            return False
        return broker_supports_partitioning(self.domain)

    def _infer_stream_category(
        self, handler_cls: type[BaseCommandHandler | BaseEventHandler]
    ) -> str:
        """Return the stream category a handler reads from.

        The handler's own ``stream_category`` option wins. Without it, the
        stream category of its ``part_of`` aggregate is used.

        Raises:
            ValueError: If the handler has no ``meta_``, or neither the handler
                nor its ``part_of`` aggregate gives a stream category.
        """
        meta = getattr(handler_cls, "meta_", None)
        if meta is None:
            raise ValueError(
                f"Handler '{handler_cls.__name__}' has no meta_ attribute. "
                f"Cannot infer stream category."
            )

        stream_category: str | None = getattr(meta, "stream_category", None)
        if stream_category:
            return stream_category

        part_of = getattr(meta, "part_of", None)
        if part_of:
            aggregate_meta = getattr(part_of, "meta_", None)
            if aggregate_meta:
                aggregate_stream: str | None = getattr(
                    aggregate_meta, "stream_category", None
                )
                if aggregate_stream:
                    return aggregate_stream

        raise ValueError(
            f"Cannot infer stream category for handler '{handler_cls.__name__}'. "
            f"Either set 'stream_category' on the handler or associate it with an "
            f"aggregate using 'part_of'."
        )

    _ENGINE_GAUGES_KEY = "_otel_engine_gauges_registered"

    def _register_engine_gauges(self) -> None:
        """Register the engine's OTEL gauges once per meter provider.

        A second engine on the same domain, in tests or after a reload, finds a flag
        on the domain and skips the registration. The meter then raises no
        duplicate-instrument warnings.
        """
        if getattr(self.domain, self._ENGINE_GAUGES_KEY, False):
            return

        meter = get_meter(self.domain)

        meter.create_observable_gauge(
            "protean.engine.up",
            callbacks=[self._observe_engine_up],
            description="1 when engine is running, 0 when shutting down",
        )
        meter.create_observable_gauge(
            "protean.engine.uptime_seconds",
            callbacks=[self._observe_uptime],
            description="Engine uptime in seconds",
            unit="s",
        )
        meter.create_observable_gauge(
            "protean.engine.active_subscriptions",
            callbacks=[self._observe_active_subscriptions],
            description="Number of active subscriptions",
            unit="{subscription}",
        )

        setattr(self.domain, self._ENGINE_GAUGES_KEY, True)

    def _observe_engine_up(self, options: object = None) -> list[Any]:
        return [create_observation(0 if self.shutting_down else 1)]

    def _observe_uptime(self, options: object = None) -> list[Any]:
        return [create_observation(time.monotonic() - self._start_time)]

    def _observe_active_subscriptions(self, options: object = None) -> list[Any]:
        count = len(self._subscriptions) + len(self._broker_subscriptions)
        return [create_observation(count)]

    @contextlib.contextmanager
    def batch_in_flight(self) -> Iterator[None]:
        """Count a message batch as in flight while the block runs.

        A subscription wraps each read and the processing of what it read in
        this block. The count drops when the block exits, on an exception or a
        cancellation as well, so :attr:`batches_drained` cannot stay False.
        """
        self._batches_in_flight += 1
        try:
            yield
        finally:
            self._batches_in_flight -= 1

    @property
    def batches_drained(self) -> bool:
        """True when no subscription has a batch read or in processing."""
        return self._batches_in_flight == 0

    @property
    def reclaim_idle_ms(self) -> int:
        """``reclaim_idle_seconds`` in whole milliseconds, rounded up.

        Never below 1, so a positive setting under one millisecond does not
        become 0 ms, which claims every pending entry however recently read.
        """
        return max(1, math.ceil(self.reclaim_idle_seconds * 1000))

    async def handle_broker_message(
        self,
        subscriber_cls: type[BaseSubscriber],
        message: dict[str, Any],
        *,
        message_id: str | None = None,
        stream: str | None = None,
        worker_id: str | None = None,
    ) -> bool:
        """Pass a message received from the broker to its subscriber.

        Args:
            subscriber_cls: The subscriber class registered for the broker stream.
            message: The message as the broker delivered it, decoded to a dict.
            message_id: The broker-assigned message id.
            stream: The broker stream the message came from.
            worker_id: The id of the worker that read the message. The method does
                not read it.

        Returns:
            True if the subscriber processed the message, False if it raised.
        """
        with _mark_serving(), self.domain.domain_context():
            # Subscribers, and the commands they dispatch, read this message context,
            # so they join the same tracing as internal handlers. Each command the
            # subscriber dispatches inherits ``causation_id = message_id``.
            if message_id is not None and stream is not None:
                correlation_id = _extract_correlation_id(message)

                # The engine prefers the source event's message id in the payload to
                # the broker delivery id. A delivery id, such as the Redis Stream
                # timestamp ``1734567890-0``, is broker-specific and matches no event
                # store record. With the source id, downstream commands carry the
                # right ``causation_id`` across domains.
                source_id = extract_payload_message_id(message) or message_id

                g.message_in_context = Message(
                    data=message,
                    metadata=Metadata(
                        headers=MessageHeaders(id=source_id, stream=stream),
                        domain=DomainMeta(
                            kind="BROKER_MESSAGE",
                            correlation_id=correlation_id,
                        ),
                    ),
                )

            try:
                dispatch_to_subscriber(subscriber_cls, message)

                logger.debug(
                    "broker.message_processed",
                    extra={"subscriber": subscriber_cls.__name__},
                )
                return True
            # A failing subscriber must not stop the engine. The engine logs the error
            # and returns False.
            except Exception as exc:
                logger.exception(
                    "broker.message_failed",
                    extra={"subscriber": subscriber_cls.__name__},
                )
                try:
                    subscriber_cls.handle_error(exc, message)
                # A failing error handler must not stop the engine, so the error is
                # logged.
                except Exception:
                    logger.exception("broker.error_handler_failed")
                return False
            finally:
                g.pop("message_in_context", None)

    async def handle_message(
        self,
        handler_cls: type[BaseCommandHandler | BaseEventHandler],
        message: Message,
        worker_id: str | None = None,
    ) -> bool:
        """Run *handler_cls* on *message* inside the message's domain context.

        Args:
            handler_cls: The handler class, or a ``CommandDispatcher`` for a command
                stream.
            message: The message the subscription read.
            worker_id: The id of the worker, recorded in traces and spans.

        Returns:
            True if the message was processed successfully or skipped as an expired
            command, False if any step of handling the message raised an
            ``Exception``.
        """
        # Enrichers added context values, such as ``tenant_id`` and ``user_id``, when
        # the message was raised. Handlers see the same values.
        extensions = {}
        if message.metadata and message.metadata.extensions:
            extensions = message.metadata.extensions

        with _mark_serving(), self.domain.domain_context(**extensions):
            # Later processes read the metadata from this context and carry it
            # forward.
            g.message_in_context = message

            # The except block reads these, so they need values before anything can
            # raise.
            labels = _MessageLabels()
            handler_name = "unknown"
            start_time = time.monotonic()

            try:
                assert message.metadata is not None, "Message metadata cannot be None"

                labels = _message_labels(message.metadata)
                handler_name = _resolved_handler_name(handler_cls, message)

                if _skip_expired_command(
                    self, message.metadata.headers, labels, handler_name, worker_id
                ):
                    return True

                # The trace carries the payload for the lifecycle view.
                self.emitter.emit(
                    event="handler.started",
                    stream=labels.stream,
                    message_id=labels.message_id,
                    message_type=labels.message_type,
                    handler=handler_name,
                    payload=message.data,
                    worker_id=worker_id,
                    correlation_id=labels.correlation_id,
                    causation_id=labels.causation_id,
                )

                start_time = time.monotonic()

                _handle_in_span(
                    self, handler_cls, message, labels, handler_name, worker_id
                )

                duration_ms = (time.monotonic() - start_time) * 1000
                _report_handler_completed(
                    self, handler_cls, labels, handler_name, worker_id, duration_ms
                )
                return True
            except Exception as exc:
                duration_ms = (time.monotonic() - start_time) * 1000
                logger.exception(
                    "engine.message_failed",
                    extra={
                        "message_type": labels.message_type,
                        "message_id": labels.message_id[:8],
                        "handler": handler_name,
                        "duration_ms": round(duration_ms, 1),
                    },
                )
                _report_handler_failure(
                    self,
                    handler_cls,
                    message,
                    exc,
                    labels,
                    handler_name,
                    worker_id,
                    duration_ms,
                )
                return False
            finally:
                g.pop("message_in_context", None)

    def _setup_signal_handlers(self) -> None:
        """Install the shutdown signal handlers for the platform.

        On Unix-like systems the engine uses the loop's ``add_signal_handler``, which
        integrates with the event loop. Windows has no ``add_signal_handler``, so the
        engine uses ``signal.signal`` there.
        """
        signals = (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)

        if platform.system() == "Windows" or not hasattr(
            self.loop, "add_signal_handler"
        ):
            _install_process_signal_handlers(self, signals)
        else:
            _install_loop_signal_handlers(self, signals)

    def _cleanup_signal_handlers(self) -> None:
        if platform.system() == "Windows" or not hasattr(
            self.loop, "add_signal_handler"
        ):
            for sig, original_handler in self._original_signal_handlers.items():
                with contextlib.suppress(OSError, ValueError):
                    signal.signal(sig, original_handler)
        else:
            signals = (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)
            for s in signals:
                with contextlib.suppress(OSError, ValueError):
                    self.loop.remove_signal_handler(s)

    @staticmethod
    def _on_health_server_done(task: "asyncio.Task[Any]") -> None:
        """Log unhandled exceptions from the health server startup task."""
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.warning("Health check server task failed: %s", exc)

    async def _wait_for_test_mode_idle(self, timeout: float) -> bool:
        """Return whether the engine goes idle within *timeout* seconds in test mode."""
        deadline = self.loop.time() + timeout
        while True:
            await asyncio.sleep(TEST_MODE_IDLE_CHECK_INTERVAL)
            if self._test_mode_idle():
                return True
            if self.loop.time() >= deadline:
                return False

    def _test_mode_idle(self) -> bool:
        """Return whether every subscription has run out of work (test mode).

        The engine is idle when every poll loop has started an empty tick after the
        end of the last tick that found work, in any loop. A handler raises a new
        message inside a tick that found work. The loop that consumes that message
        must then tick once more before the engine is idle.
        """
        if self.shutting_down:
            return False
        loops = [
            *self._subscriptions.values(),
            *self._broker_subscriptions.values(),
            *self._outbox_processors.values(),
        ]
        if not all(getattr(loop, "reports_idle", False) for loop in loops):
            return False
        idle_starts = [loop.last_idle_tick_started for loop in loops]
        if any(started is None for started in idle_starts):
            return False
        last_work = max(
            (
                loop.last_work_tick_finished
                for loop in loops
                if loop.last_work_tick_finished is not None
            ),
            default=None,
        )
        return last_work is None or all(
            started is not None and started > last_work for started in idle_starts
        )

    async def shutdown(
        self, signal: "signal.Signals | int | None" = None, exit_code: int = 0
    ) -> None:
        """Stop the engine and close the domain's infrastructure.

        The steps run in this order:

        1. Stop the health server, so probes fail at once.
        2. Tell every subscription to stop accepting new messages.
        3. Wait up to ``drain_timeout`` for in-flight tasks, then cancel the rest.
        4. Write each event-store subscription's read position.
        5. Close the event store, brokers, caches and providers.
        6. Remove the signal handlers and stop the event loop.

        Args:
            signal: The signal that started the shutdown, if any.
            exit_code: The exit code the engine reports.
        """
        self.shutting_down = True

        try:
            logger.info(
                "engine.shutting_down",
                extra={"signal": _signal_name(signal)},
            )

            self.exit_code = exit_code

            await self._health_server.stop()

            # Each subscription sets ``keep_going=False`` and runs its backend's
            # cleanup, such as writing its read position.
            await _stop_components(self)
            logger.info("engine.subscriptions_stopped")

            await _drain_tasks(self)

            # ``_stop_components`` wrote each read position before the in-flight
            # batch finished. A handler that completed since then moved the position
            # in memory only. Without this second write, a restart handles those
            # messages again.
            await self._write_store_positions()

            try:
                self.domain._close_adapters()
            # Shutdown must finish even when closing fails, so the error is logged.
            except Exception:
                logger.exception("engine.cleanup_failed")

            self._cleanup_signal_handlers()
        finally:
            self.loop.stop()

    async def _write_store_positions(self) -> None:
        """Write each event-store subscription's read position.

        A failed write is logged and does not raise.
        """
        store_subscriptions = [
            subscription
            for subscription in self._subscriptions.values()
            if isinstance(subscription, EventStoreSubscription)
        ]
        results = await asyncio.gather(
            *(
                subscription.update_current_position_to_store()
                for subscription in store_subscriptions
            ),
            return_exceptions=True,
        )
        for subscription, result in zip(store_subscriptions, results, strict=True):
            if isinstance(result, BaseException):
                logger.error(
                    "engine.position_write_failed",
                    extra={"subscriber": subscription.subscriber_name},
                    exc_info=result,
                )

    def _reconcile_outbox_on_startup(self) -> int:
        """Create the outbox rows that a crash left missing (ADR-0015).

        The sweep covers events of event-sourced aggregates whose relational outbox
        commit failed. Those events are durable in the event store. The sweep
        repairs no events of state-based aggregates. It reads nothing when no
        event-sourced aggregate is on the provider. Otherwise it reads the ``limit``
        window and repairs every event in it that is missing its row. A failure here
        must never block the engine from starting.

        With ``server --workers N`` the sweep runs once per worker. It can run beside
        another sweep, and beside a live unit of work that has appended its events
        and not yet saved their outbox rows.
        :func:`~protean.utils.outbox.reconcile_outbox` states what holds on each
        provider.

        Returns:
            The number of rows repaired.
        """
        if not self.domain.has_outbox:
            return 0
        try:
            from protean.utils.outbox import reconcile_outbox  # noqa: PLC0415

            repaired = reconcile_outbox(self.domain)
            if repaired:
                logger.info("engine.outbox_reconciled", extra={"rows": repaired})
            return repaired
        except Exception:
            logger.warning("engine.outbox_reconcile_failed", exc_info=True)
            return 0

    def run(self) -> None:
        """Start every registered subscription and block until the engine stops.

        Runs until a shutdown signal arrives. In test mode, it instead returns
        once the subscriptions run out of work, including messages that
        handlers raise along the way, or after a fixed cycle limit. Before
        returning, it stops all subscriptions and closes the engine's event
        loop.

        When there are no subscriptions, broker subscriptions or outbox
        processors, it returns at once without starting anything, and the event
        loop stays open.

        An unhandled exception in a subscription is logged and shuts the engine
        down with exit code 1. It is not raised to the caller.
        """
        asyncio.set_event_loop(self.loop)

        logger.debug("engine.starting")

        self._setup_signal_handlers()

        self.loop.set_exception_handler(_loop_exception_handler(self))

        self._reconcile_outbox_on_startup()

        if (
            len(self._subscriptions) == 0
            and len(self._broker_subscriptions) == 0
            and len(self._outbox_processors) == 0
        ):
            logger.warning("engine.no_subscriptions")
            return

        if not self.test_mode:
            health_task = self.loop.create_task(self._health_server.start())
            health_task.set_name("health-server")
            health_task.add_done_callback(self._on_health_server_done)

        all_tasks = _start_component_tasks(self)

        try:
            if self.test_mode:
                self.loop.run_until_complete(_run_test_cycles(self, all_tasks))
                self.loop.run_until_complete(self.shutdown())
            else:
                logger.info(
                    "engine.started",
                    extra={
                        "subscription_count": len(self._subscriptions),
                        "broker_subscription_count": len(self._broker_subscriptions),
                        "outbox_enabled": bool(self._outbox_processors),
                    },
                )
                self.loop.run_forever()
        finally:
            # The signal handlers go before the loop closes.
            self._cleanup_signal_handlers()

            if not self.loop.is_running():
                self.loop.close()
            logger.info("engine.stopped")


def _wire_broker_subscriptions(engine: Engine) -> None:
    """Create a broker subscription for each registered subscriber."""
    for (
        subscriber_name,
        subscriber_record,
    ) in engine.domain.registry.subscribers.items():
        subscriber_cls = subscriber_record.cls
        broker_name = subscriber_cls.meta_.broker
        broker = engine.domain.brokers[broker_name]
        stream = subscriber_cls.meta_.stream
        engine._broker_subscriptions[subscriber_name] = BrokerSubscription(
            engine,
            broker,
            stream,
            subscriber_cls,
        )


def _wire_outbox_processors(engine: Engine) -> None:
    """Create the outbox processors and check every outbox repository.

    Raises:
        ValueError: The outbox broker or an external broker is not configured.
        ConfigurationError: A provider reports no outbox table.
    """
    logger.debug("engine.outbox_initializing")
    outbox_config = engine.domain.config.get("outbox", {})
    broker_provider_name = outbox_config.get("broker", "default")

    if broker_provider_name not in engine.domain.brokers:
        raise ValueError(
            f"Broker provider '{broker_provider_name}' not configured in domain"
        )

    tick_settings = {
        "messages_per_tick": outbox_config.get("messages_per_tick", 10),
        "tick_interval": outbox_config.get("tick_interval", 1),
        "max_tick_interval": outbox_config.get("max_tick_interval"),
    }
    logger.debug(
        "engine.outbox_config",
        extra={
            "batch_size": tick_settings["messages_per_tick"],
            "interval_s": tick_settings["tick_interval"],
            "max_interval_s": tick_settings["max_tick_interval"],
        },
    )

    outbox_providers = _outbox_provider_names(engine.domain)
    for database_provider_name in outbox_providers:
        processor_name = (
            f"outbox-processor-{database_provider_name}-to-{broker_provider_name}"
        )
        logger.debug(
            "engine.creating_outbox_processor",
            extra={"processor": processor_name},
        )
        engine._outbox_processors[processor_name] = OutboxProcessor(
            engine,
            database_provider_name,
            broker_provider_name,
            **tick_settings,
        )

    external_brokers: list[str] = outbox_config.get("external_brokers", [])
    for ext_broker_name in external_brokers:
        _wire_external_outbox_processors(
            engine, ext_broker_name, outbox_providers, tick_settings
        )

    for provider_name, outbox_repo in engine.domain._outbox_repos.items():
        _check_outbox_repo(provider_name, outbox_repo, outbox_providers)


def _wire_external_outbox_processors(
    engine: Engine,
    ext_broker_name: str,
    outbox_providers: list[str],
    tick_settings: dict[str, Any],
) -> None:
    """Create an external outbox processor per provider for one external broker."""
    if ext_broker_name not in engine.domain.brokers:
        raise ValueError(
            f"External broker '{ext_broker_name}' configured in "
            f"outbox.external_brokers but not found in domain "
            f"broker configuration"
        )
    for database_provider_name in outbox_providers:
        processor_name = (
            f"outbox-processor-{database_provider_name}-to-{ext_broker_name}-external"
        )
        logger.debug(
            "engine.creating_external_outbox_processor",
            extra={"processor": processor_name},
        )
        engine._outbox_processors[processor_name] = OutboxProcessor(
            engine,
            database_provider_name,
            ext_broker_name,
            **tick_settings,
            is_external=True,
        )


def _check_outbox_repo(
    provider_name: str, outbox_repo: Any, outbox_providers: list[str]
) -> None:
    """Check a provider's outbox table, and warn about rows no processor publishes.

    Any error from building the DAO or from querying the store reaches the caller
    unchanged.

    Raises:
        ConfigurationError: The store reports no outbox table for the provider.
    """
    if not outbox_repo._dao.has_table():
        raise ConfigurationError(
            f"Outbox table not found for provider '{provider_name}'. "
            "Run 'protean db setup' to create it, or 'protean db migrate' and "
            "'protean db upgrade' on a database under migrations."
        )
    if provider_name in outbox_providers:
        return
    # An earlier deploy can leave rows here, from before the last aggregate on this
    # provider moved away. No processor publishes them now.
    try:
        unpublished = outbox_repo._dao.query.filter(
            status__in=[
                OutboxStatus.PENDING.value,
                OutboxStatus.PROCESSING.value,
                OutboxStatus.FAILED.value,
                OutboxStatus.ABANDONED.value,
            ]
        ).count()
    # The probe is diagnostic only. A provider that no aggregate uses must not stop
    # the engine from starting.
    except Exception:
        logger.warning(
            "engine.outbox_leftover_probe_failed",
            extra={"provider": provider_name},
            exc_info=True,
        )
        return
    if unpublished:
        logger.warning(
            "engine.outbox_rows_without_processor",
            extra={
                "provider": provider_name,
                "unpublished": unpublished,
            },
        )


def _register_command_subscriptions(engine: Engine) -> None:
    """Register one command dispatcher subscription per command stream category."""
    # With one subscription per stream category, exactly one subscription reads each
    # command message.
    handlers_by_stream = defaultdict(list)
    for handler_record in engine.domain.registry.command_handlers.values():
        handler_cls = handler_record.cls
        stream_category = engine._infer_stream_category(handler_cls)
        handlers_by_stream[stream_category].append(handler_cls)

    for stream_category, handler_classes in handlers_by_stream.items():
        handler_map = {}
        handler_names = []
        for handler_cls in handler_classes:
            handler_names.append(handler_cls.__name__)
            for command_type in handler_cls._handlers:
                if command_type != "$any":
                    handler_map[command_type] = handler_cls

        dispatcher = CommandDispatcher(stream_category, handler_map, handler_classes[0])

        subscription_key = f"commands:{stream_category}"
        engine._subscriptions[subscription_key] = (
            engine._subscription_factory.create_subscription(
                handler=dispatcher,
                stream_category=stream_category,
            )
        )
        logger.debug(
            f"Registered command subscription on stream '{stream_category}' "
            f"with handlers: {', '.join(handler_names)}"
        )


def _register_process_manager_subscriptions(engine: Engine) -> None:
    """Register the subscriptions of every process manager."""
    # A process manager gets one subscription per stream category, except a
    # ``sequential_by`` one. That one leases by a correlation value that spans every
    # category it subscribes to (ADR-0028, decision 2). It therefore gets one
    # partitioned subscription across its categories. With one subscription per
    # category, two instances could each own a different category's partition for the
    # same correlation value, and process that instance's events concurrently.
    for pm_name, pm_record in engine.domain.registry.process_managers.items():
        pm_cls = pm_record.cls

        if engine._is_partitioned_process_manager(pm_cls):
            subscription_key = f"{pm_name}-partitioned"
            engine._subscriptions[subscription_key] = (
                engine._subscription_factory.create_partitioned_pm_subscription(pm_cls)
            )
            logger.debug(
                f"Registered partitioned subscription for process manager "
                f"'{pm_name}' across streams "
                f"{list(pm_cls.meta_.stream_categories)}"
            )
            continue

        for stream_category in pm_cls.meta_.stream_categories:
            subscription_key = f"{pm_name}-{stream_category}"

            engine._subscriptions[subscription_key] = (
                engine._subscription_factory.create_subscription(
                    handler=pm_cls,
                    stream_category=stream_category,
                )
            )
            logger.debug(
                f"Registered subscription for process manager '{pm_name}' "
                f"on stream '{stream_category}'"
            )


class _MessageLabels(NamedTuple):
    """The message fields ``handle_message`` logs, traces and emits."""

    message_id: str = "unknown"
    message_type: str = "unknown"
    stream: str = "unknown"
    correlation_id: str | None = None
    causation_id: str | None = None


def _message_labels(metadata: Metadata) -> _MessageLabels:
    return _MessageLabels(
        message_id=metadata.headers.id or "unknown",
        message_type=metadata.headers.type or "unknown",
        stream=(metadata.domain.stream_category if metadata.domain else None)
        or "unknown",
        correlation_id=metadata.domain.correlation_id if metadata.domain else None,
        causation_id=metadata.domain.causation_id if metadata.domain else None,
    )


def _resolved_handler_name(
    handler_cls: type[BaseCommandHandler | BaseEventHandler], message: Message
) -> str:
    """Return the name of the handler that will handle ``message``."""
    # A ``CommandDispatcher`` resolves the handler registered for the command.
    if hasattr(handler_cls, "resolve_handler"):
        resolved = handler_cls.resolve_handler(message)
        return resolved.__name__ if resolved else handler_cls.__name__
    return handler_cls.__name__


def _skip_expired_command(
    engine: Engine,
    headers: MessageHeaders | None,
    labels: _MessageLabels,
    handler_name: str,
    worker_id: str | None,
) -> bool:
    """Report a command whose deadline passed and return whether it was skipped."""
    # A command can reach its deadline while it waits in the queue. The engine then
    # skips it. The message is acknowledged and the read position advances, so the
    # command is never retried. A retry would only expire again. Expiry is expected
    # operational behaviour and no handler failure, so it bypasses ``handle_error``
    # and the recovery path. Events carry no deadline, so they are never skipped.
    if not headers or not headers.is_expired():
        return False
    # ``is_expired()`` is True only when a deadline is set. The guard only narrows
    # the Optional for the type checkers.
    deadline_iso = headers.deadline.isoformat() if headers.deadline else None
    get_domain_metrics(engine.domain).command_expired.add(
        1, {"command_type": labels.message_type}
    )
    logger.info(
        "engine.command_expired",
        extra={
            "message_type": labels.message_type,
            "message_id": labels.message_id[:8],
            "handler": handler_name,
            "deadline": deadline_iso,
        },
    )
    engine.emitter.emit(
        event="handler.skipped",
        stream=labels.stream,
        message_id=labels.message_id,
        message_type=labels.message_type,
        status="expired",
        handler=handler_name,
        metadata={
            "reason": "deadline_exceeded",
            "deadline": deadline_iso,
        },
        worker_id=worker_id,
        correlation_id=labels.correlation_id,
        causation_id=labels.causation_id,
    )
    return True


def _handle_in_span(
    engine: Engine,
    handler_cls: type[BaseCommandHandler | BaseEventHandler],
    message: Message,
    labels: _MessageLabels,
    handler_name: str,
    worker_id: str | None,
) -> None:
    """Run the handler inside a ``protean.engine.handle_message`` span.

    A handler exception marks the span failed and is re-raised.
    """
    assert message.metadata is not None, "Message metadata cannot be None"
    tracer = get_tracer(engine.domain)

    # The incoming traceparent becomes the parent context, so the processing span
    # joins the distributed trace.
    parent_ctx = None
    if message.metadata and message.metadata.headers:
        parent_ctx = extract_context_from_traceparent(
            message.metadata.headers.traceparent
        )

    with tracer.start_as_current_span(
        "protean.engine.handle_message",
        context=parent_ctx,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        span.set_attribute("protean.handler.name", handler_name)
        span.set_attribute("protean.message.type", labels.message_type)
        span.set_attribute("protean.message.id", labels.message_id)
        span.set_attribute("protean.stream_category", labels.stream)
        if worker_id:
            span.set_attribute("protean.worker_id", worker_id)

        subscription_type = _subscription_type(handler_cls)
        if subscription_type is not None:
            span.set_attribute("protean.subscription_type", subscription_type)

        try:
            # ``UoW.commit()`` tags outbox records with the priority in this context.
            # An async command has lost its original ``processing_priority()``
            # context, so the engine rebuilds it from the message metadata.
            msg_priority = 0
            if message.metadata.domain:
                msg_priority = getattr(message.metadata.domain, "priority", 0)
            with processing_priority(msg_priority):
                handler_cls._handle(message)
        except Exception as exc:
            set_span_error(span, exc)
            raise


def _subscription_type(
    handler_cls: type[BaseCommandHandler | BaseEventHandler],
) -> str | None:
    """Return the kind of subscription a handler runs under, for the span."""
    if hasattr(handler_cls, "resolve_handler"):
        return "command_dispatcher"
    if issubclass(handler_cls, BaseProcessManager):
        return "process_manager"
    if issubclass(handler_cls, BaseEventHandler):
        return "event_handler"
    if issubclass(handler_cls, BaseCommandHandler):
        return "command_handler"
    return None


def _report_handler_completed(
    engine: Engine,
    handler_cls: type[BaseCommandHandler | BaseEventHandler],
    labels: _MessageLabels,
    handler_name: str,
    worker_id: str | None,
    duration_ms: float,
) -> None:
    """Log a handled message and emit its completion traces."""
    logger.debug(
        "engine.message_processed",
        extra={
            "message_type": labels.message_type,
            "message_id": labels.message_id[:8],
            "handler": handler_name,
            "duration_ms": round(duration_ms, 1),
        },
    )

    engine.emitter.emit(
        event="handler.completed",
        stream=labels.stream,
        message_id=labels.message_id,
        message_type=labels.message_type,
        handler=handler_name,
        duration_ms=round(duration_ms, 2),
        worker_id=worker_id,
        correlation_id=labels.correlation_id,
        causation_id=labels.causation_id,
    )

    # A command stream's handler is a ``CommandDispatcher`` instance, and
    # ``issubclass()`` on an instance raises ``TypeError``. The outer except would
    # catch it and turn a succeeded command into a False return.
    if isinstance(handler_cls, type) and issubclass(handler_cls, BaseProcessManager):
        engine.emitter.emit(
            event="pm.transition",
            stream=labels.stream,
            message_id=labels.message_id,
            message_type=labels.message_type,
            handler=handler_name,
            metadata={
                "pm_type": handler_cls.__name__,
                "pm_stream_category": getattr(
                    handler_cls.meta_, "stream_category", None
                ),
            },
            duration_ms=round(duration_ms, 2),
            worker_id=worker_id,
            correlation_id=labels.correlation_id,
            causation_id=labels.causation_id,
        )


def _report_handler_failure(
    engine: Engine,
    handler_cls: type[BaseCommandHandler | BaseEventHandler],
    message: Message,
    exc: Exception,
    labels: _MessageLabels,
    handler_name: str,
    worker_id: str | None,
    duration_ms: float,
) -> None:
    """Emit a failed message's trace and call the handler's error hook."""
    engine.emitter.emit(
        event="handler.failed",
        stream=labels.stream,
        message_id=labels.message_id,
        message_type=labels.message_type,
        status="error",
        handler=handler_name,
        duration_ms=round(duration_ms, 2),
        error=describe_exception(exc),
        worker_id=worker_id,
        correlation_id=labels.correlation_id,
        causation_id=labels.causation_id,
    )

    try:
        handler_cls.handle_error(exc, message)
    # A failing error handler must not stop the engine, so the error is logged.
    except Exception:
        logger.exception("engine.error_handler_failed")


def _install_process_signal_handlers(
    engine: Engine, signals: tuple[signal.Signals, ...]
) -> None:
    """Install shutdown handlers with ``signal.signal``.

    Used when the loop has no ``add_signal_handler``, as on Windows.
    """

    def _signal_handler(sig: int, frame: Any = None) -> None:
        if not engine.shutting_down and engine.loop.is_running():
            asyncio.run_coroutine_threadsafe(engine.shutdown(signal=sig), engine.loop)

    logger.debug(
        "Using signal.signal() for signal handling (Windows or unsupported platform)"
    )
    for s in signals:
        try:
            engine._original_signal_handlers[s] = signal.signal(s, _signal_handler)
        except (OSError, ValueError) as e:
            # Not every platform has every signal.
            logger.debug(f"Signal {s} not available on this platform: {e}")


def _install_loop_signal_handlers(
    engine: Engine, signals: tuple[signal.Signals, ...]
) -> None:
    """Install shutdown handlers with ``loop.add_signal_handler`` (Unix-like)."""
    logger.debug("Using asyncio.add_signal_handler() for signal handling (Unix-like)")
    for s in signals:
        try:
            # ``call_soon_threadsafe`` creates the shutdown task in the loop's
            # context, so the task starts even when a signal context calls the
            # handler.
            def _handle_signal(sig: signal.Signals = s) -> None:
                if not engine.shutting_down:
                    engine.loop.call_soon_threadsafe(
                        lambda: asyncio.create_task(engine.shutdown(signal=sig))
                    )

            engine.loop.add_signal_handler(s, _handle_signal)
        except (OSError, ValueError) as e:
            # Not every platform has every signal.
            logger.debug(f"Signal {s} not available on this platform: {e}")


def _signal_name(sig: signal.Signals | int | None) -> str | None:
    """Return the name of the signal that started a shutdown, for the log."""
    return sig.name if isinstance(sig, Signals) else str(sig) if sig else None


async def _stop_components(engine: Engine) -> None:
    """Stop every subscription, outbox processor and the DLQ task together."""
    subscription_shutdown_coros = [
        subscription.shutdown() for _, subscription in engine._subscriptions.items()
    ]
    subscription_shutdown_coros.extend(
        subscription.shutdown()
        for _, subscription in engine._broker_subscriptions.items()
    )
    subscription_shutdown_coros.extend(
        processor.shutdown() for _, processor in engine._outbox_processors.items()
    )
    if engine._dlq_maintenance is not None:
        subscription_shutdown_coros.append(engine._dlq_maintenance.shutdown())

    await asyncio.gather(*subscription_shutdown_coros, return_exceptions=True)


async def _drain_tasks(engine: Engine) -> None:
    """Wait up to ``drain_timeout`` for the other tasks, then cancel the rest."""
    tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    if not tasks:
        return
    logger.debug("engine.draining_tasks", extra={"count": len(tasks)})
    done, pending = await asyncio.wait(tasks, timeout=engine.drain_timeout)

    # Python warns "Task exception was never retrieved" for a task whose exception
    # nobody reads, so the loop reads each one.
    for task in done:
        if task.done() and not task.cancelled() and task.exception():
            logger.debug(
                "Task %s raised during shutdown: %s",
                task.get_name(),
                task.exception(),
            )

    if pending:
        logger.debug(
            "engine.cancelling_tasks",
            extra={"count": len(pending)},
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)


def _loop_exception_handler(
    engine: Engine,
) -> Callable[[asyncio.AbstractEventLoop, dict[str, Any]], None]:
    """Build the event-loop exception handler that shuts the engine down."""

    def _handle_exception(
        loop: asyncio.AbstractEventLoop, context: dict[str, Any]
    ) -> None:
        exc = context.get("exception")

        if exc is not None:
            logger.error(
                "engine.unhandled_exception",
                exc_info=(type(exc), exc, exc.__traceback__),
            )
            logger.info("engine.shutting_down")
            if loop.is_running() and not engine.shutting_down:
                # The handler sets the flag before the shutdown task starts. A second
                # exception then starts no second shutdown.
                engine.shutting_down = True
                engine._shutdown_task = asyncio.create_task(
                    engine.shutdown(exit_code=1)
                )
            # The handler does not re-raise, so the shutdown task can let in-flight
            # tasks finish.
        else:
            logger.error(
                "engine.unhandled_exception",
                extra={"error": context.get("message", "unknown")},
            )

    return _handle_exception


def _start_component_tasks(engine: Engine) -> list[asyncio.Task[Any]]:
    """Start a named task for every subscription, outbox processor and the DLQ task."""
    tasks = []
    for name, subscription in engine._subscriptions.items():
        task = engine.loop.create_task(subscription.start())
        task.set_name(f"subscription-{name}")
        tasks.append(task)
        logger.info("engine.subscription_started", extra={"subscription": name})

    for name, broker_subscription in engine._broker_subscriptions.items():
        task = engine.loop.create_task(broker_subscription.start())
        task.set_name(f"broker-{name}")
        tasks.append(task)
        logger.info("engine.broker_subscription_started", extra={"subscription": name})

    for name, processor in engine._outbox_processors.items():
        task = engine.loop.create_task(processor.start())
        task.set_name(f"outbox-{name}")
        tasks.append(task)
        logger.info("engine.outbox_processor_started", extra={"processor": name})

    if engine._dlq_maintenance is not None:
        task = engine.loop.create_task(engine._dlq_maintenance.start())
        task.set_name("dlq-maintenance")
        tasks.append(task)
        logger.info("engine.dlq_maintenance_started")

    return tasks


async def _run_test_cycles(engine: Engine, all_tasks: list[asyncio.Task[Any]]) -> None:
    """Let the started tasks run until the engine is idle, then cancel them."""
    # The cycles repeat until every poll loop has run out of work. A multi-step flow,
    # where a handler raises a message that another handler consumes, then settles
    # before shutdown. A cycle ends early once the engine is idle.
    #
    # A subscription may be unable to report idleness, or keep finding work. The
    # cycles then stop after ``min_cycles`` once the ``start()`` tasks are done. They
    # wait up to ``max_cycles`` for a ``start()`` that is still running, which is 50
    # cycles of 100 ms or 5 seconds.
    min_cycles = 10
    max_cycles = 50
    for cycle in range(max_cycles):
        logger.debug(f"Test mode cycle {cycle + 1}/{max_cycles}")
        idle = await engine._wait_for_test_mode_idle(0.1)

        if all(t.done() for t in all_tasks) and (idle or cycle >= min_cycles):
            logger.debug("All tasks completed")
            break

    for task in all_tasks:
        if not task.done():
            task.cancel()

    await asyncio.gather(*all_tasks, return_exceptions=True)
