"""The multi-turn run loop, with record and replay built on it.

A live run drives the loop with a model. A replay drives the same loop with
recorded turns.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from dataclasses import replace as dataclass_replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from protean.dx.pack import (
    PACK_VERSION,
    SKILL_FILE,
    SKILLS_DIR,
    iter_skills,
    load_agents_source,
    read_pack_text,
)
from tests.eval.drivers import Conversation, Driver, Message, ReplayDriver
from tests.eval.tools import VerifyResult, execute_tool_call
from tests.eval.transcript import (
    TASK_FILE,
    TASKS_DIRNAME,
    Transcript,
    Turn,
    transcript_version,
)
from tests.eval.workspace import Workspace

__all__ = [
    "DEFAULT_MAX_TURNS",
    "RunResult",
    "RunnerError",
    "build_pack_prompt",
    "eval_root",
    "read_task",
    "record",
    "replay",
    "run",
]

# The cap stops a runaway loop. A real context-driven run finishes well under
# it. Replay stops when its recorded turns run out.
DEFAULT_MAX_TURNS = 40


class RunnerError(Exception):
    """Raised when a run does not stop within its turn budget."""


@dataclass
class RunResult:
    """Outcome of one run.

    Only :func:`replay` fills ``result_divergences``, with one line per recorded
    tool result the re-run tools no longer return.
    """

    turns: tuple[Turn, ...]
    project_hash: str
    verify_results: list[VerifyResult] = field(default_factory=list)
    result_divergences: tuple[str, ...] = ()


def eval_root() -> Path:
    """Return the ``tests/eval`` directory, which holds the tasks and transcripts."""
    return Path(__file__).resolve().parent


def read_task(task_id: str, *, root: Path | None = None) -> str:
    """Return the ``task.md`` prompt of task *task_id*."""
    base = root if root is not None else eval_root()
    return (base / TASKS_DIRNAME / task_id / TASK_FILE).read_text(encoding="utf-8")


def build_pack_prompt() -> str:
    """Return the installed pack's AGENTS.md and skills as the live system prompt."""
    parts = [load_agents_source()]
    parts.extend(
        f"# Skill: {skill}\n\n{read_pack_text(SKILLS_DIR, skill, SKILL_FILE)}"
        for skill in iter_skills()
    )
    return "\n\n---\n\n".join(parts)


def run(
    task_input: str,
    driver: Driver,
    *,
    workspace: Workspace,
    system_prompt: str = "",
    max_turns: int = DEFAULT_MAX_TURNS,
) -> RunResult:
    """Run *driver* over the tools in *workspace* until it stops.

    The loop runs each turn's tool calls and appends the results to the
    conversation. It stops when the driver returns ``None`` or a turn with no
    tool calls. Each returned turn carries the results the tools returned. The
    loop ignores a driver's own ``tool_results``. A recording then holds the
    results the agent saw.

    Raises:
        RunnerError: The driver still calls tools after *max_turns* turns.
    """
    conversation = Conversation(
        system_prompt=system_prompt,
        messages=[Message(role="user", text=task_input)],
    )
    turns: list[Turn] = []
    verify_results: list[VerifyResult] = []

    for _ in range(max_turns):
        turn = driver.next_turn(conversation)
        if turn is None:
            break
        turns.append(turn)
        conversation.messages.append(
            Message(role="assistant", text=turn.text, tool_calls=turn.tool_calls)
        )
        if not turn.tool_calls:
            break
        results = []
        for call in turn.tool_calls:
            result = execute_tool_call(workspace, call)
            results.append(result)
            # A malformed run_verify call (extra args) returns an error dict with
            # no "verdict". Skipping it keeps a later
            # verify_results[-1]["verdict"] read from raising KeyError.
            if call.name == "run_verify" and "verdict" in result:
                verify_results.append(result)
        turns[-1] = dataclass_replace(turn, tool_results=tuple(results))
        conversation.messages.append(Message(role="tool", tool_results=tuple(results)))
    else:
        raise RunnerError(f"driver did not stop within {max_turns} turns")

    return RunResult(
        turns=tuple(turns),
        project_hash=workspace.project_hash(),
        verify_results=verify_results,
    )


def record(
    task_id: str,
    driver: Driver,
    *,
    root: Path | None = None,
    max_turns: int = DEFAULT_MAX_TURNS,
) -> Transcript:
    """Run *driver* against task *task_id* and return the run as a transcript.

    The run uses a temporary workspace and then discards it. The transcript
    holds everything replay needs to build the same project again. Its key is
    the minor of the current ``PACK_VERSION``, so ``0.18.3`` records under
    ``0.18.0``. The transcript leaves ``recorded_by`` and ``model_id`` as
    ``None``. ``test_live_lane.py`` sets them through
    :func:`~tests.eval.drivers.stamp_live`.
    """
    task_input = read_task(task_id, root=root)
    with TemporaryDirectory(prefix="protean-eval-") as tmp:
        workspace = Workspace(Path(tmp))
        result = run(
            task_input,
            driver,
            workspace=workspace,
            system_prompt=build_pack_prompt(),
            max_turns=max_turns,
        )
    return Transcript(
        pack_version=transcript_version(PACK_VERSION),
        task_id=task_id,
        task_input=task_input,
        turns=result.turns,
        project_hash=result.project_hash,
    )


def replay(transcript: Transcript, *, workspace: Workspace) -> RunResult:
    """Replay the recorded turns of *transcript* into *workspace* with no model.

    Replay re-runs every tool, so the project depends only on the assistant
    turns. The extra turn in the budget lets the replay driver return
    ``None`` when the last recorded turn still has tool calls.

    The caller checks two staleness signals: ``result.project_hash`` against
    ``transcript.project_hash``, and ``result.result_divergences``. A tool that
    answers differently today shows only in the divergences.
    """
    driver = ReplayDriver(transcript.turns)
    result = run(
        transcript.task_input,
        driver,
        workspace=workspace,
        max_turns=len(transcript.turns) + 1,
    )
    return dataclass_replace(
        result,
        result_divergences=_result_divergences(transcript.turns, result.turns),
    )


# The free-form diagnostic text of ``run_verify`` differs between machines. An
# init failure quotes a traceback that names files outside the workspace, such
# as the installed framework and the interpreter. The structured fields alone
# show a stale transcript. The comparison drops the prose. The transcript keeps
# the text, because the agent saw it.
_VOLATILE_VERIFY_KEYS = frozenset({"errors", "error"})


def _comparable(call_name: str, result: dict[str, Any]) -> dict[str, Any]:
    """Return the part of a tool result that must match on replay."""
    if call_name != "run_verify":
        return result
    return {
        key: value for key, value in result.items() if key not in _VOLATILE_VERIFY_KEYS
    }


def _result_divergences(
    recorded: tuple[Turn, ...], recomputed: tuple[Turn, ...]
) -> tuple[str, ...]:
    """Return one line per difference between the recorded and recomputed tool results.

    A transcript recorded before the recorder captured results has turns with no
    results, and this function skips them.

    A replay that covers fewer turns than the recording is a divergence too. Its
    line comes first. ``run`` stops at a turn with no tool calls, so later turns
    stay unreplayed. Such turns come from hand-edited transcripts or older
    recorders. Read-only calls in those turns leave the project hash and the
    last verify passing. Only the turn-count line reports them. The function
    still compares the turns both runs share.
    """
    lines: list[str] = []
    if len(recorded) != len(recomputed):
        lines.append(
            f"replayed {len(recomputed)} turns of the {len(recorded)} recorded"
        )
    for index, (before, after) in enumerate(zip(recorded, recomputed, strict=False)):
        if not before.tool_results:
            continue
        if len(before.tool_results) != len(after.tool_results):
            lines.append(
                f"turn {index}: recorded {len(before.tool_results)} tool results, "
                f"recomputed {len(after.tool_results)}"
            )
            continue
        # ``after`` came from run(), which returns one result per tool call.
        for position, call in enumerate(after.tool_calls):
            was = _comparable(call.name, before.tool_results[position])
            now = _comparable(call.name, after.tool_results[position])
            if was != now:
                lines.append(
                    f"turn {index} call {position} ({call.name}): recorded {was!r}, "
                    f"recomputed {now!r}"
                )
    return tuple(lines)
