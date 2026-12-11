"""Drive each task through a real model and record its transcript.

The lane skips unless ``PROTEAN_EVAL_LIVE_DRIVER`` names a live driver (see
``tests/eval/README.md``). The lane is opt-in. Only the maintainer runs it.
Core CI never needs model access. Run it with:

    PROTEAN_EVAL_LIVE_DRIVER='my_driver:make_driver' pytest tests/eval -m live
"""

from __future__ import annotations

import itertools
import os
from pathlib import Path

import pytest

from tests.eval.drivers import LIVE_DRIVER_ENV_VAR, resolve_live_driver, stamp_live
from tests.eval.gold import build_gold
from tests.eval.runner import build_pack_prompt, eval_root, record, replay
from tests.eval.spec import read_spec
from tests.eval.stability import DEFAULT_RUNS, context_driven_outcome, run_stability
from tests.eval.tools import TOOL_SPECS, run_verify
from tests.eval.transcript import TASK_FILE, TASKS_DIRNAME
from tests.eval.workspace import Workspace

pytestmark = [pytest.mark.live, pytest.mark.no_test_domain]


def _task_ids() -> list[str]:
    tasks_dir = eval_root() / TASKS_DIRNAME
    if not tasks_dir.is_dir():
        return []
    return sorted(
        child.name for child in tasks_dir.iterdir() if (child / TASK_FILE).is_file()
    )


@pytest.mark.parametrize("task_id", _task_ids())
def test_live_lane_records_a_replayable_green_transcript(
    task_id: str, tmp_path: Path
) -> None:
    if not os.environ.get(LIVE_DRIVER_ENV_VAR):
        pytest.skip(
            "live lane needs a driver: set "
            "PROTEAN_EVAL_LIVE_DRIVER='module.path:factory'"
        )
    driver = resolve_live_driver(build_pack_prompt(), TOOL_SPECS)
    assert driver is not None  # The env var is set, so resolution returns one.

    # Stamp before validating, so the transcript checked below is the one saved.
    transcript = stamp_live(record(task_id, driver), driver)

    # Validate before saving, so a failed run leaves no bad fixture in the checkout.
    workspace = Workspace(tmp_path)
    result = replay(transcript, workspace=workspace)
    assert result.project_hash == transcript.project_hash
    # The fixture is fresh. A divergence here means a tool gives different answers
    # on each run. That fixture would fail in CI once committed.
    assert not result.result_divergences, "\n".join(result.result_divergences)
    # The task asks the agent to run verify, so the recorded run must hold a pass.
    assert result.verify_results, "the live run recorded no run_verify call"
    assert result.verify_results[-1]["verdict"] == "pass"
    # A run that verifies mid-run and then breaks the project fails this verify.
    assert run_verify(workspace.root)["verdict"] == "pass"

    transcript.save(eval_root())


def test_live_lane_reports_context_driven_stability(tmp_path: Path) -> None:
    if not os.environ.get(LIVE_DRIVER_ENV_VAR):
        pytest.skip(
            "live lane needs a driver: set "
            "PROTEAN_EVAL_LIVE_DRIVER='module.path:factory'"
        )
    task_id = "place_order"
    # ``protean new`` needs an existing output folder, and ``build_gold`` leaves
    # creating it to the caller.
    gold_dest = tmp_path / "gold"
    gold_dest.mkdir()
    gold = build_gold(read_spec(task_id), gold_dest)
    counter = itertools.count()

    def run_once():
        # A fresh driver and workspace per run keep the runs independent.
        driver = resolve_live_driver(build_pack_prompt(), TOOL_SPECS)
        assert driver is not None  # The env var is set, so resolution returns one.
        run_dir = tmp_path / f"run-{next(counter)}"
        run_dir.mkdir()
        return context_driven_outcome(
            task_id, gold.ir, driver=driver, workspace=Workspace(run_dir)
        )

    stability = run_stability(run_once, n=DEFAULT_RUNS)

    # Transcript replay gives the same result every time, so only this lane
    # measures how much the context-driven approach varies between runs.
    # The variance depends on the live model, so the asserts check only ranges.
    assert stability.runs == DEFAULT_RUNS
    assert stability.distinct_results >= 1
    assert 0.0 <= stability.identical_result_rate <= 1.0
    assert stability.score_stdev >= 0.0
    assert 0.0 <= stability.score_min <= stability.score_max <= 1.0
    assert 0.0 <= stability.score_mean <= 1.0
    # A driver that builds no readable domain scores 0.0 on every run. Those runs
    # give the same numbers as a perfect approach: one distinct result, rate 1.0
    # and stdev 0.0.
    # One run must recover something, so a silent driver failure fails the lane.
    assert stability.score_max > 0.0
