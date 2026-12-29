"""Run one scenario on one backend, in a process of its own."""

from __future__ import annotations

import logging
import os
import tempfile
import time
import traceback
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import redis
import sqlalchemy

from protean import Domain
from protean.server import tracing

from . import analyze, at_rest, measure, scenarios


def _use_private_servers(backend: str, urls: dict[str, str], workdir: str) -> Any:
    """Point the scenarios at a database only this process uses."""
    name = f"perf_audit_{os.getpid()}"
    scenarios.URLS.update(urls, workdir=workdir, domain=f"PerfAudit{os.getpid()}")
    # Every domain on a Redis server shares one trace stream by default.
    tracing.TRACE_STREAM = f"perf-audit:traces:{os.getpid()}"
    if backend != "postgresql":
        return None
    admin = sqlalchemy.create_engine(urls["postgresql"], isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(sqlalchemy.text(f"CREATE DATABASE {name}"))
    base = sqlalchemy.make_url(urls["postgresql"]).set(database=name)
    scenarios.URLS["postgresql"] = base.render_as_string(hide_password=False)
    return admin, name


def _clean(private: Any) -> None:
    if private:
        admin, name = private
        with admin.connect() as connection:
            connection.execute(sqlalchemy.text(f"DROP DATABASE {name} WITH (FORCE)"))
        admin.dispose()


def _clean_redis(uses_redis: bool) -> None:
    if not uses_redis:
        return
    client = redis.Redis.from_url(scenarios.URLS["redis"])
    pattern = f"*[Pp]erf*[Aa]udit*{os.getpid()}*"
    for key in client.scan_iter(match=pattern):
        client.delete(key)


@contextmanager
def _private(backend: str, urls: dict[str, str], redis: bool) -> Iterator[None]:
    """Give the block a database, a directory and Redis keys no one else uses."""
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    private = None
    with tempfile.TemporaryDirectory(prefix="perf-audit-") as workdir:
        try:
            private = _use_private_servers(backend, urls, workdir)
            yield
        finally:
            _clean_redis(redis)
            _clean(private)


def run_at_rest(backend: str, stream: bool, urls: dict[str, str]) -> dict[str, Any]:
    """Return what an idle engine on *backend* sends, or the error."""
    source = "Redis streams" if stream else "the event store"
    out: dict[str, Any] = {
        "at_rest": True,
        "scenario": f"Engine at rest, reading {source}",
        "backend": backend,
    }
    started = time.monotonic()
    try:
        with _private(backend, urls, stream):
            out |= at_rest.run(backend, out["scenario"], stream=stream)
    except Exception:  # noqa: BLE001 - one broken scenario must not stop the rest
        out["error"] = traceback.format_exc(limit=-4)
    out["seconds"] = round(time.monotonic() - started, 1)
    return out


def run(index: int, backend: str, urls: dict[str, str]) -> dict[str, Any]:
    """Return the findings, or the error, of scenario *index* on *backend*."""
    spec = scenarios.SCENARIOS[index]
    out: dict[str, Any] = {
        "scenario": f"{spec.name}, by {spec.axis}",
        "backend": backend,
        "expect": spec.expect,
        "sizes": list(spec.sizes),
    }
    started = time.monotonic()
    try:
        with _private(backend, urls, spec.redis):
            out |= _measure(spec, backend, out["scenario"])
    except Exception:  # noqa: BLE001 - one broken scenario must not stop the rest
        out["error"] = traceback.format_exc(limit=-4)
    out["seconds"] = round(time.monotonic() - started, 1)
    return out


def _measure(spec: scenarios.Scenario, backend: str, label: str) -> dict[str, Any]:
    run = analyze.Run(label, backend, list(spec.sizes), [])
    cpu: list[float] = []
    wall: list[float] = []
    findings: list[analyze.Finding] = []
    for size in spec.sizes:
        domain, operation = spec.build(backend, size)
        with domain.domain_context():
            # Two unmeasured runs fill the caches a running application has.
            for _ in range(2):
                operation.run(operation.prepare())
            run.traces.append(_trace(operation))
            if not spec.engine:
                busy, real = _times(operation)
                cpu.append(busy)
                wall.append(real)
            findings += _at_one_size(spec, run, domain, operation)
    findings += analyze.growth(run, spec.expect, exact=not spec.engine)
    findings += analyze.statements(run)
    if spec.needs and backend != "memory":
        findings += analyze.over_budget(run, spec.needs)
    if cpu:
        findings += analyze.hidden_growth(run, cpu)
    if cpu and backend == "memory":
        findings += analyze.waits(run, cpu, wall)
    findings += _incomplete(spec, run)
    return {
        "lines": [trace.lines for trace in run.traces],
        "statements": [len(trace.io) for trace in run.traces],
        "cpu_us": [round(seconds * 1e6, 1) for seconds in cpu],
        "hot": analyze.hot_functions(run.traces[-1]),
        "findings": [finding.as_dict() for finding in findings],
    }


def _at_one_size(
    spec: scenarios.Scenario,
    run: analyze.Run,
    domain: Domain,
    operation: scenarios.Operation,
) -> list[analyze.Finding]:
    """Return the findings that need one size: the first, the second or the last."""
    position = len(run.traces)
    if position == 1 and spec.pure:
        return _left_behind(run, operation)
    if position == 2 and not spec.engine and not spec.startup:
        return _repeats(run, operation)
    if position == len(run.sizes) and run.backend == "postgresql":
        return analyze.index_gaps(run, domain.databases["default"]._adapter._engine)
    return []


def _trace(
    operation: scenarios.Operation, *, keep_calls: bool = False
) -> measure.Trace:
    given = operation.prepare()
    return measure.trace(lambda: operation.run(given), keep_calls=keep_calls)


def _repeats(run: analyze.Run, operation: scenarios.Operation) -> list[analyze.Finding]:
    first = _trace(operation, keep_calls=True)
    second = _trace(operation, keep_calls=True)
    given = operation.prepare()
    inside = measure.trace(
        lambda: operation.run(given), keep_calls=True, by_content=True
    )
    return [
        *analyze.repeats(run, second, measure.repeated_work(first, second)),
        *analyze.same_work(run, inside, measure.done_twice(inside)),
    ]


def _left_behind(
    run: analyze.Run, operation: scenarios.Operation
) -> list[analyze.Finding]:
    rates = measure.retained(lambda: operation.run(operation.prepare()))
    return [
        run.finding("left behind", name, f"{rate:.1f} objects per call", 0.0)
        for name, rate in rates.items()
    ] + [
        run.finding("cache never read", name, "every call adds an entry", 0.0)
        for name in measure.dead_caches(lambda: operation.run(operation.prepare()))
    ]


def _incomplete(spec: scenarios.Scenario, run: analyze.Run) -> list[analyze.Finding]:
    """Return a finding when the operation drops items at a larger size.

    A default limit or a batch size shows only above it, so this size is above
    the limits Protean uses.
    """
    size = scenarios.COMPLETE_AT
    domain, operation = spec.build(run.backend, size)
    if operation.handled is None:
        return []
    with domain.domain_context():
        handled = operation.handled(operation.run(operation.prepare()))
    if handled == size:
        return []
    detail = f"handles {handled} of {size} items and raises no error"
    return [
        run.finding("items missing", run.label, detail, 1.0, size=size, handled=handled)
    ]


def _times(operation: scenarios.Operation) -> tuple[float, float]:
    """Return the lowest CPU time and the lowest elapsed time over many runs."""
    busy: list[float] = []
    real: list[float] = []
    # ``prepare`` can cost far more than the operation, so the wait has a limit.
    give_up = time.monotonic() + 1.0
    while len(busy) < 3 or (
        sum(busy) < 0.1 and len(busy) < 200 and time.monotonic() < give_up
    ):
        given = operation.prepare()
        cpu, clock = time.thread_time(), time.perf_counter()
        operation.run(given)
        busy.append(time.thread_time() - cpu)
        real.append(time.perf_counter() - clock)
    return min(busy), min(real)
