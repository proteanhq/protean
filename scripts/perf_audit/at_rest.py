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
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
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
    arrived: int = 0
    # None when the message never arrived.
    held_up_ms: float | None = None
    error: Exception | None = None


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
    domain: Domain,
    model: Any,
    arrivals: _Arrivals,
    log: list[measure.IO],
    seen: _Seen,
) -> None:
    """Wait out the idle time, send the messages, then send one that fails."""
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
        handled = seen.arrived = len(arrivals.times)
        arrivals.refuse_next = True
        domain.process(model.Place(name="this one fails"))
        time.sleep(GAP_SECONDS)
        domain.process(model.Place(name="behind it"))
        start = time.perf_counter()
        while time.perf_counter() - start < GIVE_UP_SECONDS:
            if len(arrivals.times) > handled:
                seen.held_up_ms = 1000 * (arrivals.times[-1] - start)
                return
            time.sleep(0.005)


def _send_and_stop(engine: Engine, seen: _Seen, send: Callable[[], None]) -> None:
    """Call *send*, then stop the engine, also after an error."""
    try:
        send()
    except Exception as error:  # noqa: BLE001 - raised again in the main thread
        seen.error = error
    finally:
        engine.loop.call_soon_threadsafe(
            lambda: engine.loop.create_task(engine.shutdown())
        )


def run(backend: str, label: str, *, stream: bool) -> dict[str, Any]:
    """Return the idle statement rate and the median delivery time."""
    arrivals = _Arrivals()
    domain, model = scenarios.listening(backend, arrivals, stream=stream)
    domain.config["server"]["health"]["enabled"] = False
    log: list[measure.IO] = []
    seen = _Seen()
    with domain.domain_context(), measure.observe_io(log):
        engine = Engine(domain)
        send = partial(_send_slowly, domain, model, arrivals, log, seen)
        sender = threading.Thread(target=_send_and_stop, args=(engine, seen, send))
        sender.start()
        engine.run()
        sender.join()
    if seen.error:
        raise seen.error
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
    if seen.arrived < MESSAGES:
        found.append(
            Finding(
                "items missing",
                label,
                f"handles {seen.arrived} of {MESSAGES} messages within a second",
                label,
                backend,
                1.0,
                {"arrived": seen.arrived},
            )
        )
    if delivery is not None and delivery > SLOW_DELIVERY_MS:
        found.append(
            Finding(
                "slow at low load",
                label,
                f"a message sent to an idle engine took {delivery:.0f} ms "
                f"(median of {MESSAGES})",
                label,
                backend,
                0.0,
                {"delivery_ms": delivery},
            )
        )
    held = seen.held_up_ms
    if held is None or held > HELD_UP_MS:
        wait = (
            f"did not arrive within {GIVE_UP_SECONDS:.0f} s"
            if held is None
            else f"waits {held / 1000:.1f} s"
        )
        found.append(
            Finding(
                "held up by a failure",
                label,
                f"a message behind a failing one {wait}",
                label,
                backend,
                0.0,
                {"held_up_ms": seen.held_up_ms},
            )
        )
    return found
