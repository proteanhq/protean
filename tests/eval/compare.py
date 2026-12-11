"""Comparison of the deterministic and context-driven approaches on one eval task."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from protean.dx.pack import PACK_VERSION
from tests.eval.discovery import discover_import_package
from tests.eval.gold import build_gold
from tests.eval.ir_probe import build_ir
from tests.eval.runner import RunResult, eval_root, replay
from tests.eval.scoring import Correctness, Recovery, score, score_boundary
from tests.eval.spec import read_spec
from tests.eval.tools import run_verify
from tests.eval.transcript import Transcript, transcript_path, transcript_version
from tests.eval.workspace import Workspace

__all__ = ["ApproachResult", "Comparison", "StaleTranscriptError", "compare"]


class StaleTranscriptError(RuntimeError):
    """A replayed transcript no longer reproduces what it recorded."""


@dataclass(frozen=True)
class ApproachResult:
    verify_green: bool
    correctness: Correctness
    recovery: Recovery


@dataclass(frozen=True)
class Comparison:
    task_id: str
    deterministic: ApproachResult
    context_driven: ApproachResult


def _reject_stale(transcript: Transcript, result: RunResult) -> None:
    """Raise :class:`StaleTranscriptError` when *result* diverges from *transcript*.

    The project hash covers only the files the agent wrote. A changed verify
    verdict or a new diagnostic code leaves the hash unchanged, so this check
    also compares the recorded tool results.
    A score from a stale transcript would describe the recording and not
    today's harness.
    """
    reasons = list(result.result_divergences)
    if result.project_hash != transcript.project_hash:
        reasons.insert(
            0,
            f"replayed tree hashes to {result.project_hash}, "
            f"recorded {transcript.project_hash}",
        )
    if reasons:
        raise StaleTranscriptError(
            f"stale transcript for task {transcript.task_id!r}; re-record it "
            "by running the live lane.\n" + "\n".join(reasons)
        )


def compare(task_id: str, gold_dest: Path | str, replay_dest: Path | str) -> Comparison:
    """Score both approaches on *task_id* against the same gold.

    The deterministic approach builds the gold project from the spec. It then
    scores the gold IR against itself as a check on the scorer, which must give
    1.0. The
    context-driven approach replays the task's committed transcript for the
    minor of the installed ``PACK_VERSION``, with no model. Its score stays
    below 1.0 by design: the scaffold's command and event names differ from the
    task's own.

    Each verdict comes from a fresh ``protean verify`` of the final project. The
    agent in a transcript can pass verify and then write a breaking change. A
    verify the
    run recorded would then describe a different project than the scored IR.

    ``score_boundary`` judges each layout against the contexts the task spec
    declares. Each project's own import package, read from its layout, marks
    where the context segment starts.

    Args:
        task_id: Name of the task directory under ``tests/eval/tasks``.
        gold_dest: Directory the caller owns, for the gold project.
        replay_dest: Directory the caller owns, for the replayed project.

    Raises:
        StaleTranscriptError: The replay no longer reproduces the recording.
    """
    spec = read_spec(task_id)
    gold = build_gold(spec, gold_dest)

    deterministic = ApproachResult(
        verify_green=run_verify(gold.root)["ok"],
        correctness=score(gold.ir, gold.ir),
        recovery=score_boundary(
            gold.ir,
            gold.ir,
            contexts=spec.contexts,
            package=discover_import_package(gold.root),
        ),
    )

    transcript = Transcript.load(
        transcript_path(eval_root(), transcript_version(PACK_VERSION), task_id)
    )
    workspace = Workspace(Path(replay_dest))
    result = replay(transcript, workspace=workspace)
    _reject_stale(transcript, result)
    produced_ir = build_ir(workspace.root)
    context_driven = ApproachResult(
        verify_green=run_verify(workspace.root)["ok"],
        correctness=score(produced_ir, gold.ir),
        recovery=score_boundary(
            produced_ir,
            gold.ir,
            contexts=spec.contexts,
            package=discover_import_package(workspace.root),
        ),
    )

    return Comparison(
        task_id=task_id,
        deterministic=deterministic,
        context_driven=context_driven,
    )
