"""Turn the traces of one scenario into findings."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from itertools import pairwise
from typing import Any

from sqlalchemy import text as sql

from .measure import IO, Repeat, Trace, where

# A flat operation may run less than this many more lines for each added item.
FLAT_LINES_PER_ITEM = 1.0
# Cost that grows as size to the power 1.0 is linear.
LINEAR_POWER = 1.20
# A repeated call matters when it takes this share of the operation's lines.
REPEAT_SHARE = 0.02
# A call this short costs no less when its result is kept.
TRIVIAL_LINES = 3


@dataclass
class Finding:
    """One cause seen in one scenario."""

    kind: str
    cause: str
    detail: str
    scenario: str
    backend: str
    # How much of the operation the cause takes, from 0 to 1.
    share: float
    evidence: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Run:
    """The traces of one scenario on one backend, smallest size first."""

    label: str
    backend: str
    sizes: list[int]
    traces: list[Trace]

    def finding(
        self, kind: str, cause: str, detail: str, share: float, **evidence: Any
    ) -> Finding:
        return Finding(kind, cause, detail, self.label, self.backend, share, evidence)

    @property
    def last(self) -> list[IO]:
        return self.traces[-1].io

    def share(self, count: int) -> float:
        return count / max(1, len(self.last))


def power(sizes: list[int], costs: list[float]) -> float:
    """Return the power of the size that the last three costs grow with.

    The differences between sizes drop the fixed part of the cost, so
    ``1000 + n`` still reads as a power of 1. Costs that stop growing give 0. A
    cost that starts to grow at the last size gives infinity.
    """
    first = costs[-2] - costs[-3]
    second = costs[-1] - costs[-2]
    if second <= 0:
        return 0.0
    if first <= 0:
        return math.inf
    ratio = sizes[-1] / sizes[-2]
    return max(0.0, math.log(second / first, ratio))


def growth(run: Run, expect: str, *, exact: bool = True) -> list[Finding]:
    """Return the functions whose lines grow faster than the scenario expects.

    When the operation grows too fast and no function stands out, the operation
    itself is the finding. With ``exact=False`` the counts vary from run to run,
    so a small quadratic cost and a jump at the last size are left out.
    """
    totals = [trace.lines for trace in run.traces]
    added = totals[-1] - totals[0]
    if expect == "flat" and added < FLAT_LINES_PER_ITEM * run.sizes[-1]:
        return []
    flat = expect == "flat"
    kind = "grows with unrelated size" if flat else "grows faster than its input"
    limit = 0.5 if flat else LINEAR_POWER
    found = []

    def degree_of(series: list[int]) -> float:
        degree = power(run.sizes, [float(value) for value in series])
        return 0.0 if math.isinf(degree) and not exact else degree

    for code in run.traces[-1].by_owner:
        series = [trace.by_owner[code] for trace in run.traces]
        degree = degree_of(series)
        # A small quadratic cost matters, since it takes over at a larger size.
        steep = exact and degree >= 1.7 and series[-1] >= 4 * run.sizes[-1]
        small = series[-1] - series[0] <= 0.05 * added
        if degree <= limit or (small and not steep):
            continue
        detail = _speed(run, degree)
        found.append(
            run.finding(
                kind, where(code), detail, series[-1] / totals[-1], lines=series
            )
        )
    if not found and (degree := degree_of(totals)) > limit:
        detail = f"{_speed(run, degree)}, spread over many functions"
        found.append(run.finding(kind, run.label, detail, 1.0, lines=totals))
    return found


def _speed(run: Run, degree: float) -> str:
    if math.isinf(degree):
        return f"jumps at size {run.sizes[-1]}"
    return f"grows as size^{degree:.1f}"


def hidden_growth(run: Run, cpu: list[float]) -> list[Finding]:
    """Return CPU time growth that the executed lines do not explain."""
    per_line = [
        seconds / trace.lines for seconds, trace in zip(cpu, run.traces, strict=True)
    ]
    # Other work on the machine can double a time, so one high value is not enough.
    rising = all(low < high for low, high in pairwise(per_line))
    if not rising or per_line[-1] < 2.5 * per_line[0] or cpu[-1] < 1e-4:
        return []
    detail = (
        "CPU time grows faster than the lines and loop rounds, so look for work "
        "inside C code"
    )
    share = 1 - per_line[0] / per_line[-1]
    micros = [round(seconds * 1e6, 1) for seconds in cpu]
    return [run.finding("c-code growth", run.label, detail, share, cpu_us=micros)]


def waits(run: Run, cpu: list[float], wall: list[float]) -> list[Finding]:
    """Return a finding when an operation in memory waits for something.

    Nothing outside the process answers it, so the time that is not CPU time is
    a sleep or a lock.
    """
    waited = min(real - busy for real, busy in zip(wall, cpu, strict=True))
    if waited < 5e-4 or waited < 0.2 * wall[0]:
        return []
    detail = f"waits {1000 * waited:.1f} ms in every run without using the CPU"
    return [run.finding("waits", run.label, detail, waited / wall[0])]


def repeats(run: Run, trace: Trace, repeated: list[Repeat]) -> list[Finding]:
    """Return the calls that give the same result in every operation."""
    found = []
    for entry in repeated:
        share = entry.lines / trace.lines
        if share < REPEAT_SHARE or entry.lines <= TRIVIAL_LINES * entry.calls:
            continue
        detail = f"{entry.calls} calls gave the same result as in the operation before"
        if entry.returns_nothing:
            detail += ". It returns nothing, so check what it changes"
        caller = where(entry.caller) if entry.caller else "the operation"
        found.append(
            run.finding(
                "repeated work",
                where(entry.code),
                detail,
                share,
                called_from=caller,
                calls=entry.calls,
            )
        )
    return found


def same_work(run: Run, trace: Trace, repeated: list[Repeat]) -> list[Finding]:
    """Return the functions that did the same work twice inside one operation."""
    return [
        run.finding(
            "done twice",
            where(entry.code),
            f"{entry.calls} extra calls on an input already worked on",
            entry.lines / trace.lines,
            calls=entry.calls,
        )
        for entry in repeated
        if entry.lines >= REPEAT_SHARE * trace.lines
        and entry.lines > TRIVIAL_LINES * entry.calls
    ]


# --- statements --------------------------------------------------------------


def shape(io: IO) -> str:
    """Return the statement with the lists that vary by call cut short."""
    text = re.sub(r"IN \([^)]*\)", "IN (...)", io.text)
    text = re.sub(r"SELECT (?!count).*? FROM", "SELECT ... FROM", text, count=1)
    text = re.sub(r"\([^()]*\) VALUES .*", "...", text)
    return text[:160]


def _asked(owner: str, text: str) -> str:
    """Return the cause for a statement: who needs it, and on which table."""
    verb = text.split(" ", 1)[0]
    return f"{owner} ({verb} {_table(text)})".replace(" )", ")")


def _table(text: str) -> str:
    table = re.search(r'(?:FROM|INTO|UPDATE) (?:public\.)?"?(\w+)"?', text)
    return table[1] if table else ""


def statements(run: Run) -> list[Finding]:
    """Return every finding about the statements the operation sends."""
    return [
        *_per_item(run),
        *_sent_again(run),
        *_counted_after_select(run),
        *_on_event_loop(run),
    ]


def over_budget(run: Run, needed: Callable[[int], int]) -> list[Finding]:
    """Return a finding when the operation sends over twice what it needs."""
    series = [len(_chosen(trace.io)) for trace in run.traces]
    sent, enough = series[-1], needed(run.sizes[-1])
    if sent <= 2 * enough:
        return []
    return [
        run.finding(
            "over its statement budget",
            run.label,
            f"sends {sent} at size {run.sizes[-1]}, and {enough} would do. "
            f"Most: {_most_sent(run)}",
            1 - enough / sent,
            sent=series,
            needed=enough,
        )
    ]


def _chosen(log: list[IO]) -> list[IO]:
    """Return the statements without those SQLite needs for any transaction."""
    return [io for io in log if not io.text.startswith(("PRAGMA", "BEGIN"))]


def _most_sent(run: Run) -> str:
    asked = Counter(_asked(io.owner, io.text) for io in _chosen(run.last))
    return "; ".join(f"{count} {cause}" for cause, count in asked.most_common(4))


def _per_item(run: Run) -> Iterator[Finding]:
    series: dict[tuple[str, str], list[int]] = defaultdict(
        lambda: [0] * len(run.traces)
    )
    for index, trace in enumerate(run.traces):
        for io in trace.io:
            # A blocking read returns a batch, so its count follows the polling.
            if io.text != "XREADGROUP":
                series[(shape(io), io.owner)][index] += 1
    for (text, owner), counts in series.items():
        rate = (counts[-1] - counts[-2]) / (run.sizes[-1] - run.sizes[-2])
        if rate >= 0.2:
            detail = f"{rate:.1f} per item: {text}"
            yield run.finding(
                "statement per item",
                _asked(owner, text),
                detail,
                run.share(counts[-1]),
                counts=counts,
            )


def _sent_again(run: Run) -> Iterator[Finding]:
    known: dict[str, set[tuple[str, str]]] = defaultdict(set)
    again: Counter[tuple[str, str]] = Counter()
    for io in run.last:
        table = _table(io.text)
        if io.text.startswith(("INSERT", "UPDATE", "DELETE")):
            # A read after a write can give a new answer.
            known[table].clear()
        elif io.text.startswith("SELECT") and not table.startswith("pg_"):
            if table and (io.text, io.params) in known[table]:
                again[(shape(io), io.owner)] += 1
            known[table].add((io.text, io.params))
    for (text, owner), count in again.items():
        if count:
            detail = f"sent again with the same values: {text}"
            yield run.finding(
                "duplicate statement",
                _asked(owner, text),
                detail,
                run.share(count),
                repeats=count,
            )


def _counts_same_rows(before: IO, after: IO) -> bool:
    table = re.search(r"FROM (\S+)", after.text)
    return bool(
        "count(*)" in after.text
        and table
        and "count(*)" not in before.text
        and f"FROM {table[1]}" in before.text
    )


def _counted_after_select(run: Run) -> Iterator[Finding]:
    pairs = zip(run.last, run.last[1:], strict=False)
    counted = Counter(
        after.owner for before, after in pairs if _counts_same_rows(before, after)
    )
    for owner, count in counted.items():
        detail = "a count(*) follows the select on the same table"
        yield run.finding(
            "count after select", owner, detail, run.share(count), counts=count
        )


def _on_event_loop(run: Run) -> Iterator[Finding]:
    blocking = Counter((io.kind, io.owner) for io in run.last if io.on_event_loop)
    for (kind, owner), count in blocking.items():
        detail = f"{kind} call made on the event loop thread"
        yield run.finding(
            "blocks the event loop", owner, detail, run.share(count), calls=count
        )


def index_gaps(run: Run, engine: Any) -> list[Finding]:
    """Return the statements that PostgreSQL has no index to filter or sort for.

    With table scans and sorts switched off, the planner uses either only when
    no index fits, so the answer does not depend on how many rows a table has.
    The filter is checked without the final ORDER BY, because the planner can
    walk the index of the order and test every row against the filter.
    """
    filtered = {
        (shape(io), io.owner): io
        for io in run.last
        if io.kind == "sql"
        and io.text.startswith(("SELECT", "UPDATE", "DELETE", "WITH"))
        and " WHERE " in io.text
    }
    found = []
    with engine.connect() as connection:
        connection.execute(sql("SET enable_seqscan = off"))
        connection.execute(sql("SET enable_sort = off"))
        for (text, owner), io in filtered.items():
            plan = _plan(connection, io.text, io.raw)
            unsorted = _plan(connection, _without_order(io.text), io.raw)
            scans = [line for line in unsorted if "Seq Scan on" in line]
            if scans:
                found.append(
                    run.finding(
                        "no usable index", _asked(owner, text), text, 0.0, plan=scans[0]
                    )
                )
            elif "LIMIT" in io.text and any("Sort Key" in line for line in plan):
                detail = f"sorts every match to return a few: {text}"
                found.append(
                    run.finding(
                        "no index for the order", _asked(owner, text), detail, 0.0
                    )
                )
    return found


def _without_order(text: str) -> str:
    """Return the statement without a final ORDER BY and what follows it."""
    return re.sub(r" ORDER BY (?:[^()]|%\(\w+\)s)*$", "", text)


def _plan(connection: Any, text: str, params: Any) -> list[str]:
    nested = connection.begin_nested()
    try:
        plan = connection.exec_driver_sql("EXPLAIN " + text, params).scalars()
        return [line.strip() for line in plan]
    finally:
        nested.rollback()


def hot_functions(trace: Trace, limit: int = 8) -> list[tuple[str, float]]:
    """Return the Protean functions that ran the most lines, with their share."""
    return [
        (where(code), count / trace.lines)
        for code, count in trace.by_owner.most_common(limit)
    ]
