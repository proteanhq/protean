"""Drivers that choose the assistant's text and tool calls for each turn of a run.

The run loop feeds every tool result back into the conversation. A live driver
can then react to a failed ``run_verify``.
"""

from __future__ import annotations

import importlib
import os
from dataclasses import dataclass, field, replace
from typing import Any, Literal, Protocol, runtime_checkable

from tests.eval.transcript import LIVE_RECORDER, ToolCall, Transcript, Turn

__all__ = [
    "LIVE_DRIVER_ENV_VAR",
    "Conversation",
    "Driver",
    "LiveDriverError",
    "Message",
    "ReplayDriver",
    "Role",
    "resolve_live_driver",
    "stamp_live",
]

LIVE_DRIVER_ENV_VAR = "PROTEAN_EVAL_LIVE_DRIVER"

# A user message states the task. A tool message carries the results of the
# assistant's tool calls.
Role = Literal["user", "assistant", "tool"]


class LiveDriverError(Exception):
    """Raised when the live driver cannot be built or names no model."""


@dataclass
class Message:
    """One conversation message.

    A tool message carries the results of the assistant's tool calls in the
    order of those calls.
    """

    role: Role
    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_results: tuple[dict[str, Any], ...] = ()


@dataclass
class Conversation:
    """Conversation a driver reads, with the pack guidance as its system prompt."""

    system_prompt: str
    messages: list[Message] = field(default_factory=list)


@runtime_checkable
class Driver(Protocol):
    """Produces the next assistant turn, or ``None`` to stop the run."""

    def next_turn(
        self, conversation: Conversation
    ) -> Turn | None: ...  # pragma: no cover


@dataclass
class ReplayDriver:
    """Replay recorded turns in order and ignore the conversation.

    CI runs this driver. The project a replay builds depends only on the
    recorded turns. ``next_turn`` returns ``None`` after the last turn,
    which ends the run.
    """

    turns: tuple[Turn, ...]
    _index: int = field(default=0, init=False)

    def next_turn(self, conversation: Conversation) -> Turn | None:
        if self._index >= len(self.turns):
            return None
        turn = self.turns[self._index]
        self._index += 1
        return turn


def resolve_live_driver(
    system_prompt: str, tool_specs: list[dict[str, Any]]
) -> Driver | None:
    """Return the driver ``PROTEAN_EVAL_LIVE_DRIVER`` names, or ``None`` when empty.

    The variable names a factory as ``module.path:attribute``. The harness
    resolves the factory at run time and ships no model dependency or metered
    API key. The factory takes the pack *system_prompt* and the *tool_specs*.
    It returns a :class:`Driver` with a ``model_id: str`` attribute. This
    function leaves ``model_id`` unchecked. :func:`stamp_live` reads it after
    the run. A ``None`` return makes the live lane skip.

    Raises:
        LiveDriverError: The variable is malformed, the factory is not callable,
            or the factory returns an object without a callable ``next_turn``.
        ImportError: The variable names a module that does not import.
        AttributeError: The module has no such attribute.
    """
    spec = os.environ.get(LIVE_DRIVER_ENV_VAR)
    if not spec:
        return None
    module_name, separator, attribute = spec.partition(":")
    if not separator or not module_name or not attribute:
        raise LiveDriverError(
            f"{LIVE_DRIVER_ENV_VAR} must be 'module.path:factory', got {spec!r}"
        )
    module = importlib.import_module(module_name)
    factory = getattr(module, attribute)
    if not callable(factory):
        raise LiveDriverError(
            f"{spec!r} names {factory!r}, which is not callable; it must be a "
            f"factory(system_prompt, tool_specs) -> Driver"
        )
    driver = factory(system_prompt, tool_specs)
    # isinstance on a runtime-checkable Protocol checks only that next_turn
    # exists. A stub with next_turn=1 passes it.
    if not isinstance(driver, Driver) or not callable(driver.next_turn):
        raise LiveDriverError(
            f"{spec!r} returned {driver!r}, which is not a Driver (no callable next_turn)"
        )
    return driver


def stamp_live(transcript: Transcript, driver: object) -> Transcript:
    """Return *transcript* marked as a live recording with the ``model_id`` of *driver*.

    Raises:
        LiveDriverError: *driver* has no non-empty string ``model_id``. A
            recording never carries the live mark without naming its model.
    """
    model_id = getattr(driver, "model_id", None)
    if not isinstance(model_id, str) or not model_id.strip():
        raise LiveDriverError(
            f"the live driver {driver!r} has model_id={model_id!r}; a live driver "
            f"must carry a non-empty model_id: str attribute naming the model it ran"
        )
    return replace(transcript, recorded_by=LIVE_RECORDER, model_id=model_id)
