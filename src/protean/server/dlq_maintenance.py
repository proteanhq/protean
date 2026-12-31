"""Engine task that trims dead-letter queues and alerts on their depth."""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from protean.exceptions import ConfigurationError
from protean.port.broker import BrokerCapabilities
from protean.utils import FALSY_FLAG_SPELLINGS, TRUTHY_FLAG_SPELLINGS
from protean.utils.dlq import collect_dlq_stream_brokers
from protean.utils.telemetry import get_domain_metrics

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.infra.broker import Broker
    from protean.server.engine import Engine

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _DLQSettings:
    retention_hours: int
    alert_threshold: int
    check_interval_seconds: int
    alert_callback: str | None


def _dlq_table(domain: Domain) -> dict[str, Any]:
    table = domain.config.get("server", {}).get("dlq", {})
    if not isinstance(table, dict):
        raise ConfigurationError(f"[server.dlq] must be a table, got {table!r}")
    return table


def _checked_whole_number(key: str, value: Any) -> int:
    """Return ``value`` as an ``int`` of at least 1.

    Accepts a string that holds a whole number, because a ``${VAR}`` in
    ``domain.toml`` arrives as a string.

    Raises:
        ConfigurationError: ``value`` is not a positive whole number.
    """
    number = 0
    if isinstance(value, (int, float, str)) and not isinstance(value, bool):
        # ``int()`` raises ``OverflowError`` for an infinite float.
        with contextlib.suppress(ValueError, OverflowError):
            number = int(value)
    is_fraction = isinstance(value, float) and number != value
    if number < 1 or is_fraction:
        raise ConfigurationError(
            f"server.dlq.{key} must be a positive whole number, got {value!r}"
        )
    return number


def _checked_enabled(value: Any) -> bool:
    """Return the ``enabled`` value as a ``bool``.

    Accepts the shared flag spellings in any letter case, with or without
    surrounding whitespace, because a ``${VAR}`` in ``domain.toml`` arrives as a
    string. The empty string reads as ``False``.

    Raises:
        ConfigurationError: ``value`` is not a boolean or an accepted spelling.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        spelling = value.strip().lower()
        if spelling in TRUTHY_FLAG_SPELLINGS:
            return True
        if spelling in FALSY_FLAG_SPELLINGS:
            return False
    accepted = ", ".join(
        repr(spelling)
        for spelling in sorted(TRUTHY_FLAG_SPELLINGS)
        + sorted(FALSY_FLAG_SPELLINGS - {""})
    )
    raise ConfigurationError(
        f"server.dlq.enabled must be a boolean, got {value!r}. "
        f"Accepted string spellings: {accepted}, and the empty string, "
        "which reads as false."
    )


def _dlq_settings(domain: Domain) -> _DLQSettings:
    """Return the checked ``[server.dlq]`` values, whatever ``enabled`` holds.

    Raises:
        ConfigurationError: The section is not a table, or a value is invalid.
    """
    table = _dlq_table(domain)
    alert_callback = table.get("alert_callback")
    if alert_callback is not None and not isinstance(alert_callback, str):
        raise ConfigurationError(
            f"server.dlq.alert_callback must be a dotted import path, "
            f"got {alert_callback!r}"
        )
    return _DLQSettings(
        retention_hours=_checked_whole_number(
            "retention_hours", table.get("retention_hours", 168)
        ),
        alert_threshold=_checked_whole_number(
            "alert_threshold", table.get("alert_threshold", 100)
        ),
        check_interval_seconds=_checked_whole_number(
            "check_interval_seconds", table.get("check_interval_seconds", 60)
        ),
        alert_callback=alert_callback,
    )


def _dlq_maintenance_enabled(domain: Domain) -> bool:
    """Return whether ``[server.dlq]`` turns the maintenance task on.

    Checks the other values only when the task is on.

    Raises:
        ConfigurationError: The section is not a table, ``enabled`` is invalid, or
            the task is on and another value is invalid.
    """
    if not _checked_enabled(_dlq_table(domain).get("enabled", False)):
        return False
    _dlq_settings(domain)
    return True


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

    Each cycle works on the broker that holds each DLQ. It deletes the entries
    older than the retention period through the broker's ``dlq_trim()``. A DLQ on a
    broker without the ``DEAD_LETTER_QUEUE`` capability is skipped. When a DLQ holds
    at least the alert threshold, the cycle logs a warning and calls the alert
    callback. The ``[server.dlq]`` config section sets the defaults. A subscription's
    ``dlq_retention_hours`` and ``dlq_alert_threshold`` override the defaults for its
    ``dlq_stream``. Its backfill DLQ uses the defaults.

    Args:
        engine: The engine that runs the task and holds the subscriptions.

    Raises:
        ConfigurationError: ``[server.dlq]`` is not a table, or holds an invalid
            value.
    """

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.domain: Domain = engine.domain
        self.keep_going = True

        settings = _dlq_settings(self.domain)
        self.retention_hours: int = settings.retention_hours
        self.alert_threshold: int = settings.alert_threshold
        self.alert_callback = _resolve_callback(settings.alert_callback)
        self.check_interval: int = settings.check_interval_seconds

        self._dlq_stream_brokers: list[tuple[str, str]] = collect_dlq_stream_brokers(
            self.domain
        )

        self._per_sub_retention: dict[tuple[str, str], int] = {}
        self._per_sub_threshold: dict[tuple[str, str], int] = {}
        self._build_per_subscription_overrides()

    @property
    def subscriber_name(self) -> str:
        """Name that identifies the task."""
        return "dlq-maintenance"

    def _build_per_subscription_overrides(self) -> None:
        """Index each subscription's DLQ overrides by DLQ stream and broker name."""
        for subscription in self.engine._subscriptions.values():
            config = getattr(subscription, "config", None)
            if config is None:
                continue
            dlq_stream = getattr(subscription, "dlq_stream", None)
            if dlq_stream is None:
                continue
            # Subscribers, which can name another broker, are in
            # ``engine._broker_subscriptions``.
            key = (dlq_stream, "default")
            if config.dlq_retention_hours is not None:
                self._per_sub_retention[key] = config.dlq_retention_hours
            if config.dlq_alert_threshold is not None:
                self._per_sub_threshold[key] = config.dlq_alert_threshold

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
        metrics = get_domain_metrics(self.domain)

        for key in self._dlq_stream_brokers:
            dlq_stream, broker_name = key
            try:
                broker = self.domain.brokers[broker_name]
                if BrokerCapabilities.DEAD_LETTER_QUEUE not in broker.capabilities:
                    continue

                retention = self._per_sub_retention.get(key, self.retention_hours)
                threshold = self._per_sub_threshold.get(key, self.alert_threshold)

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
