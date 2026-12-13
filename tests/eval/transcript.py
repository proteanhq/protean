"""The provider-neutral record and replay format for an eval run.

Each run is one JSON file at
``tests/eval/transcripts/<pack_version>/<task_id>.json``. The format records the
agent's text and tool calls and no model's wire format. A run recorded through any
live driver replays through the same deterministic loop.

``task_id`` is the task's directory name under ``tests/eval/tasks/``.
``task_input`` is the text of that task's ``task.md``.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

__all__ = [
    "LIVE_LANE_COMMAND",
    "LIVE_RECORDER",
    "TASKS_DIRNAME",
    "TASK_FILE",
    "TRANSCRIPTS_DIRNAME",
    "ToolCall",
    "Transcript",
    "Turn",
    "current_transcripts",
    "guard_problems",
    "key_problems",
    "list_transcripts",
    "live_marker_problems",
    "missing_transcript_problem",
    "transcript_path",
    "transcript_version",
    "transcripts_dir",
]

TRANSCRIPTS_DIRNAME = "transcripts"
TASKS_DIRNAME = "tasks"
TASK_FILE = "task.md"

# The ``recorded_by`` value the live lane stamps on a transcript it recorded.
LIVE_RECORDER = "live"

LIVE_LANE_COMMAND = "pytest tests/eval -m live"

_RELEASE_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:rc\d+)?")


@dataclass(frozen=True)
class ToolCall:
    """One tool call an assistant turn asked for.

    ``input`` holds the keyword arguments, under the same key as the stored JSON.
    """

    name: str
    input: dict[str, Any]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ToolCall:
        return cls(name=data["name"], input=dict(data.get("input", {})))


@dataclass(frozen=True)
class Turn:
    """One assistant turn and the results of its tool calls.

    A turn with no tool calls is a final answer and ends the run. ``tool_results``
    aligns by position with ``tool_calls`` and holds what the agent saw at
    recording. The run loop writes it. A driver never sets it. Replay re-runs
    every tool and never feeds a recorded result back. The project a replay builds
    therefore depends only on the turns. When a re-run tool returns a result other
    than the recorded one, the transcript is stale.
    """

    text: str
    tool_calls: tuple[ToolCall, ...] = ()
    tool_results: tuple[dict[str, Any], ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Turn:
        calls = tuple(ToolCall.from_dict(c) for c in data.get("tool_calls", []))
        results = tuple(dict(r) for r in data.get("tool_results", []))
        return cls(text=data.get("text", ""), tool_calls=calls, tool_results=results)


@dataclass(frozen=True)
class Transcript:
    """A recorded run, stored under the minor version of the pack it ran against.

    A transcript is stale when a replay builds a project with a different
    ``project_hash``. A changed tool result also makes it stale (see
    :class:`Turn`). A stale transcript needs a new recording. ``recorded_by`` is
    ``"live"`` only when the live lane recorded the run through a real model. The
    transcript guard (:func:`guard_problems`) rejects any other value.
    ``recorded_by`` and ``model_id`` are ``None`` on a transcript the live lane did
    not stamp, including a file written before the fields existed.
    """

    pack_version: str
    task_id: str
    task_input: str
    turns: tuple[Turn, ...]
    project_hash: str
    recorded_by: str | None = None
    model_id: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Transcript:
        return cls(
            pack_version=data["pack_version"],
            task_id=data["task_id"],
            task_input=data["task_input"],
            turns=tuple(Turn.from_dict(t) for t in data.get("turns", [])),
            project_hash=data["project_hash"],
            recorded_by=data.get("recorded_by"),
            model_id=data.get("model_id"),
        )

    def dumps(self) -> str:
        """Serialize to canonical JSON, so a re-recorded transcript diffs cleanly."""
        return (
            json.dumps(asdict(self), indent=2, sort_keys=True, ensure_ascii=False)
            + "\n"
        )

    @classmethod
    def loads(cls, text: str) -> Transcript:
        return cls.from_dict(json.loads(text))

    @classmethod
    def load(cls, path: Path) -> Transcript:
        return cls.loads(Path(path).read_text(encoding="utf-8"))

    def save(self, eval_root: Path) -> Path:
        """Write to the canonical path under *eval_root* and return the path."""
        path = transcript_path(eval_root, self.pack_version, self.task_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        # newline="" keeps the LF bytes from dumps(), so a transcript saved on one
        # OS is byte-identical to the same run saved on another.
        path.write_text(self.dumps(), encoding="utf-8", newline="")
        return path


def transcripts_dir(eval_root: Path, pack_version: str) -> Path:
    return Path(eval_root) / TRANSCRIPTS_DIRNAME / pack_version


def transcript_path(eval_root: Path, pack_version: str, task_id: str) -> Path:
    return transcripts_dir(eval_root, pack_version) / f"{task_id}.json"


def list_transcripts(eval_root: Path, pack_version: str) -> list[Path]:
    directory = transcripts_dir(eval_root, pack_version)
    if not directory.is_dir():
        return []
    return sorted(directory.glob("*.json"))


def transcript_version(version: str) -> str:
    """Return the transcript key for pack *version*, as ``<major>.<minor>.0``.

    The replay lane for pack ``0.19.1`` or release candidate ``0.19.0rc1``
    reads the ``0.19.0`` transcripts. Any other suffix, or a malformed version,
    raises :class:`ValueError`. Without that check, the version would key a
    directory nobody records into.
    """
    match = _RELEASE_VERSION.fullmatch(version)
    if match is None:
        raise ValueError(
            f"pack version {version!r} is not <major>.<minor>.<patch> integers"
            f" with an optional rcN suffix"
        )
    major, minor, _ = (int(part) for part in match.groups())
    return f"{major}.{minor}.0"


def current_transcripts(eval_root: Path, version: str) -> list[Path]:
    """Return the sorted transcript files for the minor of pack *version*.

    The transcripts of an older minor never count for a newer one. A new minor
    with nothing recorded gets an empty list from this function.
    """
    return list_transcripts(eval_root, transcript_version(version))


def missing_transcript_problem(eval_root: Path, version: str) -> str | None:
    """Return the guard message when the minor of *version* has no transcript."""
    if current_transcripts(eval_root, version):
        return None
    key = transcript_version(version)
    return (
        f"no live transcript under {TRANSCRIPTS_DIRNAME}/{key}/ for pack "
        f"{version}. Record one with the live lane (`{LIVE_LANE_COMMAND}`) "
        f"and commit it."
    )


def live_marker_problems(transcript: Transcript, path: Path) -> list[str]:
    """Return one message per live-recording mark the transcript lacks."""
    problems: list[str] = []
    if transcript.recorded_by != LIVE_RECORDER:
        problems.append(
            f"{path} has recorded_by={transcript.recorded_by!r}, not "
            f"{LIVE_RECORDER!r}: only a live recording counts. Re-record it with "
            f"`{LIVE_LANE_COMMAND}`."
        )
    if not isinstance(transcript.model_id, str) or not transcript.model_id.strip():
        problems.append(
            f"{path} records no model_id; a live recording names the model it "
            f"ran. Re-record it with `{LIVE_LANE_COMMAND}`."
        )
    return problems


def key_problems(transcript: Transcript, path: Path, version: str) -> list[str]:
    """Return one message per key that disagrees with the file path or *version*."""
    problems: list[str] = []
    key = transcript_version(version)
    if not transcript.pack_version == path.parent.name == key:
        problems.append(
            f"{path} records pack_version {transcript.pack_version!r} but sits "
            f"under {path.parent.name!r} for pack {version} (minor {key!r}); "
            f"re-record it."
        )
    if transcript.task_id != path.stem:
        problems.append(
            f"{path} records task_id {transcript.task_id!r}; the canonical key "
            f"is <task_id>.json."
        )
    return problems


def guard_problems(eval_root: Path, version: str) -> list[str]:
    """Return every reason the committed transcripts for *version* fail the guard."""
    missing = missing_transcript_problem(eval_root, version)
    if missing is not None:
        return [missing]
    problems: list[str] = []
    for path in current_transcripts(eval_root, version):
        transcript = Transcript.load(path)
        problems.extend(live_marker_problems(transcript, path))
        problems.extend(key_problems(transcript, path, version))
    return problems
