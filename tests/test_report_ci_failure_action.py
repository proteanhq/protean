import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = [
    pytest.mark.no_test_domain,
    pytest.mark.skipif(shutil.which("jq") is None, reason="the gh stand-in needs jq"),
]

ROOT = Path(__file__).resolve().parents[1]
ACTION = ROOT / ".github" / "actions" / "report-ci-failure" / "action.yml"
RUN_URL = "https://example.com/run/1"

# Records each call, one JSON list per line, and answers `issue list` from
# issues.json as `gh` does: only the `--json` fields, through the `--jq` filter.
# `api` answers from compare.json, and fails when the test wrote none.
GH = r"""#!/usr/bin/env bash
set -euo pipefail
jq --compact-output --null-input '$ARGS.positional' --args -- "$@" >> "$GH_DIR/calls.jsonl"
if [ "$1 $2" = "issue list" ]; then
  while [ "$1" != --json ]; do shift; done
  fields="$2"
  while [ "$1" != --jq ]; do shift; done
  jq --arg fields "$fields" \
    'map(with_entries(select(.key | IN($fields | split(",")[]))))' \
    "$GH_DIR/issues.json" | jq --raw-output "$2"
elif [ "$1" = api ]; then
  [ -f "$GH_DIR/compare.json" ] || exit 1
  jq --raw-output "$4" "$GH_DIR/compare.json"
fi
"""


def _option(call: list[str], name: str) -> str:
    return call[call.index(name) + 1]


def _report(
    tmp_path: Path, run_name: str, open_issues: dict[int, str], passing_sha: str = ""
) -> list[str]:
    """Run the action's script and return the one call that wrote an issue."""
    action = yaml.safe_load(ACTION.read_text(encoding="utf-8"))
    script = action["runs"]["steps"][0]["run"]
    gh = tmp_path / "gh"
    gh.write_text(GH, encoding="utf-8")
    gh.chmod(0o755)
    issues = [{"number": n, "title": title} for n, title in open_issues.items()]
    (tmp_path / "issues.json").write_text(json.dumps(issues), encoding="utf-8")

    subprocess.run(
        ["bash", "-c", script],
        check=True,
        env=os.environ
        | {
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "GH_DIR": str(tmp_path),
            "REPO": "owner/repo",
            "RUN_NAME": run_name,
            "DETAILS": "What the run covers.",
            "RUN_URL": RUN_URL,
            "SHA": "abc123",
            "PASSING_SHA": passing_sha,
        },
    )

    lines = (tmp_path / "calls.jsonl").read_text(encoding="utf-8").splitlines()
    calls = [json.loads(line) for line in lines]
    [listing] = [call for call in calls if call[:2] == ["issue", "list"]]
    assert _option(listing, "--label") == "ci-failure"
    assert _option(listing, "--state") == "open"
    [write] = [
        call
        for call in calls
        if call[0] == "issue" and call[1] in ("create", "comment")
    ]
    assert RUN_URL in _option(write, "--body")
    return write


def _opened_title(call: list[str]) -> str:
    assert call[:2] == ["issue", "create"]
    assert _option(call, "--label") == "ci-failure"
    return _option(call, "--title")


def test_opens_an_issue_when_none_is_open(tmp_path):
    call = _report(tmp_path, "CI on main", {})

    assert _opened_title(call) == "CI on main is failing"


@pytest.mark.parametrize(
    "other_title",
    ["Docs on main is failing", "CI on main is failing again", "ci on main is failing"],
)
def test_opens_an_issue_when_only_another_title_is_open(tmp_path, other_title):
    call = _report(tmp_path, "CI on main", {7: other_title})

    assert _opened_title(call) == "CI on main is failing"


def test_comments_on_the_open_issue_of_the_same_workflow(tmp_path):
    open_issues = {9: "Docs on main is failing", 8: "CI on main is failing"}

    call = _report(tmp_path, "CI on main", open_issues)

    assert call[:3] == ["issue", "comment", "8"]
    assert "CI on main failed" in _option(call, "--body")


def test_a_run_name_with_quotes_matches_its_own_issue(tmp_path):
    name = 'Docs on "next"'

    call = _report(tmp_path, name, {5: f"{name} is failing"})

    assert call[:3] == ["issue", "comment", "5"]


@pytest.mark.parametrize("open_issues", [{}, {8: "CI on main is failing"}])
def test_lists_the_commits_merged_since_the_last_pass(tmp_path, open_issues):
    commits = [
        {"sha": "1111111111", "commit": {"message": "Add a field\n\nMore text"}},
        {"sha": "2222222222", "commit": {"message": "Fix a query"}},
    ]
    (tmp_path / "compare.json").write_text(
        json.dumps({"commits": commits}), encoding="utf-8"
    )

    call = _report(tmp_path, "CI on main", open_issues, passing_sha="good1")

    assert _option(call, "--body").endswith(
        "Merged since the last run that passed (good1):\n\n"
        "- 222222222 Fix a query\n- 111111111 Add a field"
    )


def test_reports_when_the_commits_cannot_be_listed(tmp_path):
    call = _report(tmp_path, "CI on main", {}, passing_sha="good1")

    assert _opened_title(call) == "CI on main is failing"
    assert "Merged since" not in _option(call, "--body")
