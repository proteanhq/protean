"""The replay lane and the pack-staleness guard run in core CI with no model access."""

from __future__ import annotations

from pathlib import Path

import pytest

from protean.dx.pack import PACK_VERSION
from tests.eval.runner import eval_root, read_task, replay
from tests.eval.stale import replays_removed_decorators
from tests.eval.tools import run_verify
from tests.eval.transcript import (
    Transcript,
    current_transcripts,
    key_problems,
    live_marker_problems,
    missing_transcript_problem,
)
from tests.eval.workspace import Workspace

pytestmark = pytest.mark.no_test_domain

# An empty list means a new minor has nothing recorded yet. The staleness guard
# reports that case.
_CURRENT_TRANSCRIPTS = current_transcripts(eval_root(), PACK_VERSION)
_IDS = [p.stem for p in _CURRENT_TRANSCRIPTS]


def test_a_live_transcript_exists_for_the_current_minor() -> None:
    problem = missing_transcript_problem(eval_root(), PACK_VERSION)
    assert problem is None, problem


@pytest.mark.parametrize("transcript_path", _CURRENT_TRANSCRIPTS, ids=_IDS)
def test_transcript_is_a_live_recording(transcript_path: Path) -> None:
    # A scripted record carries neither recorded_by="live" nor a model_id.
    problems = live_marker_problems(Transcript.load(transcript_path), transcript_path)
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("transcript_path", _CURRENT_TRANSCRIPTS, ids=_IDS)
def test_transcript_pack_version_matches_its_directory(transcript_path: Path) -> None:
    # A misfiled transcript would pass the existence guard and replay against the
    # wrong pack or task. The check also compares task_id with the file name.
    problems = key_problems(
        Transcript.load(transcript_path), transcript_path, PACK_VERSION
    )
    assert not problems, "\n".join(problems)


@replays_removed_decorators
@pytest.mark.parametrize("transcript_path", _CURRENT_TRANSCRIPTS, ids=_IDS)
def test_replay_is_deterministic_and_verifies_green(
    transcript_path: Path, tmp_path: Path
) -> None:
    transcript = Transcript.load(transcript_path)
    workspace = Workspace(tmp_path)

    result = replay(transcript, workspace=workspace)

    assert result.project_hash == transcript.project_hash, (
        "stale transcript: replaying the recorded turns produced a different "
        "project tree than the recorded hash. Re-record this transcript."
    )
    # The hash covers only the files the agent wrote. A changed tool answer, such
    # as a verify verdict or a new diagnostic code, leaves the hash the same. The
    # assert below compares recorded and recomputed results to detect it.
    assert not result.result_divergences, (
        "stale transcript: the tools no longer return what the recorded run "
        "saw. Re-record this transcript.\n" + "\n".join(result.result_divergences)
    )
    assert result.verify_results, (
        "the transcript records no run_verify call, so 'verify is green' was "
        "never checked during the run"
    )
    assert result.verify_results[-1]["verdict"] == "pass", (
        "the run's last recorded verify was not green; the transcript ends on a "
        f"failing project: {result.verify_results[-1]}"
    )
    # A transcript that verifies mid-run and then breaks the project fails here.
    final = run_verify(workspace.root)
    assert final["verdict"] == "pass", (
        f"the produced project does not verify green: {final}"
    )


@pytest.mark.parametrize("transcript_path", _CURRENT_TRANSCRIPTS, ids=_IDS)
def test_transcript_is_stored_canonically(transcript_path: Path) -> None:
    # Non-canonical JSON would change the diff on every re-record.
    transcript = Transcript.load(transcript_path)
    assert transcript_path.read_text(encoding="utf-8") == transcript.dumps()


@pytest.mark.parametrize("transcript_path", _CURRENT_TRANSCRIPTS, ids=_IDS)
def test_transcript_matches_its_task_prompt(transcript_path: Path) -> None:
    # Editing a task.md prompt without re-recording its transcript fails here.
    transcript = Transcript.load(transcript_path)
    assert transcript.task_input == read_task(transcript.task_id), (
        f"transcript {transcript.task_id!r} was recorded against a different "
        f"task prompt than tasks/{transcript.task_id}/task.md holds now; "
        f"re-record it."
    )
