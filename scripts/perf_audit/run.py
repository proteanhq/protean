"""Run one scenario on one backend, in a process of its own."""

from __future__ import annotations

import logging
import time
import traceback
import warnings
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import redis
import sqlalchemy

from protean import Domain
from protean.server import tracing

from . import analyze, at_rest, measure, scenarios


@dataclass
class Place:
    """The servers one job may use, and the name that keeps its data apart."""

    urls: dict[str, str]
    workdir: str
    # Digits only, because Protean changes the case of a domain name in its keys.
    token: str

    @property
    def database(self) -> str:
        return f"perf_audit_{self.token}"

    def use(self) -> None:
        """Point the scenarios at names and files that only this job uses."""
        # An empty config file stops the search for one in the parent folders.
        (Path(self.workdir) / "domain.toml").touch()
        names = {"workdir": self.workdir, "domain": f"PerfAudit{self.token}"}
        scenarios.URLS.update({**self.urls, **names})
        # Every domain on a Redis server shares one trace stream by default.
        tracing.TRACE_STREAM = f"perf-audit:traces:{self.token}"


@contextmanager
def _admin(server: str) -> Iterator[Any]:
    engine = sqlalchemy.create_engine(server, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            yield connection
    finally:
        engine.dispose()


@contextmanager
def _private_database(place: Place) -> Iterator[None]:
    server = place.urls["postgresql"]
    with _admin(server) as admin:
        admin.execute(sqlalchemy.text(f"CREATE DATABASE {place.database}"))
    url = sqlalchemy.make_url(server).set(database=place.database)
    scenarios.URLS["postgresql"] = url.render_as_string(hide_password=False)
    try:
        yield
    finally:
        remove_databases(server, place.token)


@contextmanager
def _private_keys(place: Place) -> Iterator[None]:
    try:
        yield
    finally:
        remove_keys(place.urls["redis"], place.token)


def remove_databases(server: str, token: str) -> None:
    """Drop the databases on *server* that jobs with this *token* created."""
    with _admin(server) as admin:
        names = admin.execute(sqlalchemy.text("SELECT datname FROM pg_database"))
        for name in names.scalars().all():
            if name.startswith(f"perf_audit_{token}"):
                admin.execute(sqlalchemy.text(f"DROP DATABASE {name} WITH (FORCE)"))


def remove_keys(server: str, token: str) -> None:
    """Delete the Redis keys on *server* that jobs with this *token* created."""
    client = redis.Redis.from_url(server)
    try:
        for key in client.scan_iter(match=f"*{token}*"):
            client.delete(key)
    finally:
        client.close()


@contextmanager
def private(backend: str, place: Place, *, uses_redis: bool) -> Iterator[None]:
    """Give the block a database and Redis keys that no other process uses."""
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    place.use()
    database = _private_database(place) if backend == "postgresql" else nullcontext()
    keys = _private_keys(place) if uses_redis else nullcontext()
    with database, keys:
        yield


def run_at_rest(place: Place, backend: str, stream: bool) -> dict[str, Any]:
    """Return what an idle engine on *backend* sends, or the error."""
    source = "Redis streams" if stream else "the event store"
    out: dict[str, Any] = {
        "at_rest": True,
        "scenario": f"Engine at rest, reading {source}",
        "backend": backend,
    }
    started = time.monotonic()
    try:
        with private(backend, place, uses_redis=stream):
            out |= at_rest.run(backend, out["scenario"], stream=stream)
    except Exception:  # noqa: BLE001 - one broken scenario must not stop the rest
        out["error"] = traceback.format_exc(limit=-4)
    out["seconds"] = round(time.monotonic() - started, 1)
    return out


def run(place: Place, backend: str, index: int) -> dict[str, Any]:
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
        with private(backend, place, uses_redis=spec.redis):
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
