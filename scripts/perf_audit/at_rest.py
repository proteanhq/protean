"""Run the engine with nothing to do, then with one message at a time.

A load test keeps every queue full, so it hides two costs: the statements an
idle engine sends, and the wait before it notices a new message.
"""

from __future__ import annotations

import statistics
import threading
import time
from typing import Any

from protean import Domain
from protean.server import Engine

from . import measure, scenarios
from .analyze import Finding

IDLE_SECONDS = 4.0
MESSAGES = 20
GAP_SECONDS = 0.1
# Both limits leave room for one subscription at the default poll interval.
QUIET_PER_SECOND = 10.0
SLOW_DELIVERY_MS = 100.0


def _send_slowly(
    engine: Engine, domain: Domain, model: Any, sent: list[float], log: list, idle: list
) -> None:
    """Wait out the idle time, send the messages, then stop the engine."""
    time.sleep(2.0)
    before = len(log)
    time.sleep(IDLE_SECONDS)
    idle.extend(log[before:])
    with domain.domain_context():
        for number in range(MESSAGES):
            domain.process(model.Place(name=f"order {number}"))
            sent.append(time.perf_counter())
            time.sleep(GAP_SECONDS)
    time.sleep(1.0)
    engine.loop.call_soon_threadsafe(lambda: engine.loop.create_task(engine.shutdown()))


class _Arrivals(list):
    """A list that notes when each item was added."""

    def __init__(self) -> None:
        super().__init__()
        self.times: list[float] = []

    def append(self, item: Any) -> None:
        self.times.append(time.perf_counter())
        super().append(item)


def run(backend: str, label: str, *, stream: bool) -> dict[str, Any]:
    """Return the idle statement rate and the median delivery time."""
    arrivals = _Arrivals()
    domain, model = scenarios.listening(backend, arrivals, stream=stream)
    domain.config["server"]["health"]["enabled"] = False
    log: list[measure.IO] = []
    idle: list[measure.IO] = []
    sent: list[float] = []
    with domain.domain_context(), measure.observe_io(log):
        engine = Engine(domain)
        sender = threading.Thread(
            target=_send_slowly, args=(engine, domain, model, sent, log, idle)
        )
        sender.start()
        engine.run()
        sender.join()
    waits = [1000 * (seen - at) for at, seen in zip(sent, arrivals.times, strict=False)]
    rate = len(idle) / IDLE_SECONDS
    delivery = statistics.median(waits) if waits else None
    return {
        "rate": rate,
        "delivery_ms": delivery,
        "findings": [
            f.as_dict() for f in _findings(label, backend, idle, rate, delivery)
        ],
    }


def _findings(
    label: str,
    backend: str,
    idle: list[measure.IO],
    rate: float,
    delivery: float | None,
) -> list[Finding]:
    found = []
    if rate > QUIET_PER_SECOND:
        owners = sorted({io.owner for io in idle})
        found.append(
            Finding(
                "busy at rest",
                label,
                f"sends {rate:.0f} statements a second with no message waiting",
                label,
                backend,
                0.0,
                {"rate": rate, "owners": owners},
            )
        )
    if delivery is None or delivery > SLOW_DELIVERY_MS:
        took = "never arrived" if delivery is None else f"took {delivery:.0f} ms"
        found.append(
            Finding(
                "slow at low load",
                label,
                f"a message sent to an idle engine {took} (median of {MESSAGES})",
                label,
                backend,
                0.0,
                {"delivery_ms": delivery},
            )
        )
    return found
