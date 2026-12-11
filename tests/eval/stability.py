"""Measure how stable an approach's result is across repeated runs of one task.

The identical-result rate and the score spread move together under the current
scorer. The module computes them separately. A later scorer that adds random
variation to the score would then leave the rate unchanged.
"""

from __future__ import annotations

import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from tests.eval.drivers import Driver
from tests.eval.gold import build_gold
from tests.eval.ir_probe import build_ir
from tests.eval.runner import build_pack_prompt, read_task, run
from tests.eval.scoring import Signature, element_signatures, score
from tests.eval.spec import TaskSpec
from tests.eval.workspace import Workspace

__all__ = [
    "DEFAULT_RUNS",
    "RunOutcome",
    "Stability",
    "context_driven_outcome",
    "deterministic_outcome",
    "measure_stability",
    "run_stability",
]

# Ten runs show a model's run-to-run spread. More runs would slow the live lane.
DEFAULT_RUNS = 10


@dataclass(frozen=True)
class RunOutcome:
    """One run reduced to its IR element signatures and its correctness score.

    The signatures are a frozenset so that equal outcomes hash together and can be
    counted. The score is in ``[0, 1]``.
    """

    signatures: frozenset[Signature]
    score: float


@dataclass(frozen=True)
class Stability:
    """Spread of structure and score across repeated runs of one approach.

    ``identical_result_rate`` is the share of runs that built the most common
    signature set. ``score_stdev`` is the population standard deviation. It is
    ``0.0`` for a single run and for runs that all scored the same.
    """

    runs: int
    identical_result_rate: float
    distinct_results: int
    score_mean: float
    score_stdev: float
    score_min: float
    score_max: float


def measure_stability(outcomes: Sequence[RunOutcome]) -> Stability:
    """Aggregate run outcomes into a :class:`Stability`.

    Two runs give the same result when their signature sets are equal.
    Signatures carry class names without module paths (see
    :mod:`tests.eval.scoring`).
    """
    if not outcomes:
        raise ValueError("measure_stability needs at least one run outcome")

    runs = len(outcomes)
    group_sizes: dict[frozenset[Signature], int] = {}
    for outcome in outcomes:
        group_sizes[outcome.signatures] = group_sizes.get(outcome.signatures, 0) + 1

    scores = [outcome.score for outcome in outcomes]
    return Stability(
        runs=runs,
        identical_result_rate=max(group_sizes.values()) / runs,
        distinct_results=len(group_sizes),
        score_mean=statistics.fmean(scores),
        score_stdev=statistics.pstdev(scores),
        score_min=min(scores),
        score_max=max(scores),
    )


def run_stability(
    run_once: Callable[[], RunOutcome], *, n: int = DEFAULT_RUNS
) -> Stability:
    """Call *run_once* ``n`` times and aggregate the outcomes.

    The deterministic guard, the live context-driven test and a stub all pass
    their own *run_once*.
    """
    if n < 1:
        raise ValueError(f"run_stability needs n >= 1, got {n}")
    return measure_stability([run_once() for _ in range(n)])


def deterministic_outcome(spec: TaskSpec, dest: Path | str) -> RunOutcome:
    """Build the task's gold under *dest* and reduce it to a :class:`RunOutcome`.

    Each call scaffolds the gold again. Drift in the scaffold then gives more than
    one distinct result. Each run scores its own gold, so the score is always
    ``1.0``. Only the signature sets can reveal drift.
    """
    gold = build_gold(spec, dest)
    correctness = score(gold.ir, gold.ir)
    return RunOutcome(
        signatures=frozenset(element_signatures(gold.ir)),
        score=correctness.score,
    )


def context_driven_outcome(
    task_id: str,
    gold_ir: dict[str, object],
    *,
    driver: Driver,
    workspace: Workspace,
) -> RunOutcome:
    """Run the task through *driver* as the recorder does and score it on *gold_ir*.

    Only the live lane and a scripted-driver unit test call this helper. The CI
    variance number comes from the deterministic guard.
    """
    # The IR is read back from the project tree, so the RunResult is not needed.
    run(
        read_task(task_id),
        driver,
        workspace=workspace,
        system_prompt=build_pack_prompt(),
    )
    produced_ir = build_ir(workspace.root)
    correctness = score(produced_ir, gold_ir)
    return RunOutcome(
        signatures=frozenset(element_signatures(produced_ir)),
        score=correctness.score,
    )
