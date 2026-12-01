"""Engine task that trims dead-letter queues and alerts on their depth."""

from __future__ import annotations

import asyncio
import importlib
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from protean.port.broker import BrokerCapabilities
from protean.utils.dlq import discover_subscriptions
from protean.utils.telemetry import get_domain_metrics

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.infra.broker import Broker
    from protean.server.engine import Engine
    from protean.utils.dlq import SubscriptionInfo

logger = logging.getLogger(__name__)


def _resolve_callback(dotted_path: str | None) -> Callable[..., Any] | None:
    """Import the callable at a dotted path such as ``myapp.alerts.notify``.

    Logs a warning and returns ``None`` when the path does not resolve to a
    callable. Returns ``None`` for an empty path.
    """
    if not dotted_path:
        return None
    module_path, _, attr_name = dotted_path.rpartition(".")
    if not module_path or not attr_name:
        logger.warning(
            "dlq.invalid_callback_path",
            extra={"path": dotted_path},
        )
        return None
    try:
        module = importlib.import_module(module_path)
        resolved: Callable[..., Any] = getattr(module, attr_name)
        if not callable(resolved):
            logger.warning(
                "dlq.callback_not_callable",
                extra={"path": dotted_path},
            )
            return None
        return resolved
    except (ImportError, AttributeError) as exc:
        logger.warning(
            "dlq.callback_import_failed",
            extra={"path": dotted_path, "error": str(exc)},
        )
        return None


def _retention_cutoff(hours: float) -> datetime:
    """Return the time ``hours`` before now, in UTC.

    Entries that failed before this time are past their retention window.
    The cutoff reads the wall clock, while a stream subscription stamps
    ``failed_at`` from ``domain.clock``, so a frozen domain clock moves the
    entries and not the cutoff.
    """
    return datetime.now(UTC) - timedelta(hours=hours)


class DLQMaintenanceTask:
    """Async engine task that maintains every dead-letter queue (DLQ) of the domain.

    Each cycle deletes the entries older than the retention period through the
    broker's ``dlq_trim()``. When a DLQ holds at least the alert threshold, the
    cycle logs a warning and calls the alert callback. The ``[server.dlq]``
    config section sets the defaults. A subscription's ``dlq_retention_hours``
    and ``dlq_alert_threshold`` override the defaults for its ``dlq_stream``.
    Its backfill DLQ uses the defaults.

    Args:
        engine: The engine that runs the task and holds the subscriptions.
    """

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.domain: Domain = engine.domain
        self.keep_going = True

        dlq_config = self.domain.config.get("server", {}).get("dlq", {})
        self.retention_hours: int = int(dlq_config.get("retention_hours", 168))
        self.alert_threshold: int = int(dlq_config.get("alert_threshold", 100))
        self.alert_callback = _resolve_callback(dlq_config.get("alert_callback"))
        self.check_interval: int = int(dlq_config.get("check_interval_seconds", 60))

        # Several handlers can share a stream category. Each DLQ stream is
        # listed once, so a cycle trims and checks it once.
        self._dlq_streams_unique: list[str] = self._collect_unique_dlq_streams()

        self._per_sub_retention: dict[str, int] = {}
        self._per_sub_threshold: dict[str, int] = {}
        self._build_per_subscription_overrides()

    @property
    def subscriber_name(self) -> str:
        """Name that identifies the task."""
        return "dlq-maintenance"

    def _collect_unique_dlq_streams(self) -> list[str]:
        seen: dict[str, None] = {}
        for sub_info in discover_subscriptions(self.domain):
            for stream in self._dlq_streams(sub_info):
                seen.setdefault(stream, None)
        return list(seen)

    def _build_per_subscription_overrides(self) -> None:
        """Index each subscription's DLQ overrides by DLQ stream name, once at init."""
        for subscription in self.engine._subscriptions.values():
            config = getattr(subscription, "config", None)
            if config is None:
                continue
            dlq_stream = getattr(subscription, "dlq_stream", None)
            if dlq_stream is None:
                continue
            if config.dlq_retention_hours is not None:
                self._per_sub_retention[dlq_stream] = config.dlq_retention_hours
            if config.dlq_alert_threshold is not None:
                self._per_sub_threshold[dlq_stream] = config.dlq_alert_threshold

    async def start(self) -> None:
        """Start the maintenance loop as a task on the engine's event loop."""
        logger.info("dlq_maintenance.started")
        loop_task = self.engine.loop.create_task(self._run())
        loop_task.set_name("dlq-maintenance-loop")

    async def _run(self) -> None:
        while self.keep_going and not self.engine.shutting_down:
            try:
                await asyncio.sleep(self.check_interval)
                if not self.keep_going or self.engine.shutting_down:
                    break
                with self.domain.domain_context():
                    await self._maintenance_cycle()
            except asyncio.CancelledError:
                break
            except Exception:  # One failed cycle must not stop the loop.
                logger.exception("dlq_maintenance.cycle_failed")

    async def _maintenance_cycle(self) -> None:
        broker = self._get_broker()
        if broker is None:
            return

        metrics = get_domain_metrics(self.domain)

        for dlq_stream in self._dlq_streams_unique:
            try:
                retention = self._per_sub_retention.get(
                    dlq_stream, self.retention_hours
                )
                threshold = self._per_sub_threshold.get(
                    dlq_stream, self.alert_threshold
                )

                # The trim and the depth query share one worker thread call to cut overhead.
                older_than = _retention_cutoff(retention)
                trimmed, depth = await asyncio.to_thread(
                    self._trim_and_depth, broker, dlq_stream, older_than
                )
                if trimmed > 0:
                    metrics.dlq_trimmed.add(trimmed, {"dlq_stream": dlq_stream})

                if depth >= threshold:
                    logger.warning(
                        "dlq_maintenance.threshold_exceeded",
                        extra={
                            "dlq_stream": dlq_stream,
                            "depth": depth,
                            "threshold": threshold,
                        },
                    )
                    metrics.dlq_alerts.add(1, {"dlq_stream": dlq_stream})
                    self._invoke_callback(dlq_stream, depth, threshold)
            except Exception:  # One failing DLQ stream must not skip the rest.
                logger.exception(
                    "dlq_maintenance.stream_maintenance_failed",
                    extra={"dlq_stream": dlq_stream},
                )

    @staticmethod
    def _trim_and_depth(
        broker: Broker, dlq_stream: str, older_than: datetime
    ) -> tuple[int, int]:
        trimmed = broker.dlq_trim(dlq_stream, older_than)
        depth = broker.dlq_depth(dlq_stream)
        return trimmed, depth

    def _get_broker(self) -> Broker | None:
        for broker in self.domain.brokers.values():
            if BrokerCapabilities.DEAD_LETTER_QUEUE in broker.capabilities:
                return broker
        return None

    @staticmethod
    def _dlq_streams(sub_info: SubscriptionInfo) -> list[str]:
        streams = [sub_info.dlq_stream]
        if sub_info.backfill_dlq_stream:
            streams.append(sub_info.backfill_dlq_stream)
        return streams

    def _invoke_callback(self, dlq_stream: str, depth: int, threshold: int) -> None:
        if self.alert_callback is None:
            return
        try:
            self.alert_callback(dlq_stream=dlq_stream, depth=depth, threshold=threshold)
        except Exception:  # A failing user callback must not stop maintenance.
            logger.exception(
                "dlq_maintenance.callback_failed",
                extra={"dlq_stream": dlq_stream},
            )

    async def shutdown(self) -> None:
        """Make the loop stop before its next cycle."""
        self.keep_going = False
        logger.info("dlq_maintenance.shutdown")
