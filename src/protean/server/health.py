"""HTTP server for the Engine's liveness, readiness and drain probes.

``POST /drainz`` stops the engine from taking new work. The process keeps running
until SIGTERM stops it. A caller posts to ``/drainz`` again until the ``drained``
field reads true, then sends SIGTERM.

Under ``protean server --workers N``, each worker runs its own health server, and
the probes need ``port_auto_increment = true``. With the default ``false``, only
the first worker binds the port, and the other workers run without probes.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
from collections import deque
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from protean.server.subscription.profiles import CircuitBreakerState
from protean.server.subscription_status import (
    SubscriptionStatus,
    collect_subscription_statuses,
)
from protean.utils.health import (
    STATUS_DEGRADED,
    STATUS_OK,
    STATUS_UNAVAILABLE,
    check_brokers,
    check_caches,
    check_event_store,
    check_providers,
)

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.server.engine import Engine

logger = logging.getLogger(__name__)

_MAX_PORT_ATTEMPTS = 100

# Each refresh queries the backend of every subscription: Redis XLEN and XINFO,
# event-store reads and outbox counts. This interval sets the load on those
# backends. Probes read the last refresh and never wait for one. The value
# equals ``_ScrapeCache(ttl_seconds=2.0)`` in ``server/observatory/metrics.py``.
# Keep the two values equal.
_SUBSCRIPTION_REFRESH_SECONDS = 2.0

# One missed refresh is normal timing jitter. Several in a row mean the
# collection has hung.
_STALE_AFTER_INTERVALS = 3

# Measured in samples, one per refresh.
_LAG_SAMPLE_WINDOW = 30

# Stream cursors and bookkeeping fields. They say where a subscription is. The
# readiness block reports only health.
_POSITION_FIELDS = (
    "current_position",
    "head_position",
    "consumer_count",
    "last_updated",
    "position_stream",
    "recovery_checkpoint_stream",
    "failed_positions_stream",
)


_REASONS = {
    200: "OK",
    404: "Not Found",
    405: "Method Not Allowed",
    503: "Service Unavailable",
}


def _json_response(status_code: int, body: dict[str, Any]) -> bytes:
    payload = json.dumps(body).encode("utf-8")
    reason = _REASONS.get(status_code, "Unknown")
    header = (
        f"HTTP/1.1 {status_code} {reason}\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\n"
        f"Connection: close\r\n"
        f"\r\n"
    )
    return header.encode("utf-8") + payload


def _parse_request_line(data: bytes) -> tuple[str, str]:
    first_line = data.split(b"\r\n", 1)[0].decode("utf-8", errors="replace")
    parts = first_line.split(" ")
    if len(parts) >= 2:
        return parts[0].upper(), parts[1]
    return "", ""


def _check_liveness(engine: Engine) -> dict[str, Any]:
    """Report the engine live, because this handler running proves the event loop responds."""
    return {
        "status": STATUS_OK,
        "checks": {
            "event_loop": "responsive",
        },
    }


class _SubscriptionBlockRefresher:
    """Keep the subscription block current in a background task.

    The readiness probe reads the block from memory and does no I/O.
    Collection queries Redis, the event store and the outbox. Any of them can
    be slow or hang. Kubernetes waits one second for a probe by default. A
    slower probe fails, and the load balancer stops routing to the pod. When
    a backend hangs, the block stops updating. The block then reports its age.
    """

    def __init__(
        self,
        engine: Engine,
        interval: float = _SUBSCRIPTION_REFRESH_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if interval <= 0:
            raise ValueError("interval must be positive")
        self._engine = engine
        self._interval = interval
        # Tests inject a clock to reach the staleness limit without patching
        # the clock the event loop runs on.
        self._clock = clock
        self._block: dict[str, Any] | None = None
        self._collected_at: float = 0.0
        self._task: asyncio.Task[None] | None = None
        # Each deque has a fixed maximum length. The refresher drops a name
        # when it leaves the block or its lag becomes unknown. This state never
        # grows with run time.
        self._samples: dict[str, deque[tuple[float, float]]] = {}

    @property
    def block(self) -> dict[str, Any]:
        """Return the last collected block from memory, with no I/O.

        The block is marked stale once refreshes stop. Reading it never raises.
        """
        if self._block is None:
            return {
                "total": _subscription_total(self._engine),
                "collection_pending": True,
                "details": [],
            }

        age = max(0.0, self._clock() - self._collected_at)
        if age <= self._interval * _STALE_AFTER_INTERVALS:
            return self._block

        # Refreshes have stopped. A hung backend is the most likely cause. An
        # old "lag: 0" would mislead, so the block reports its age.
        return {**self._block, "stale": True, "age_seconds": round(age, 3)}

    async def start(self) -> None:
        """Begin refreshing in the background."""
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        """Stop refreshing and wait for the background task to end."""
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    async def _refresh_once(self) -> None:
        try:
            block = await _snapshot_and_collect(self._engine)
        except asyncio.CancelledError:
            raise
        except Exception:
            # Keep serving the previous block and retry on the next tick. A
            # failed monitoring read must never stop the refresher.
            logger.debug("Subscription block refresh failed", exc_info=True)
            return

        self._annotate_lag_drain_rates(block)
        self._block = block
        self._collected_at = self._clock()

    def _annotate_lag_drain_rates(self, block: dict[str, Any]) -> None:
        """Set ``lag_drain_rate`` on each detail row of *block*, in place.

        The rate is the change in ``lag_seconds`` per second, fitted by least
        squares over the subscription's retained samples. It is negative while
        the backlog drains and positive while it grows. It is ``None`` until
        two samples exist. It is also ``None`` for a row with unknown
        ``lag_seconds``, from an unreachable backend or an unmatched breaker.
        An unknown lag also clears the subscription's samples, so one slope
        never spans the gap.

        This method computes the rate, because only the refresher keeps samples
        across refreshes. The one-shot collector ``_collect_subscription_health`` never sets
        ``lag_drain_rate``. The readiness probe reads the field from the block
        it already reads.
        """
        details = block.get("details")
        if not isinstance(details, list):
            return

        now = self._clock()
        present: set[str] = set()
        for detail in details:
            if not isinstance(detail, dict):
                # This runs outside the collector's exception guard. An
                # exception on a malformed row would end the refresh loop and
                # freeze the block.
                continue

            name = detail.get("name")
            if not isinstance(name, str):
                # Samples are keyed by name, so a row without one gets no rate.
                detail["lag_drain_rate"] = None
                continue

            present.add(name)

            lag_seconds = detail.get("lag_seconds")
            if not isinstance(lag_seconds, (int, float)):
                # A 0 sample here would later read as a real drained rate. The
                # samples also start over. A slope across the gap would spread
                # the change over the outage. It would show a trend that never
                # happened.
                self._samples.pop(name, None)
                detail["lag_drain_rate"] = None
                continue

            samples = self._samples.setdefault(name, deque(maxlen=_LAG_SAMPLE_WINDOW))
            samples.append((now, float(lag_seconds)))
            detail["lag_drain_rate"] = _lag_drain_rate(samples)

        # A row with unknown lag keeps its key in ``present``. Only
        # subscriptions that left the block lose their key.
        for dropped_name in self._samples.keys() - present:
            del self._samples[dropped_name]

    async def _run(self) -> None:
        while True:
            await self._refresh_once()
            await asyncio.sleep(self._interval)


def _lag_drain_rate(samples: deque[tuple[float, float]]) -> float | None:
    """Return the least-squares slope of ``lag_seconds`` over time, per second.

    Returns ``None`` with fewer than two samples, or when every sample has the
    same timestamp.
    """
    n = len(samples)
    if n < 2:
        return None

    mean_t = sum(t for t, _ in samples) / n
    mean_y = sum(y for _, y in samples) / n
    denominator = sum((t - mean_t) ** 2 for t, _ in samples)
    if denominator == 0:
        return None

    numerator = sum((t - mean_t) * (y - mean_y) for t, y in samples)
    return numerator / denominator


def _circuit_states(engine: Engine) -> dict[str, str]:
    """Map each engine subscription name to its circuit-breaker state, with no I/O.

    Only stream subscriptions carry a breaker, so a name missing from the map
    has no breaker. The map skips a ``circuit_state`` that is not a
    ``CircuitBreakerState``. A malformed subscription then cannot break the
    readiness probe.
    """
    states: dict[str, str] = {}
    for name, subscription in engine._subscriptions.items():
        state = getattr(subscription, "circuit_state", None)
        if isinstance(state, CircuitBreakerState):
            states[name] = state.value
    return states


def _collect_subscription_health(
    domain: Domain,
    total: int,
    breakers: dict[str, str],
) -> dict[str, Any]:
    """Collect subscription statuses into the readiness ``subscriptions`` block.

    Returns ``{"total": total, "details": [...]}``. Each detail row is a
    subscription status from
    :func:`~protean.server.subscription_status.collect_subscription_statuses`
    without its stream-position fields. A row gets ``circuit_state`` when
    *breakers* has an entry under its name. A breaker that matches no status
    still gets a row, with status ``"unknown"`` and every count ``None``.

    *total* is passed through as given, so it can differ from the number of
    detail rows.

    If building the block raises, returns
    ``{"total": total, "collection_error": True, "details": []}``.

    The call blocks, so run it in a worker thread.

    Args:
        domain: The domain whose subscription statuses are read.
        total: The engine's count of its live subscription objects.
        breakers: Circuit-breaker state by subscription name, read from the
            engine before the call.
    """
    try:
        statuses: list[SubscriptionStatus] = collect_subscription_statuses(domain)

        unmatched_breakers = dict(breakers)
        details: list[dict[str, Any]] = []
        for status in statuses:
            # The keys match SubscriptionStatus, so a row reads the same here
            # as in `protean subscriptions status` and the Observatory API.
            detail = status.to_dict()
            for field in _POSITION_FIELDS:
                detail.pop(field, None)

            breaker_state = unmatched_breakers.pop(status.name, None)
            if breaker_state is not None:
                detail["circuit_state"] = breaker_state
            details.append(detail)

        # A leftover breaker belongs to a live subscription that the status
        # collector names differently. The engine keys a ``sequential_by``
        # process manager as ``{name}-partitioned``, and the collector reports
        # it per stream category. The row stays so an operator looking for a
        # tripped breaker finds it. Each count is None because nothing is known
        # about the key, and a 0 would read as "no backlog".
        for name, breaker_state in unmatched_breakers.items():
            details.append(
                {
                    "name": name,
                    "handler_name": name,
                    "subscription_type": "unknown",
                    "stream_category": None,
                    "lag": None,
                    "lag_seconds": None,
                    "pending": None,
                    "dlq_depth": None,
                    "status": "unknown",
                    "circuit_state": breaker_state,
                }
            )
    except Exception:
        # Never let a monitoring read break the probe: readiness reflects
        # whether the engine can process messages, and it still can.  This
        # guards the whole build, not just the collection call — an exception
        # escaping here would reach the connection handler, which closes the
        # socket without writing a response, and an empty reply reads to
        # Kubernetes as a failed probe.
        logger.debug("Subscription status collection failed", exc_info=True)
        return {"total": total, "collection_error": True, "details": []}

    return {"total": total, "details": details}


def _subscription_total(engine: Engine) -> int:
    try:
        return (
            len(engine._subscriptions)
            + len(engine._broker_subscriptions)
            + len(engine._outbox_processors)
        )
    except Exception:  # A failed count must not fail the probe.
        logger.debug("Counting engine subscriptions failed", exc_info=True)
        return 0


async def _snapshot_and_collect(engine: Engine) -> dict[str, Any]:
    """Read the engine's subscriptions on the event loop, then collect their status in a worker thread.

    Another thread must not iterate the engine's dicts while the event loop
    changes them.
    """
    total = _subscription_total(engine)
    try:
        breakers = _circuit_states(engine)
    except Exception:
        logger.debug("Reading circuit-breaker state failed", exc_info=True)
        return {"total": total, "collection_error": True, "details": []}

    return await asyncio.to_thread(
        _collect_subscription_health, engine.domain, total, breakers
    )


async def _check_readiness(
    engine: Engine,
    subscriptions: dict[str, Any],
) -> dict[str, Any]:
    """Report whether the engine is ready to process messages.

    Shutdown, drain, providers, brokers, the event store and caches decide the
    verdict. The subscription block is reported and never changes it, because
    a backlog is no reason for Kubernetes to take a healthy pod out of service.

    Args:
        engine: The running engine to probe.
        subscriptions: The subscription block collected in the background, so
            the probe never waits on I/O.
    """
    checks: dict[str, Any] = {}
    all_ok = True

    if engine.shutting_down:
        return {
            "status": STATUS_UNAVAILABLE,
            "checks": {"shutting_down": True},
        }
    checks["shutting_down"] = False

    # A draining engine is healthy and should get no new requests, so readiness
    # fails and the load balancer stops routing to the pod. The payload differs
    # from the shutdown payload. An operator can then tell a draining pod from a
    # stopping one.
    if engine.draining:
        return {
            "status": STATUS_UNAVAILABLE,
            "checks": {"draining": True},
        }
    checks["draining"] = False

    domain = engine.domain

    provider_statuses, providers_ok = check_providers(domain)
    checks["providers"] = provider_statuses
    if not providers_ok:
        all_ok = False

    broker_statuses, brokers_ok = check_brokers(domain)
    checks["brokers"] = broker_statuses
    if not brokers_ok:
        all_ok = False

    es_status, es_ok = check_event_store(domain)
    checks["event_store"] = es_status
    if not es_ok:
        all_ok = False

    cache_statuses, caches_ok = check_caches(domain)
    checks["caches"] = cache_statuses
    if not caches_ok:
        all_ok = False

    checks["subscriptions"] = subscriptions

    status = STATUS_OK if all_ok else STATUS_DEGRADED
    return {"status": status, "checks": checks}


class HealthServer:
    """Serve the Engine's health probes over HTTP on the Engine's event loop.

    Args:
        engine: The engine to probe. The domain's ``[server.health]`` config
            sets whether and where the server listens.
    """

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._server: asyncio.AbstractServer | None = None
        self._subscriptions = _SubscriptionBlockRefresher(engine)

        try:
            health_config = engine.domain.config.get("server", {}).get("health", {})
        except (AttributeError, TypeError):
            health_config = {}
        self.enabled: bool = health_config.get("enabled", True)
        self.host: str = health_config.get("host", "127.0.0.1")
        self.port: int = health_config.get("port", 8080)
        self.port_auto_increment: bool = health_config.get("port_auto_increment", False)

    async def _handle_connection(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            data = await asyncio.wait_for(reader.read(4096), timeout=5.0)
            if not data:
                return

            method, path = _parse_request_line(data)

            if method == "POST" and path == "/drainz":
                # Checked before the 405 branch, which rejects every other
                # non-GET request. The flag is an attribute of this process's
                # Engine, so only this worker drains. Workers share no IPC (see
                # protean.server.supervisor), so under `--workers N` an
                # orchestrator must POST to every worker's health port. The pid
                # in the response tells the workers apart.
                self.engine.draining = True
                pid = os.getpid()
                logger.info("engine.drain_requested", extra={"pid": pid})
                writer.write(
                    _json_response(
                        200,
                        {
                            "status": "draining",
                            "pid": pid,
                            "drained": self.engine.batches_drained,
                        },
                    )
                )
            elif method != "GET":
                writer.write(_json_response(405, {"error": "Method Not Allowed"}))
            elif path in ("/healthz", "/livez"):
                result = _check_liveness(self.engine)
                writer.write(_json_response(200, result))
            elif path == "/readyz":
                result = await _check_readiness(self.engine, self._subscriptions.block)
                code = 200 if result["status"] == STATUS_OK else 503
                writer.write(_json_response(code, result))
            else:
                writer.write(_json_response(404, {"error": "Not Found"}))

            await writer.drain()
        except (TimeoutError, ConnectionResetError, BrokenPipeError):
            logger.debug("Health probe client disconnected", exc_info=True)
        except asyncio.CancelledError:
            raise
        except Exception:
            # An orchestrator cannot tell an empty reply from a dead process,
            # so a bug in building the response would take the pod out of
            # rotation. A 503 says "not ready". That is true, and the caller
            # can act on it.
            logger.warning("Health server connection error", exc_info=True)
            try:
                # The shutdown and drain responses use `unavailable`. Reusing
                # it here would read as "this pod is draining".
                writer.write(
                    _json_response(503, {"status": STATUS_DEGRADED, "checks": {}})
                )
                await writer.drain()
            except Exception as exc:  # noqa: BLE001 - the error above is logged; the client may be gone
                logger.debug("Could not send the 503 health reply: %r", exc)
        finally:
            with contextlib.suppress(OSError):
                writer.close()
                await writer.wait_closed()

    async def start(self) -> None:
        """Start the health server and the task that refreshes the subscription block.

        Without ``port_auto_increment``, the server tries only ``self.port``.
        With it, the server tries up to ``_MAX_PORT_ATTEMPTS`` consecutive ports
        from ``self.port``, so several engines can share a host. The server sets
        ``self.port`` to the port it binds. When no port binds, the server logs
        a warning and the engine runs without probes.
        """
        if not self.enabled:
            logger.debug("Health check server disabled by configuration")
            return

        start_port = self.port
        max_attempts = _MAX_PORT_ATTEMPTS if self.port_auto_increment else 1
        last_error: Exception | None = None

        for candidate in range(start_port, start_port + max_attempts):
            try:
                self._server = await asyncio.start_server(
                    self._handle_connection,
                    host=self.host,
                    port=candidate,
                )
            # OSError covers a taken port or a permission error. ValueError and
            # OverflowError mean the candidate passed port 65535.
            except (OSError, ValueError, OverflowError) as e:
                last_error = e
                continue

            # The OS picks the port when the configured port is 0.
            self.port = self._server.sockets[0].getsockname()[1]
            await self._subscriptions.start()
            logger.info(
                f"Health check server listening on http://{self.host}:{self.port}"
            )
            return

        attempted = (
            f"{start_port}-{start_port + max_attempts - 1}"
            if self.port_auto_increment
            else str(start_port)
        )
        logger.warning(
            f"Failed to start health check server on {self.host} (port {attempted}): "
            f"{last_error}. Engine will continue without health probes."
        )

    async def stop(self) -> None:
        """Stop the health server and the task that refreshes the subscription block.

        A collection already running in a worker thread runs to the end.
        ``asyncio.to_thread`` work cannot be cancelled. The refresher discards
        the result.
        """
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
            logger.info("Health check server stopped")
        await self._subscriptions.stop()
