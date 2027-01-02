"""Decide whether a CI run on `main` has anything new to test.

Reads the workflow's runs on `main` from stdin, as the JSON that GitHub's "list
workflow runs" endpoint returns: the recent completed runs, newest first, then
the runs that passed, newest first. Prints three lines for the `changes` job in
ci.yml:

- `run`: `false` when a scheduled run finds its commit already tested, else `true`
- `previous`: the result of the last finished run, `success` or `failure`, or empty
- `passing-sha`: the commit of the last run that passed, or empty
"""

import argparse
import json
import sys

MAIN_EVENTS = {"push", "schedule", "workflow_dispatch"}
FINISHED = {"success", "failure"}


def plan(runs: list[dict], sha: str, event: str) -> dict[str, str]:
    """Return the three outputs for a run of `event` at commit `sha`."""
    # A pull request from a fork's own `main` has the same branch name. A
    # cancelled run tested nothing to the end, so its commit still needs a run.
    finished = [
        run
        for run in runs
        if run["event"] in MAIN_EVENTS and run["conclusion"] in FINISHED
    ]
    last = finished[0] if finished else None
    tested = last is not None and last["head_sha"] == sha
    return {
        "run": "false" if event == "schedule" and tested else "true",
        "previous": last["conclusion"] if last else "",
        "passing-sha": next(
            (run["head_sha"] for run in finished if run["conclusion"] == "success"), ""
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--event", required=True)
    args = parser.parse_args()
    runs = json.load(sys.stdin)["workflow_runs"]
    for name, value in plan(runs, args.sha, args.event).items():
        print(f"{name}={value}")


if __name__ == "__main__":
    main()
