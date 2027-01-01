"""The CI run on `main`: a schedule that runs the tests only on a new commit."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.no_test_domain

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "plan_main_run.py"


def _plan(runs: list[tuple[str, str, str]], sha: str, event: str) -> dict[str, str]:
    payload = {
        "workflow_runs": [
            {"event": e, "conclusion": c, "head_sha": s} for e, c, s in runs
        ]
    }
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--sha", sha, "--event", event],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=True,
    )
    return dict(line.split("=", 1) for line in result.stdout.splitlines())


def _ci() -> dict:
    return yaml.safe_load(
        (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )


@pytest.mark.parametrize("conclusion", ["success", "failure"])
def test_scheduled_run_skips_a_commit_already_tested(conclusion):
    out = _plan([("schedule", conclusion, "b")], "b", "schedule")

    assert out["run"] == "false"
    assert out["previous"] == conclusion


def test_scheduled_run_tests_a_new_commit():
    out = _plan([("schedule", "success", "a")], "b", "schedule")

    assert out == {"run": "true", "previous": "success", "passing-sha": "a"}


def test_scheduled_run_tests_a_commit_whose_run_was_cancelled():
    runs = [("schedule", "cancelled", "b"), ("schedule", "success", "a")]

    assert _plan(runs, "b", "schedule")["run"] == "true"


def test_manual_run_tests_a_commit_already_tested():
    out = _plan([("schedule", "success", "b")], "b", "workflow_dispatch")

    assert out["run"] == "true"


def test_pull_request_from_a_forks_main_does_not_count():
    out = _plan([("pull_request", "success", "b")], "b", "schedule")

    assert out == {"run": "true", "previous": "", "passing-sha": ""}


def test_passing_sha_is_the_last_commit_that_passed():
    runs = [
        ("schedule", "failure", "c"),
        ("schedule", "failure", "b"),
        ("schedule", "success", "a"),
    ]

    assert _plan(runs, "d", "schedule")["passing-sha"] == "a"


def test_main_runs_on_a_schedule_and_release_branches_on_each_push():
    triggers = _ci()[True]  # YAML reads the key `on` as true

    assert triggers["push"]["branches"] == ["release/**"]
    assert triggers["schedule"] == [{"cron": "17 */2 * * *"}]
    assert "workflow_dispatch" in triggers


def test_every_job_waits_for_the_decision_to_run():
    jobs = _ci()["jobs"]
    # These start only for a pull request, after a failure, or to repeat a result.
    others = {
        "changes",
        "adapter-select",
        "adapters",
        "adapters-gate",
        "report-main-failure",
        "repeat-result",
    }

    for name in jobs.keys() - others:
        assert "needs.changes.outputs.run == 'true'" in jobs[name]["if"], name


def test_an_idle_run_repeats_a_failed_result():
    job = _ci()["jobs"]["repeat-result"]

    assert "needs.changes.outputs.run == 'false'" in job["if"]
    assert "needs.changes.outputs.previous == 'failure'" in job["if"]
