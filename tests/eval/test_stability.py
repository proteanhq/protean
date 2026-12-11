from __future__ import annotations

import itertools
import statistics

import pytest

from tests.eval.drivers import ReplayDriver
from tests.eval.scoring import Signature
from tests.eval.spec import read_spec
from tests.eval.stability import (
    RunOutcome,
    Stability,
    context_driven_outcome,
    deterministic_outcome,
    measure_stability,
    run_stability,
)
from tests.eval.test_runner import GREEN_DOMAIN
from tests.eval.transcript import ToolCall, Turn
from tests.eval.workspace import Workspace

pytestmark = pytest.mark.no_test_domain

_SIGS_A: frozenset[Signature] = frozenset({("aggregate", "Order")})
_SIGS_B: frozenset[Signature] = frozenset(
    {("aggregate", "Order"), ("command", "PlaceOrder")}
)
_SIGS_C: frozenset[Signature] = frozenset({("aggregate", "Cart")})


class TestMeasureStability:
    def test_single_outcome_is_perfectly_stable(self) -> None:
        stability = measure_stability([RunOutcome(_SIGS_A, 0.7)])
        assert stability.runs == 1
        assert stability.distinct_results == 1
        assert stability.identical_result_rate == 1.0
        assert stability.score_stdev == 0.0
        assert stability.score_mean == 0.7
        assert stability.score_min == 0.7
        assert stability.score_max == 0.7

    def test_all_identical_outcomes_read_zero_variance(self) -> None:
        outcomes = [RunOutcome(_SIGS_A, 1.0) for _ in range(5)]
        stability = measure_stability(outcomes)
        assert stability.runs == 5
        assert stability.distinct_results == 1
        assert stability.identical_result_rate == 1.0
        assert stability.score_stdev == 0.0

    def test_even_split_of_two_structures_reads_half(self) -> None:
        outcomes = [
            RunOutcome(_SIGS_A, 1.0),
            RunOutcome(_SIGS_B, 0.5),
            RunOutcome(_SIGS_A, 1.0),
            RunOutcome(_SIGS_B, 0.5),
        ]
        stability = measure_stability(outcomes)
        assert stability.distinct_results == 2
        # Two groups of two runs give 2/4.
        assert stability.identical_result_rate == 0.5

    def test_three_structures_report_the_plurality_and_the_distinct_count(
        self,
    ) -> None:
        outcomes = [
            RunOutcome(_SIGS_A, 1.0),
            RunOutcome(_SIGS_A, 1.0),
            RunOutcome(_SIGS_B, 0.5),
            RunOutcome(_SIGS_B, 0.5),
            RunOutcome(_SIGS_C, 0.0),
        ]
        stability = measure_stability(outcomes)
        assert stability.runs == 5
        assert stability.distinct_results == 3
        # The largest group holds two of five runs, though no group is a majority.
        assert stability.identical_result_rate == pytest.approx(0.4)

    def test_identical_structure_differing_scores_splits_the_two_axes(self) -> None:
        outcomes = [RunOutcome(_SIGS_A, 1.0), RunOutcome(_SIGS_A, 0.8)]
        stability = measure_stability(outcomes)
        assert stability.distinct_results == 1
        assert stability.identical_result_rate == 1.0
        assert stability.score_stdev == pytest.approx(statistics.pstdev([1.0, 0.8]))
        assert stability.score_stdev > 0.0
        assert stability.score_min == 0.8
        assert stability.score_max == 1.0
        assert stability.score_mean == pytest.approx(0.9)

    def test_empty_outcomes_is_a_caller_error(self) -> None:
        with pytest.raises(ValueError, match="at least one run outcome"):
            measure_stability([])


class TestRunStability:
    def test_injected_nondeterministic_stub_reports_the_expected_spread(self) -> None:
        sequence = [
            RunOutcome(_SIGS_A, 1.0),
            RunOutcome(_SIGS_B, 0.5),
            RunOutcome(_SIGS_A, 1.0),
            RunOutcome(_SIGS_A, 1.0),
        ]
        scores = [outcome.score for outcome in sequence]
        run_once = iter(sequence).__next__

        stability = run_stability(run_once, n=len(sequence))

        assert stability.runs == len(sequence)
        # _SIGS_A appears three of four times, _SIGS_B once.
        assert stability.distinct_results == 2
        assert stability.identical_result_rate == 0.75
        assert stability.score_mean == pytest.approx(statistics.fmean(scores))
        assert stability.score_stdev == pytest.approx(statistics.pstdev(scores))
        assert stability.score_min == 0.5
        assert stability.score_max == 1.0

    def test_n_below_one_is_a_caller_error(self) -> None:
        with pytest.raises(ValueError, match="n >= 1"):
            run_stability(lambda: RunOutcome(_SIGS_A, 1.0), n=0)

    def test_run_once_is_called_exactly_n_times(self) -> None:
        counter = itertools.count()

        def run_once() -> RunOutcome:
            next(counter)
            return RunOutcome(_SIGS_A, 1.0)

        run_stability(run_once, n=3)
        assert next(counter) == 3


def test_deterministic_approach_reports_zero_variance(tmp_path) -> None:
    spec = read_spec("place_order")
    counter = itertools.count()

    def run_once() -> RunOutcome:
        dest = tmp_path / f"gold-{next(counter)}"
        dest.mkdir()
        return deterministic_outcome(spec, dest)

    # Two scaffolds are enough to detect a change in the scaffold's signatures.
    # The ten-run default belongs to the live lane.
    stability = run_stability(run_once, n=2)

    assert isinstance(stability, Stability)
    assert stability.runs == 2
    assert stability.distinct_results == 1
    assert stability.identical_result_rate == 1.0
    assert stability.score_stdev == 0.0
    assert stability.score_mean == 1.0
    assert stability.score_min == 1.0
    assert stability.score_max == 1.0


# GREEN_DOMAIN builds Order with customer_name and a PlaceOrder command. A run
# against this gold recovers 2 of its 4 IR element signatures: the Order
# aggregate and the customer_name field.
_GOLD_IR = {
    "elements": {
        "AGGREGATE": ["gold.order.Order"],
        "COMMAND": ["gold.order.CreateOrder"],
    },
    "clusters": {
        "gold.order.Order": {
            "aggregate": {
                "name": "Order",
                "fqn": "gold.order.Order",
                "fields": {"customer_name": {}, "total": {}},
            }
        }
    },
}


def test_context_driven_outcome_reads_signatures_and_scores(tmp_path) -> None:
    # A scripted ReplayDriver replaces the model, so core CI needs no live model.
    turns = (
        Turn(
            "write the domain",
            (ToolCall("write_file", {"path": "domain.py", "content": GREEN_DOMAIN}),),
        ),
        Turn("done", ()),
    )
    run_dir = tmp_path / "run"
    run_dir.mkdir()

    outcome = context_driven_outcome(
        "place_order",
        _GOLD_IR,
        driver=ReplayDriver(turns),
        workspace=Workspace(run_dir),
    )

    assert isinstance(outcome, RunOutcome)
    assert ("aggregate", "Order") in outcome.signatures
    assert ("command", "PlaceOrder") in outcome.signatures
    assert ("command", "CreateOrder") not in outcome.signatures
    assert outcome.score == pytest.approx(0.5)
