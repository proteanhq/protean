"""Check the figures on `docs/overview/quality.md` and the pages that quote them.

`docs/overview/quality.md` says it is "the single source of truth for these
numbers; other pages quote round figures and link here". Every PR adds tests, so
the guard on test counts pins no number. It fails when another page states an
exact count, which keeps one page to refresh with
`uv run python scripts/metrics.py`. The commit counts belong to one commit that
the page names, so they are compared with the script's.
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SOURCE_OF_TRUTH = REPO / "docs" / "overview" / "quality.md"

_spec = importlib.util.spec_from_file_location(
    "metrics", REPO / "scripts" / "metrics.py"
)
assert _spec is not None and _spec.loader is not None
metrics = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(metrics)

# Four or more digits, with or without comma groups, within 40 characters of the
# word "test". Round figures such as "12,000+" are the approved form on other
# pages, so the pattern skips them.
_EXACT_COUNT = re.compile(
    r"(?<![\d.])(\d{1,3},\d{3}|\d{4,})(?!\+)(?![\d.])(?=[^\n]{0,40}?\btest)"
    r"|\btests?\b[^\n]{0,40}?(?<![\d.])(\d{1,3},\d{3}|\d{4,})(?!\+)(?![\d.])",
    re.IGNORECASE,
)

_SEARCHED = ["README.md", "docs/index.md", "docs/overview/why-protean.md"]

pytestmark = pytest.mark.no_test_domain


def _exact_counts(text: str) -> list[str]:
    hits = []
    for line in text.splitlines():
        if "quality.md" in line or "/overview/quality" in line:
            # A link to the source of truth is the approved form.
            continue
        hits.extend(
            next(g for g in match.groups() if g)
            for match in _EXACT_COUNT.finditer(line)
        )
    return hits


class TestOnlyQualityMdCarriesExactCounts:
    def test_the_source_of_truth_exists_and_says_so(self):
        assert SOURCE_OF_TRUTH.is_file(), f"{SOURCE_OF_TRUTH} is missing"
        text = SOURCE_OF_TRUTH.read_text(encoding="utf-8")
        assert "single source of truth" in text, (
            "quality.md no longer claims to be the single source of truth; "
            "either restore the claim or retire this guard"
        )

    @pytest.mark.parametrize("relative", _SEARCHED)
    def test_no_other_page_states_an_exact_test_count(self, relative):
        page = REPO / relative
        if not page.is_file():
            pytest.skip(f"{relative} not present")

        found = _exact_counts(page.read_text(encoding="utf-8"))
        assert not found, (
            f"{relative} states an exact test count ({found}). Only "
            "docs/overview/quality.md may. Quote a round figure such as "
            "'12,000+' and link to the quality report instead, so there is one "
            "place to refresh when the number moves."
        )

    def test_the_guard_can_tell_the_two_forms_apart(self):
        assert _exact_counts("The suite has 12,440 tests.")
        assert _exact_counts("| Tests | 7,674 |")
        assert not _exact_counts("Over 12,000+ tests back every release.")
        assert not _exact_counts("See the [quality report](overview/quality.md).")


def _stated_history(text: str) -> tuple[str, dict[str, str]]:
    """Return the commit and the figures the Project History section states."""
    section = text.partition("## Project History\n")[2].partition("\n---\n")[0]
    commit = re.search(r"/commit/([0-9a-f]{40})\)", section)
    assert commit, "Project History names no commit"
    rows = dict(re.findall(r"^\| ([^|]+?) \| ([\d,]+) \|$", section, re.MULTILINE))
    return commit[1], rows


class TestProjectHistory:
    def test_the_page_states_each_figure_the_script_produces(self):
        _, stated = _stated_history(SOURCE_OF_TRUTH.read_text(encoding="utf-8"))

        assert stated.keys() == metrics.project_history("HEAD").keys()

    def test_the_page_agrees_with_the_script(self):
        if metrics.git("rev-parse", "--is-shallow-repository") == "true":
            pytest.skip("a shallow clone lacks the history to count")
        commit, stated = _stated_history(SOURCE_OF_TRUTH.read_text(encoding="utf-8"))

        assert stated == metrics.project_history(commit)

    def test_the_script_counts_the_commits_and_authors_of_a_repository(
        self, tmp_path, monkeypatch
    ):
        # An exported GIT_DIR, as in a hook or ``git rebase --exec``, would send
        # these commits to the developer's own branch.
        for name in [name for name in os.environ if name.startswith("GIT_")]:
            monkeypatch.delenv(name)

        def commit(author: str, date: str) -> None:
            subprocess.run(
                [
                    "git",
                    "-c",
                    f"user.name={author}",
                    "-c",
                    "user.email=author@example.com",
                    "commit",
                    "--quiet",
                    "--allow-empty",
                    "--no-gpg-sign",
                    "--message=change",
                ],
                cwd=tmp_path,
                check=True,
                env={
                    **os.environ,
                    "GIT_AUTHOR_DATE": date,
                    "GIT_COMMITTER_DATE": date,
                },
            )

        subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
        commit("Ada", "2023-12-31T23:59:59Z")
        commit("Ada", "2024-01-01T00:00:01Z")
        commit("Grace", "2025-06-01T12:00:00Z")
        monkeypatch.setattr(metrics, "REPO", tmp_path)

        assert metrics.project_history("HEAD") == {
            "Total commits": "3",
            "Commits since Jan 2024": "2",
            "Commit authors": "2",
        }
