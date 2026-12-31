"""``comparison`` replays the committed ``place_order`` transcript for this minor.

The other tests build their own transcript.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from protean.dx.pack import PACK_VERSION
from tests.eval import compare as compare_module
from tests.eval.compare import (
    Comparison,
    StaleTranscriptError,
    _reject_stale,
    compare,
)
from tests.eval.gold import GoldProject
from tests.eval.runner import RunResult, eval_root
from tests.eval.spec import TaskSpec
from tests.eval.stale import replays_removed_decorators
from tests.eval.transcript import (
    LIVE_LANE_COMMAND,
    Transcript,
    Turn,
    current_transcripts,
    transcript_path,
    transcript_version,
)
from tests.eval.workspace import Workspace

pytestmark = pytest.mark.no_test_domain

DOMAINS = Path(__file__).parent / "domains"


def _require_committed_place_order(root: Path, version: str) -> None:
    committed = transcript_path(root, transcript_version(version), "place_order")
    if committed.is_file():
        return
    message = (
        f"no committed transcript at {committed}. "
        f"Record one with `{LIVE_LANE_COMMAND}`."
    )
    # The guard test reports a minor with no transcripts at all. For a minor
    # with other transcripts, a skip here would drop this coverage with no
    # report.
    if current_transcripts(root, version):
        pytest.fail(message)
    pytest.skip(
        f"{message} test_a_live_transcript_exists_for_the_current_minor "
        f"reports the empty minor."
    )


# Building the comparison scaffolds the gold and replays the transcript. Both
# steps are slow, so the fixture runs once per module.
@pytest.fixture(scope="module")
def comparison(tmp_path_factory: pytest.TempPathFactory) -> Comparison:
    _require_committed_place_order(eval_root(), PACK_VERSION)
    gold_dest = tmp_path_factory.mktemp("gold")
    replay_dest = tmp_path_factory.mktemp("replay")
    return compare("place_order", gold_dest, replay_dest)


def test_missing_place_order_skips_when_the_minor_has_no_transcripts(
    tmp_path: Path,
) -> None:
    with pytest.raises(pytest.skip.Exception):
        _require_committed_place_order(tmp_path, "0.19.1")


def test_missing_place_order_fails_when_the_minor_has_other_transcripts(
    tmp_path: Path,
) -> None:
    other = transcript_path(tmp_path, "0.19.0", "order_and_payment")
    other.parent.mkdir(parents=True)
    other.write_text("{}")
    with pytest.raises(pytest.fail.Exception, match="place_order.json"):
        _require_committed_place_order(tmp_path, "0.19.1")


@replays_removed_decorators
def test_reports_both_approaches(comparison: Comparison) -> None:
    assert comparison.task_id == "place_order"
    for approach in (comparison.deterministic, comparison.context_driven):
        assert isinstance(approach.verify_green, bool)
        assert 0.0 <= approach.correctness.score <= 1.0
        assert approach.correctness.expected >= 1
        assert 0.0 <= approach.recovery.placement <= 1.0
        assert 0.0 <= approach.recovery.context <= 1.0


@replays_removed_decorators
def test_deterministic_approach_is_green_and_perfect(comparison: Comparison) -> None:
    assert comparison.deterministic.verify_green is True
    assert comparison.deterministic.correctness.score == 1.0
    assert comparison.deterministic.correctness.missing == ()
    # The gold scored against itself places every element in its own context.
    # The placement_expected check rules out a 1.0 over zero elements.
    assert comparison.deterministic.recovery.placement == 1.0
    assert comparison.deterministic.recovery.context == 1.0
    assert comparison.deterministic.recovery.placement_expected >= 1


@replays_removed_decorators
def test_context_driven_approach_verifies_and_scores_in_range(
    comparison: Comparison,
) -> None:
    """The exact score is open, so a re-recorded transcript still passes."""
    b = comparison.context_driven
    assert b.verify_green is True
    # The context-driven project is a near-miss. A binary match would score it
    # the same as a total miss, and the comparison exists to tell the two apart.
    assert 0.0 < b.correctness.score < 1.0
    # Both approaches score against the same gold, so the denominators match.
    assert b.correctness.expected == comparison.deterministic.correctness.expected
    # The context-driven project builds the Order aggregate the task asks for.
    # The scorer counts it as recovered despite naming differences elsewhere.
    assert ("aggregate", "Order") in b.correctness.recovered
    # The gold carries the `CreateOrder` command the `add` scaffold generates,
    # and the context-driven project never builds it. A scorer that reports it
    # recovered fails here.
    assert ("command", "CreateOrder") in b.correctness.missing


class TestStalenessGuard:
    @staticmethod
    def _transcript() -> Transcript:
        return Transcript(
            transcript_version(PACK_VERSION),
            "place_order",
            "place an order",
            (Turn("done"),),
            "sha256:recorded",
        )

    def test_a_clean_replay_passes(self) -> None:
        transcript = self._transcript()
        result = RunResult(turns=(), project_hash=transcript.project_hash)
        _reject_stale(transcript, result)

    def test_a_different_project_hash_is_rejected(self) -> None:
        transcript = self._transcript()
        result = RunResult(turns=(), project_hash="deadbeef")
        with pytest.raises(StaleTranscriptError, match="deadbeef"):
            _reject_stale(transcript, result)

    def test_a_tool_result_divergence_is_rejected(self) -> None:
        """The hash covers only the files the agent wrote."""
        transcript = self._transcript()
        result = RunResult(
            turns=(),
            project_hash=transcript.project_hash,
            result_divergences=(
                "turn 0 call 0 (run_verify): recorded X, recomputed Y",
            ),
        )
        with pytest.raises(StaleTranscriptError, match="run_verify"):
            _reject_stale(transcript, result)


@pytest.fixture
def eval_root_with_transcript(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Give ``compare`` a temporary eval root with a ``place_order`` transcript.

    The tests that stub the replay then run without the committed recording.
    """
    root = tmp_path / "eval"
    Transcript(
        transcript_version(PACK_VERSION),
        "place_order",
        "place an order",
        (Turn("done"),),
        "sha256:recorded",
    ).save(root)
    monkeypatch.setattr(compare_module, "eval_root", lambda: root)
    return root


@pytest.mark.usefixtures("eval_root_with_transcript")
def test_a_stale_replay_is_rejected_before_scoring(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gold_root = tmp_path / "gold"
    gold_root.mkdir()
    replay_dest = tmp_path / "replay"
    replay_dest.mkdir()
    monkeypatch.setattr(
        compare_module,
        "build_gold",
        lambda spec, dest: GoldProject(root=gold_root, ir={}),
    )
    monkeypatch.setattr(
        compare_module,
        "replay",
        lambda transcript, *, workspace: RunResult(turns=(), project_hash="deadbeef"),
    )
    monkeypatch.setattr(
        compare_module,
        "build_ir",
        lambda root: pytest.fail("the produced IR was read for a stale transcript"),
    )
    with pytest.raises(StaleTranscriptError):
        compare("place_order", tmp_path / "gold_dest", replay_dest)


@pytest.mark.usefixtures("eval_root_with_transcript")
def test_a_patch_release_compares_its_minors_transcript(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    major, minor, _ = transcript_version(PACK_VERSION).split(".")
    monkeypatch.setattr(compare_module, "PACK_VERSION", f"{major}.{minor}.7")
    monkeypatch.setattr(
        compare_module,
        "build_gold",
        lambda spec, dest: GoldProject(root=tmp_path, ir={}),
    )
    replayed: list[Transcript] = []

    def fake_replay(transcript: Transcript, *, workspace: Workspace) -> RunResult:
        replayed.append(transcript)
        return RunResult(turns=(), project_hash="deadbeef")

    monkeypatch.setattr(compare_module, "replay", fake_replay)

    replay_dest = tmp_path / "replay"
    replay_dest.mkdir()
    with pytest.raises(StaleTranscriptError):
        compare("place_order", tmp_path / "gold_dest", replay_dest)

    assert [t.project_hash for t in replayed] == ["sha256:recorded"]


@pytest.mark.usefixtures("eval_root_with_transcript")
def test_context_driven_verify_green_describes_the_final_tree(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A run that verified green and then broke the project is not green."""
    gold_root = tmp_path / "gold"
    gold_root.mkdir()
    replay_dest = tmp_path / "replay"
    replay_dest.mkdir()
    monkeypatch.setattr(
        compare_module,
        "build_gold",
        lambda spec, dest: GoldProject(root=gold_root, ir={}),
    )

    def fake_replay(transcript: Transcript, *, workspace: Workspace) -> RunResult:
        """Return a clean replay with a green recorded verify and no project on disk."""
        return RunResult(
            turns=(),
            project_hash=transcript.project_hash,
            verify_results=[
                {
                    "ok": True,
                    "verdict": "pass",
                    "counts": {"errors": 0, "warnings": 0, "infos": 0},
                    "codes": [],
                    "errors": [],
                    "exit_code": 0,
                }
            ],
        )

    monkeypatch.setattr(compare_module, "replay", fake_replay)

    comparison = compare("place_order", tmp_path / "gold_dest", replay_dest)

    assert comparison.context_driven.verify_green is False


def _lay_out_package(root: Path, package: str) -> Path:
    """Write a ``src/<package>/domain.py`` under *root* and return *root*.

    ``compare`` reads the import package from this layout. A stubbed IR without
    it would have its context read one segment early.
    """
    domain_file = root / "src" / package / "domain.py"
    domain_file.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(DOMAINS / "sample_domain.py", domain_file)
    return root


def _context_ir(package: str, placement: dict[str, str]) -> dict[str, Any]:
    """Return a minimal IR with each aggregate in the context *placement* names.

    The context score reads only the first module segment after the package.
    """
    fqns = {
        aggregate: f"{package}.{context}.aggregate.{aggregate}"
        for aggregate, context in placement.items()
    }
    return {
        "elements": {"AGGREGATE": sorted(fqns.values())},
        "clusters": {
            fqns[aggregate]: {
                "aggregate": {
                    "name": aggregate,
                    "fqn": fqns[aggregate],
                    "module": f"{package}.{context}.aggregate",
                    "fields": {},
                }
            }
            for aggregate, context in placement.items()
        },
    }


@pytest.mark.usefixtures("eval_root_with_transcript")
def test_the_task_contexts_are_scored_against_the_declaration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """With no declaration, each aggregate would match its own module and score 1.0."""
    replay_dest = _lay_out_package(tmp_path / "replay", "produced")
    spec = TaskSpec(
        task_id="place_order",
        project_name="shop",
        aggregates=("Order", "Payment"),
        contexts=(("order", ("Order",)), ("payment", ("Payment",))),
    )
    gold_ir = _context_ir("gold", {"Order": "order", "Payment": "payment"})
    produced_ir = _context_ir("produced", {"Order": "order", "Payment": "order"})
    monkeypatch.setattr(compare_module, "read_spec", lambda task_id: spec)
    monkeypatch.setattr(
        compare_module,
        "build_gold",
        lambda spec, dest: GoldProject(
            root=_lay_out_package(tmp_path / "gold", "gold"), ir=gold_ir
        ),
    )
    monkeypatch.setattr(
        compare_module,
        "replay",
        lambda transcript, *, workspace: RunResult(
            turns=(), project_hash=transcript.project_hash
        ),
    )
    monkeypatch.setattr(compare_module, "build_ir", lambda root: produced_ir)
    monkeypatch.setattr(compare_module, "run_verify", lambda root: {"ok": True})

    comparison = compare("place_order", tmp_path / "gold_dest", replay_dest)

    b = comparison.context_driven
    assert b.recovery.context == pytest.approx(1 / 2)
    assert b.recovery.contexts_mismatched == ("Payment",)
    assert b.recovery.contexts_matched == ("Order",)
    # The context_expected check rules out a 1.0 over zero contexts.
    assert comparison.deterministic.recovery.context == 1.0
    assert comparison.deterministic.recovery.context_expected == 2
