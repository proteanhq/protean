import json
import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.no_test_domain

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
ACTION = ROOT / ".github" / "actions" / "test-suite" / "action.yml"


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _file_version() -> str:
    return (ROOT / ".python-version").read_text(encoding="utf-8").splitlines()[0]


def _test_job() -> dict:
    return _load(WORKFLOWS / "ci.yml")["jobs"]["test"]


def _name_default() -> str:
    match = re.search(r"matrix\.python-version \|\| '(3\.\d+)'", _test_job()["name"])
    assert match, "the test job's name has no default version"
    return match.group(1)


def _legs() -> tuple[list[dict], list[dict]]:
    include = _test_job()["strategy"]["matrix"]["include"]
    pr_json, push_json = re.findall(r"'(\[.*?\])'", include)
    return json.loads(pr_json), json.loads(push_json)


def _leg_name(leg: dict) -> str:
    version = leg.get("python-version") or _name_default()
    return f"Python {version} {'Full' if leg.get('full') else 'Tests'}"


def _setup_python_inputs(job: dict) -> list[dict]:
    return [
        step["with"]
        for step in job["steps"]
        if "actions/setup-python" in step.get("uses", "")
    ]


def test_python_version_file_pins_3_15_3():
    assert _file_version() == "3.15.3"


def test_python_version_file_is_not_ignored():
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()

    assert ".python-version" not in [line.strip() for line in lines]


def test_check_name_matches_the_python_version_file():
    major_minor = ".".join(_file_version().split(".")[:2])

    assert _name_default() == major_minor


def test_pr_legs_and_their_check_names():
    pr, _ = _legs()

    assert [
        (_leg_name(leg), leg.get("python-version"), leg["resolution"]) for leg in pr
    ] == [
        ("Python 3.12 Tests", "3.12", "highest"),
        ("Python 3.13 Tests", "3.13", "highest"),
        ("Python 3.14 Tests", "3.14", "lowest-direct"),
        ("Python 3.15 Tests", None, "highest"),
    ]
    assert [leg.get("coverage-artifact") for leg in pr] == [
        None,
        None,
        None,
        "coverage-core",
    ]


def test_push_adds_a_full_leg_on_the_python_version_file():
    pr, push = _legs()

    assert push[:4] == pr
    assert len(push) == 5
    full = push[4]
    assert _leg_name(full) == "Python 3.15 Full"
    assert "python-version" not in full
    assert full["test-args"] == "-c FULL --no-core"
    assert full["coverage-artifact"] == "coverage-full"


@pytest.mark.parametrize(
    "job",
    [
        "docs-lane",
        "adapter-select",
        "coverage",
        "mypy",
        "typecheck-docs",
        "lint",
        "dx-pack",
    ],
)
def test_ci_job_reads_the_python_version_file(job):
    steps_with = _setup_python_inputs(_load(WORKFLOWS / "ci.yml")["jobs"][job])

    assert steps_with == [{"python-version-file": ".python-version"}]


def test_adapters_job_passes_no_python_version():
    steps = _load(WORKFLOWS / "ci.yml")["jobs"]["adapters"]["steps"]
    suite = [step for step in steps if "test-suite" in step.get("uses", "")]

    assert len(suite) == 1
    assert "python-version" not in suite[0]["with"]


def test_lock_refresh_reads_the_python_version_file():
    job = _load(WORKFLOWS / "lock-refresh.yml")["jobs"]["lock"]

    assert _setup_python_inputs(job) == [{"python-version-file": ".python-version"}]


def test_nightly_gates_on_every_leg_and_keeps_the_floor_on_3_14():
    job = _load(WORKFLOWS / "nightly.yml")["jobs"]["test"]
    legs = job["strategy"]["matrix"]["include"]

    assert "continue-on-error" not in job
    assert legs
    assert all("experimental" not in leg for leg in legs)
    assert {"python-version": "3.14", "resolution": "lowest-direct"} in legs
    assert {"python-version": "3.15", "resolution": "highest"} in legs


def test_nightly_uploads_the_maps_of_main():
    job = _load(WORKFLOWS / "nightly.yml")["jobs"]["test-map"]
    runs = [step["run"] for step in job["steps"] if "run" in step]
    upload = [s for s in job["steps"] if "upload-artifact" in s.get("uses", "")]

    assert job["if"] == "github.ref == 'refs/heads/main'"
    assert all("continue-on-error" not in part for part in [job, *job["steps"]])
    assert "make test-map" in runs
    assert len(upload) == 1
    assert upload[0]["with"] == {
        "name": "test-map",
        "path": ".test-map/",
        "include-hidden-files": True,
        "if-no-files-found": "error",
        "retention-days": 7,
    }


def test_nightly_reports_a_failure_of_every_job():
    jobs = _load(WORKFLOWS / "nightly.yml")["jobs"]
    notify = jobs.pop("notify")

    assert set(notify["needs"]) == set(jobs)
    assert "failure()" in notify["if"]
    assert "contains(needs.*.result, 'cancelled')" in notify["if"]


def test_action_pins_uv_and_checks_the_python_version():
    action = _load(ACTION)
    names = [step.get("name") for step in action["runs"]["steps"]]

    assert action["inputs"]["python-version"]["required"] is False
    assert (
        names.index("Pin uv to the leg's Python")
        < names.index("Install dependencies")
        < names.index("Check the environment's Python version")
    )


def test_action_installs_no_prerelease_python_and_skips_mutation():
    text = ACTION.read_text(encoding="utf-8")
    steps = _load(ACTION)["runs"]["steps"]
    odbc = [step["name"] for step in steps if "unixodbc-dev" in step.get("run", "")]
    install = [step for step in steps if step.get("name") == "Install dependencies"]

    assert "allow-prereleases" not in text
    assert odbc == ["Install Microsoft ODBC Driver 18 and tools"]
    assert len(install) == 1
    assert "--no-group mutation" in install[0]["run"]
