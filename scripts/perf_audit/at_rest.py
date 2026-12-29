"""Run the engine with nothing to do, then one message at a time, then a failure.

A load test keeps every queue full, so it hides three costs: the statements an
idle engine sends, the wait before it notices a new message, and how long one
failing message holds up the next.
"""

from __future__ import annotations

import statistics
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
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
HELD_UP_MS = 500.0
GIVE_UP_SECONDS = 15.0


@dataclass
class _Seen:
    """What the sending thread observed."""

    sent: list[float] = field(default_factory=list)
    idle: list[measure.IO] = field(default_factory=list)
    held_up_ms: float = 0.0


class _Arrivals(list):
    """A list that notes when each item was added, and can refuse one item."""

    def __init__(self) -> None:
        super().__init__()
        self.times: list[float] = []
        self.refuse_next = False
        self.refused: Any = None

    def append(self, item: Any) -> None:
        if self.refuse_next:
            self.refuse_next, self.refused = False, item
        if item == self.refused:
            raise ValueError("the audit makes this message fail")
        self.times.append(time.perf_counter())
        super().append(item)


def _send_slowly(
    engine: Engine,
    domain: Domain,
    model: Any,
    arrivals: _Arrivals,
    log: list[measure.IO],
    seen: _Seen,
) -> None:
    """Wait out the idle time, send the messages, then stop the engine."""
    time.sleep(2.0)
    before = len(log)
    time.sleep(IDLE_SECONDS)
    seen.idle = log[before:]
    with domain.domain_context():
        for number in range(MESSAGES):
            domain.process(model.Place(name=f"order {number}"))
            seen.sent.append(time.perf_counter())
            time.sleep(GAP_SECONDS)
        time.sleep(1.0)
        handled = len(arrivals.times)
        arrivals.refuse_next = True
        domain.process(model.Place(name="this one fails"))
        time.sleep(GAP_SECONDS)
        domain.process(model.Place(name="behind it"))
        start = time.perf_counter()
        while (
            len(arrivals.times) == handled
            and time.perf_counter() - start < GIVE_UP_SECONDS
        ):
            time.sleep(0.005)
        seen.held_up_ms = 1000 * (time.perf_counter() - start)
    engine.loop.call_soon_threadsafe(lambda: engine.loop.create_task(engine.shutdown()))


def run(backend: str, label: str, *, stream: bool) -> dict[str, Any]:
    """Return the idle statement rate and the median delivery time."""
    arrivals = _Arrivals()
    domain, model = scenarios.listening(backend, arrivals, stream=stream)
    domain.config["server"]["health"]["enabled"] = False
    log: list[measure.IO] = []
    seen = _Seen()
    with domain.domain_context(), measure.observe_io(log):
        engine = Engine(domain)
        sender = threading.Thread(
            target=_send_slowly, args=(engine, domain, model, arrivals, log, seen)
        )
        sender.start()
        engine.run()
        sender.join()
    waits = [
        1000 * (end - start)
        for start, end in zip(seen.sent, arrivals.times, strict=False)
    ]
    rate = len(seen.idle) / IDLE_SECONDS
    delivery = statistics.median(waits) if waits else None
    return {
        "rate": rate,
        "delivery_ms": delivery,
        "held_up_ms": seen.held_up_ms,
        "findings": [
            f.as_dict() for f in _findings(label, backend, seen, rate, delivery)
        ],
    }


def _findings(
    label: str,
    backend: str,
    seen: _Seen,
    rate: float,
    delivery: float | None,
) -> list[Finding]:
    found = []
    if rate > QUIET_PER_SECOND:
        owners = [
            owner for owner, _ in Counter(io.owner for io in seen.idle).most_common()
        ]
        found.append(
            Finding(
                "busy at rest",
                label,
                f"sends {rate:.0f} statements a second with no message waiting, "
                f"mostly from {owners[0]}",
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
    if seen.held_up_ms > HELD_UP_MS:
        found.append(
            Finding(
                "held up by a failure",
                label,
                f"a message behind a failing one waits {seen.held_up_ms / 1000:.1f} s",
                label,
                backend,
                0.0,
                {"held_up_ms": seen.held_up_ms},
            )
        )
    return found
