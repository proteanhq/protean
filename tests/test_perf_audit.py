"""Check the detection rules of `scripts/perf_audit`, the package behind `make perf-audit`.

The full audit needs PostgreSQL and Redis and runs for over a minute, so these
tests give each rule a small operation or a hand-built trace with a known cost.
"""

from __future__ import annotations

import functools
import importlib
import sys
from functools import partial
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
try:
    analyze = importlib.import_module("scripts.perf_audit.analyze")
    measure = importlib.import_module("scripts.perf_audit.measure")
    report = importlib.import_module("scripts.perf_audit.report")
finally:
    sys.path.remove(str(REPO))

pytestmark = pytest.mark.no_test_domain

SIZES = [8, 16, 32, 64]


@pytest.fixture(autouse=True)
def _count_this_module_as_protean(monkeypatch):
    """Treat this file as Protean, since the audit charges cost to Protean code only."""
    monkeypatch.setattr(measure, "ROOT", str(Path(__file__).parent))


def _run(operation, *, sizes=SIZES):
    traces = [measure.trace(lambda n=n: operation(n)) for n in sizes]
    return analyze.Run("an operation", "memory", sizes, traces)


def _constant(_n):
    return sum([1, 2, 3])


def _linear(n):
    total = 0
    for i in range(n):
        total += i
    return total


def _quadratic(n):
    total = 0
    for i in range(n):
        for j in range(n):
            total += i * j
    return total


def _causes(findings):
    return [finding.cause.split(" ", 1)[1] for finding in findings]


class TestCounting:
    def test_two_runs_execute_the_same_number_of_lines(self):
        first, second = (measure.trace(lambda: _quadratic(9)) for _ in range(2))

        assert first.lines == second.lines > 81

    def test_cost_of_a_library_call_goes_to_the_protean_function_that_made_it(self):
        def _calls_a_library():
            import textwrap

            return textwrap.wrap("some words " * 40, 20)

        trace = measure.trace(_calls_a_library)

        owners = {code.co_name for code in trace.by_owner}
        assert owners <= {"_calls_a_library", "<lambda>"}
        assert trace.by_owner[_calls_a_library.__code__] > 20

    def test_an_error_in_the_operation_leaves_monitoring_free_for_the_next_trace(self):
        with pytest.raises(ZeroDivisionError):
            measure.trace(lambda: 1 / 0)

        assert measure.trace(lambda: _constant(1)).lines > 0


class TestGrowth:
    @pytest.mark.parametrize(
        ("costs", "expected"),
        [
            ([5, 5, 5, 5], 0),
            ([1008, 1016, 1032, 1064], 1),
            ([64, 256, 1024, 4096], 2),
        ],
    )
    def test_power_ignores_the_fixed_part_of_the_cost(self, costs, expected):
        assert analyze.power(SIZES, costs) == pytest.approx(expected)

    def test_a_constant_operation_has_no_finding(self):
        assert analyze.growth(_run(_constant), "flat") == []

    def test_linear_cost_is_reported_only_when_the_operation_should_be_flat(self):
        run = _run(_linear)

        assert _causes(analyze.growth(run, "flat")) == ["_linear"]
        assert analyze.growth(run, "linear") == []

    def test_quadratic_cost_is_reported_when_the_operation_should_be_linear(self):
        (finding,) = analyze.growth(_run(_quadratic), "linear")

        assert finding.kind == "grows faster than its input"
        assert finding.detail == "grows as size^2.0"

    def test_cpu_time_that_lines_do_not_explain_is_reported(self):
        run = _run(_constant)

        assert analyze.hidden_growth(run, [0.001] * 4) == []
        assert analyze.hidden_growth(run, [0.001, 0.001, 0.001, 0.004]) == []
        (finding,) = analyze.hidden_growth(run, [0.001, 0.002, 0.004, 0.008])
        assert finding.kind == "c-code growth"

    def test_time_that_is_not_cpu_time_is_reported_as_a_wait(self):
        run = _run(_constant)

        assert analyze.waits(run, [0.001] * 4, [0.0011] * 4) == []
        (finding,) = analyze.waits(run, [0.001] * 4, [0.003] * 4)
        assert finding.detail.startswith("waits 2.0 ms")


class TestRepeatedWork:
    def test_a_result_that_depends_on_the_class_alone_is_reported(self):
        def _facts(cls):
            return sorted(name for name in dir(cls) if name.startswith("a"))

        def _operation(_new_each_time):
            return _facts(list)

        first, second = (
            measure.trace(partial(_operation, object()), keep_calls=True)
            for _ in range(2)
        )
        (found,) = measure.repeated_work(first, second)

        assert found.code is _facts.__code__
        assert found.caller is _operation.__code__

    def test_a_result_that_differs_each_time_is_left_out(self):
        def _fresh(box):
            box.append(len(box))
            return len(box)

        box: list[int] = []
        first = measure.trace(lambda: _fresh(box), keep_calls=True)
        second = measure.trace(lambda: _fresh(box), keep_calls=True)

        assert measure.repeated_work(first, second) == []


class TestDoneTwice:
    def test_a_second_call_on_equal_content_is_reported(self):
        def _total(rows):
            total = 0
            for row in rows:
                total += row["price"]
            return total

        def _operation(_marker):
            return _total([{"price": 1}] * 5) + _total([{"price": 1}] * 5)

        trace = measure.trace(partial(_operation, 1), keep_calls=True, by_content=True)
        (found,) = measure.done_twice(trace)

        assert (found.code, found.calls) == (_total.__code__, 1)

    def test_a_second_call_on_other_content_is_left_out(self):
        def _double(rows):
            return [2 * row for row in rows]

        def _operation(_marker):
            return _double([1, 2]) + _double([3, 4])

        trace = measure.trace(partial(_operation, 1), keep_calls=True, by_content=True)

        assert measure.done_twice(trace) == []


class TestDeadCaches:
    def test_only_a_cache_that_no_call_reads_is_reported(self):
        def _fact(key):
            return key

        _fact.__module__ = "protean.made_up"
        cached = functools.lru_cache(maxsize=4)(_fact)

        assert measure.dead_caches(lambda: cached(object())) == [
            f"protean.made_up.{_fact.__qualname__}"
        ]
        assert measure.dead_caches(lambda: cached("same")) == []


def _io(text: str, params: Any = None, *, on_loop: bool = False):
    return measure.IO("sql", text, repr(params), on_loop, "dao.py:1 DAO.run", params)


def _io_run(statements):
    """Return a run whose trace at size ``n`` holds ``statements(n)``."""
    traces = [measure.Trace(lines=1, io=statements(n)) for n in SIZES]
    return analyze.Run("an operation", "postgresql", SIZES, traces)


class TestStatements:
    def _kinds(self, statements):
        return {finding.kind for finding in analyze.statements(_io_run(statements))}

    def test_a_statement_per_item_is_reported(self):
        def one_each(n):
            return [_io("INSERT INTO item (id) VALUES (%s)", i) for i in range(n)]

        assert self._kinds(one_each) == {"statement per item"}

    def test_statements_on_two_tables_are_two_causes(self):
        def two_tables(n):
            return [
                _io(f"INSERT INTO {table} (id) VALUES (%s)", i)
                for i in range(n)
                for table in ("item", 'public."order"')
            ]

        causes = {f.cause for f in analyze.statements(_io_run(two_tables))}
        assert causes == {
            "dao.py:1 DAO.run (INSERT item)",
            "dao.py:1 DAO.run (INSERT order)",
        }

    def test_one_statement_for_all_items_has_no_finding(self):
        assert self._kinds(lambda n: [_io("SELECT a FROM item WHERE id = 1")]) == set()

    def test_the_same_select_sent_twice_is_reported(self):
        select = _io("SELECT a FROM item WHERE id = %s", 1)

        assert self._kinds(lambda n: [select, select]) == {"duplicate statement"}

    def test_a_select_repeated_after_a_write_to_its_table_is_left_out(self):
        select = _io("SELECT a FROM item WHERE id = %s", 1)
        write = _io("UPDATE item SET a = 2")

        assert self._kinds(lambda n: [select, write, select]) == set()

    def test_a_count_after_its_select_is_reported(self):
        def counted(n):
            return [_io("SELECT a FROM item"), _io("SELECT count(*) FROM item")]

        assert self._kinds(counted) == {"count after select"}

    def test_a_statement_on_the_event_loop_is_reported(self):
        def on_loop(n):
            return [_io("SELECT a FROM item", on_loop=True)]

        assert self._kinds(on_loop) == {"blocks the event loop"}

    def test_over_twice_the_needed_statements_is_over_budget(self):
        run = _io_run(lambda n: [_io("SELECT a FROM item", i) for i in range(5)])

        assert analyze.over_budget(run, lambda n: 3) == []
        (finding,) = analyze.over_budget(run, lambda n: 2)
        assert finding.evidence == {"sent": [5, 5, 5, 5], "needed": 2}


class TestReport:
    def _result(self, detail: str = "sent once per item") -> dict[str, Any]:
        finding = analyze.Finding(
            "statement per item",
            "core/dao.py:10 DAO.run",
            detail,
            "Load",
            "sqlite",
            0.5,
        )
        return {
            "scenario": "Load",
            "backend": "sqlite",
            "expect": "flat",
            "lines": [1],
            "statements": [1],
            "cpu_us": [1.0],
            "findings": [finding.as_dict()],
        }

    def test_a_cause_the_previous_report_had_is_not_new(self):
        results = [self._result()]
        causes = report.summarise(results)
        known = {(cause["kind"], cause["cause"]) for cause in causes}

        assert "**New**" not in report.render(causes, results, known)
        assert "**New**" in report.render(causes, results, set())

    def test_a_cause_that_went_away_is_listed_as_gone(self):
        text = report.render([], [], {("statement per item", "DAO.run")})

        assert "- Gone, statement per item: `DAO.run`" in text

    def test_a_scenario_that_could_not_run_shows_its_error(self):
        failed = {"scenario": "Load", "backend": "sqlite", "error": "boom"}

        text = report.render(report.summarise([failed]), [failed], None)

        assert "## Failed: Load on sqlite" in text
        assert "boom" in text
