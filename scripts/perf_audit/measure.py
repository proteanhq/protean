"""Count the work one operation does: executed lines, repeated calls and I/O.

A line counts each time it starts, and a loop adds one for each round, so a loop
written on one line grows with its input too.

Every measure here is a count, so two runs of one operation give one answer on
a busy machine and on an idle one. Work inside C code runs no Python line, so
the audit also compares CPU time with the line count.
"""

from __future__ import annotations

import asyncio
import functools
import gc
import inspect
import sys
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import CodeType, FunctionType
from typing import Any

from message_db.client import MessageDB
from redis.client import Pipeline, Redis
from sqlalchemy import event as sa_event
from sqlalchemy.engine import Engine

import protean

ROOT = str(Path(protean.__file__).resolve().parent)
_TOOL = 4
_SUSPENDS = inspect.CO_GENERATOR | inspect.CO_COROUTINE | inspect.CO_ASYNC_GENERATOR
_ATOMS = (str, int, float, bool, bytes, type(None))


def is_framework(code: CodeType) -> bool:
    """Return whether *code* is defined in Protean."""
    return code.co_filename.startswith(ROOT)


def where(code: CodeType) -> str:
    """Return ``path:line function`` for *code*, relative to the package."""
    path = code.co_filename.removeprefix(ROOT + "/")
    return f"{path}:{code.co_firstlineno} {code.co_qualname}"


@dataclass
class Call:
    """One call to a Protean function."""

    code: CodeType
    args: tuple[Any, ...]
    parent: int | None
    lines: int = 0
    result: Any = None
    returned: bool = False
    # Statements sent between the call and its return.
    io: int = 0
    # The arguments by content, when the trace was asked for it.
    content: Any = None


@dataclass
class IO:
    """One statement or command sent to a server or a database file."""

    kind: str
    text: str
    params: str
    on_event_loop: bool
    # The Protean function that needed the statement, outside the storage layer.
    owner: str
    raw: Any = None
    sender: str = ""


@dataclass
class Trace:
    """What one operation did."""

    lines: int = 0
    # Lines by the nearest Protean function on the stack, so the cost of a
    # library call is charged to the Protean code that made it.
    by_owner: Counter[CodeType] = field(default_factory=Counter)
    calls: list[Call] = field(default_factory=list)
    io: list[IO] = field(default_factory=list)
    result: Any = None


class _Frame:
    __slots__ = ("call", "code", "owner", "start")

    def __init__(
        self, code: CodeType, call: int | None, owner: CodeType | None, start: int
    ) -> None:
        self.code = code
        self.call = call
        self.owner = owner
        self.start = start


class _Tracer:
    """The ``sys.monitoring`` callbacks that fill a ``Trace``."""

    def __init__(self, out: Trace, keep_calls: bool, by_content: bool) -> None:
        self.out = out
        self.keep_calls = keep_calls
        self.by_content = by_content
        self.stacks: dict[int, list[_Frame]] = {}
        self.suspended: dict[int, _Frame] = {}

    def callbacks(self) -> dict[int, Callable[..., Any]]:
        events = sys.monitoring.events
        return {
            events.LINE: self.on_line,
            events.JUMP: self.on_jump,
            events.PY_START: self.on_start,
            events.PY_RETURN: self.on_return,
            events.PY_UNWIND: self.on_unwind,
            events.PY_YIELD: self.on_yield,
            events.PY_RESUME: self.on_resume,
            events.PY_THROW: self.on_throw,
        }

    def stack(self) -> list[_Frame]:
        return self.stacks.setdefault(threading.get_ident(), [])

    def on_start(self, code: CodeType, _offset: int) -> None:
        stack = self.stack()
        above = stack[-1] if stack else None
        mine = is_framework(code)
        owner = code if mine else (above.owner if above else None)
        call = above.call if above else None
        if self.keep_calls and mine:
            local = sys._getframe(1).f_locals
            count = (
                code.co_argcount
                + code.co_kwonlyargcount
                + bool(code.co_flags & inspect.CO_VARARGS)
                + bool(code.co_flags & inspect.CO_VARKEYWORDS)
            )
            args = tuple(local.get(name) for name in code.co_varnames[:count])
            content = tuple(map(_content, args)) if self.by_content else None
            self.out.calls.append(
                Call(code, args, call, io=len(self.out.io), content=content)
            )
            call = len(self.out.calls) - 1
        stack.append(_Frame(code, call, owner, self.out.lines))

    def on_jump(self, _code: CodeType, start: int, end: int) -> None:
        if end < start:
            self.count()

    def on_line(self, _code: CodeType, _line: int) -> None:
        self.count()

    def count(self) -> None:
        self.out.lines += 1
        stack = self.stack()
        if stack and (owner := stack[-1].owner) is not None:
            self.out.by_owner[owner] += 1

    def leave(self, code: CodeType) -> _Frame | None:
        stack = self.stack()
        return stack.pop() if stack and stack[-1].code is code else None

    def on_return(self, code: CodeType, _offset: int, value: Any) -> None:
        frame = self.leave(code)
        if not (frame and self.keep_calls and frame.owner is code):
            return
        if frame.call is not None:
            call = self.out.calls[frame.call]
            call.lines = self.out.lines - frame.start
            call.result = value
            call.returned = True
            call.io = len(self.out.io) - call.io

    def on_unwind(self, code: CodeType, _offset: int, _error: BaseException) -> None:
        self.leave(code)

    # A generator or coroutine leaves the stack at each yield and comes back.
    def on_yield(self, code: CodeType, _offset: int, _value: Any) -> None:
        if frame := self.leave(code):
            self.suspended[id(sys._getframe(1))] = frame

    def on_resume(self, code: CodeType, _offset: int) -> None:
        self.resume(code, id(sys._getframe(1)))

    def on_throw(self, code: CodeType, _offset: int, _error: BaseException) -> None:
        self.resume(code, id(sys._getframe(1)))

    def resume(self, code: CodeType, frame_id: int) -> None:
        stack = self.stack()
        frame = self.suspended.pop(frame_id, None)
        if frame is None:
            above = stack[-1].owner if stack else None
            owner = code if is_framework(code) else above
            frame = _Frame(code, None, owner, self.out.lines)
        stack.append(frame)


def _content(value: Any, depth: int = 4) -> Any:
    """Return a key that is equal for two values with the same content.

    It looks inside containers and Pydantic objects. Any other object counts as
    equal only to itself.
    """
    if isinstance(value, _ATOMS):
        return (type(value), value)
    if depth == 0:
        return id(value)
    if type(value) in (list, tuple):
        return (type(value), *(_content(item, depth - 1) for item in value))
    if type(value) is dict:
        return (dict, *((key, _content(value[key], depth - 1)) for key in value))
    if hasattr(type(value), "__pydantic_fields__"):
        held = object.__getattribute__(value, "__dict__")
        return (type(value), _content(dict(held), depth - 1))
    return id(value)


def trace(
    operation: Callable[[], Any], *, keep_calls: bool = False, by_content: bool = False
) -> Trace:
    """Run *operation* once and count the lines it executes.

    With ``keep_calls=True`` the trace also holds every call to a Protean
    function with its arguments and result. The trace keeps those objects
    alive, so an ``id`` stays unique across two traces that are compared.
    With ``by_content=True`` each call also holds a key for what its arguments
    contain.
    """
    monitoring = sys.monitoring
    out = Trace()
    tracer = _Tracer(out, keep_calls, by_content)
    callbacks = tracer.callbacks()
    monitoring.use_tool_id(_TOOL, "protean-perf-audit")
    mask = 0
    for event, callback in callbacks.items():
        monitoring.register_callback(_TOOL, event, callback)
        mask |= event
    # A cyclic collection inside the operation would run finalizers at a point
    # that depends on earlier allocations.
    gc.collect()
    gc.disable()
    try:
        with observe_io(out.io):
            monitoring.set_events(_TOOL, mask)
            try:
                out.result = operation()
            finally:
                monitoring.set_events(_TOOL, 0)
    finally:
        gc.enable()
        for event in callbacks:
            monitoring.register_callback(_TOOL, event, None)
        monitoring.free_tool_id(_TOOL)
    return out


# --- I/O ---------------------------------------------------------------------


def _on_event_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


# The modules that every statement passes through on its way to a server.
_STORAGE_LAYER = (
    "adapters/database",
    "adapters/event_store",
    "core/queryset",
    "infra",
    "utils/globals",
)


def _callers() -> tuple[str, str]:
    """Return the Protean function that sent a statement, and the one that asked.

    The second is the nearest function outside the storage layer. Every select
    leaves from one adapter function, so the first cannot tell two apart.
    """
    sender = ""
    frame = sys._getframe(2)
    while frame is not None:
        if is_framework(frame.f_code):
            name = where(frame.f_code)
            sender = sender or name
            if not name.startswith(_STORAGE_LAYER):
                return sender, name
        frame = frame.f_back  # type: ignore[assignment]
    return sender or "?", sender or "?"


@contextmanager
def observe_io(
    log: list[IO],
) -> Iterator[None]:
    """Append every SQL statement and Redis command sent in the block to *log*."""

    def record(kind: str, text: str, params: Any) -> None:
        sender, asker = _callers()
        log.append(
            IO(
                kind,
                " ".join(str(text).split()),
                repr(params),
                _on_event_loop(),
                asker,
                params,
                sender,
            )
        )

    undo: list[Callable[[], None]] = []
    _observe_sqlalchemy(record, undo)
    _observe_redis(record, undo)
    _observe_message_db(record, undo)
    try:
        yield
    finally:
        for step in reversed(undo):
            step()


def _observe_sqlalchemy(record: Callable[..., None], undo: list[Callable]) -> None:
    def before(
        _c: Any, _cur: Any, sql: str, params: Any, _ctx: Any, many: bool
    ) -> None:
        record("sql-many" if many else "sql", sql, params)

    def commit(_c: Any) -> None:
        record("commit", "COMMIT", ())

    sa_event.listen(Engine, "before_cursor_execute", before)
    sa_event.listen(Engine, "commit", commit)
    undo.append(lambda: sa_event.remove(Engine, "before_cursor_execute", before))
    undo.append(lambda: sa_event.remove(Engine, "commit", commit))


def _patch(
    owner: Any, name: str, record: Callable[..., None], describe: Callable, undo: list
) -> None:
    original = getattr(owner, name)

    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        described = describe(self, args)
        if described:
            record(*described)
        return original(self, *args, **kwargs)

    setattr(owner, name, wrapper)
    undo.append(lambda: setattr(owner, name, original))


def _observe_redis(record: Callable[..., None], undo: list[Callable]) -> None:
    def command(self: Any, args: tuple[Any, ...]) -> tuple[str, str, Any] | None:
        # A pipeline queues its commands, and ``execute`` sends them together.
        if isinstance(self, Pipeline) or not args:
            return None
        return ("redis", str(args[0]), args[1:])

    def pipeline(self: Any, _args: tuple[Any, ...]) -> tuple[str, str, Any]:
        return ("redis", f"PIPELINE of {len(self.command_stack)}", ())

    _patch(Redis, "execute_command", record, command, undo)
    _patch(Pipeline, "execute", record, pipeline, undo)


def _observe_message_db(record: Callable[..., None], undo: list[Callable]) -> None:
    """Record the statements the Message DB adapter sends through its client."""
    for name in (
        "write",
        "write_batch",
        "read",
        "read_stream",
        "read_category",
        "read_last_message",
    ):
        if hasattr(MessageDB, name):
            _patch(
                MessageDB,
                name,
                record,
                lambda _self, args, name=name: ("message-db", name, args),
                undo,
            )


# --- repeated work -----------------------------------------------------------


def _same(left: Any, right: Any) -> bool:
    if left is right:
        return True
    if type(left) is not type(right):
        return False
    if isinstance(left, _ATOMS):
        return bool(left == right)
    if isinstance(left, (tuple, list)):
        return len(left) == len(right) and all(map(_same, left, right))
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            _same(value, right[key]) for key, value in left.items()
        )
    if isinstance(left, (set, frozenset)):
        return bool(left == right)
    return False


def _key(call: Call) -> tuple[Any, ...]:
    parts = [
        (type(arg), arg) if isinstance(arg, _ATOMS) else id(arg) for arg in call.args
    ]
    return (call.code, *parts)


@dataclass
class Repeat:
    """Calls whose arguments and result match a call in an earlier operation."""

    code: CodeType
    caller: CodeType | None
    calls: int = 0
    lines: int = 0
    returns_nothing: bool = True


def _could_be_kept(call: Call) -> bool:
    """Return whether the result of *call* could be worked out once and kept.

    A call that sends a statement, or that suspends, does work each time. A
    call that takes a domain object works on that object. A call that returns
    nothing is kept only when it is about a class or a function, since a
    method that returns nothing is there for its effect.
    """
    if not call.returned or call.io or call.code.co_flags & _SUSPENDS:
        return False
    if any(hasattr(type(arg), "__pydantic_fields__") for arg in call.args):
        return False
    if call.result is None:
        return bool(call.args) and isinstance(call.args[0], (type, FunctionType))
    return True


def repeated_work(first: Trace, second: Trace) -> list[Repeat]:
    """Return the outermost calls of *second* that *first* already made.

    A call repeats when an equal call ran in *first*: the arguments are the
    same objects or equal plain values, and so is the result. A call made
    inside a repeated call is counted with its caller.
    """
    seen: dict[tuple[Any, ...], Any] = {
        _key(call): call.result for call in first.calls if call.returned
    }
    repeated: set[int] = set()
    found: dict[tuple[CodeType, CodeType | None], Repeat] = {}
    for index, call in enumerate(second.calls):
        if call.parent in repeated:
            repeated.add(index)
            continue
        key = _key(call)
        if (
            not _could_be_kept(call)
            or key not in seen
            or not _same(seen[key], call.result)
        ):
            continue
        repeated.add(index)
        caller = second.calls[call.parent].code if call.parent is not None else None
        entry = found.setdefault((call.code, caller), Repeat(call.code, caller))
        entry.calls += 1
        entry.lines += call.lines
        entry.returns_nothing &= call.result is None
    return sorted(found.values(), key=lambda entry: -entry.lines)


def done_twice(trace: Trace) -> list[Repeat]:
    """Return the functions that worked on the same input more than once.

    The trace needs ``by_content=True``. The lines of the costliest call in each
    group are left out, since the work has to be done once. Two calls that return
    different plain values did different work.
    """
    groups: dict[Any, list[Call]] = {}
    inside: set[int] = set()
    seen: set[Any] = set()
    for index, call in enumerate(trace.calls):
        answer = _content(call.result) if isinstance(call.result, _ATOMS) else None
        key = (call.code, call.content, answer)
        if call.parent in inside:
            inside.add(index)
            continue
        if not call.returned or call.io or call.result is None or not call.args:
            continue
        if key in seen:
            inside.add(index)
        seen.add(key)
        groups.setdefault(key, []).append(call)
    found: dict[CodeType, Repeat] = {}
    for calls in groups.values():
        if len(calls) < 2:
            continue
        entry = found.setdefault(calls[0].code, Repeat(calls[0].code, None))
        entry.calls += len(calls) - 1
        entry.lines += sum(c.lines for c in calls) - max(c.lines for c in calls)
        entry.returns_nothing = False
    return sorted(found.values(), key=lambda entry: -entry.lines)


# --- memory -------------------------------------------------------------------


def retained(operation: Callable[[], Any], *, rounds: int = 60) -> dict[str, float]:
    """Return the objects each call leaves behind, by type name.

    Only types that grow by at least half an object per call are returned. The
    first calls fill the bounded caches, which hold up to 128 entries.
    """
    for _ in range(150):
        operation()

    def census() -> Counter[str]:
        gc.collect()
        return Counter(
            f"{type(o).__module__}.{type(o).__qualname__}" for o in gc.get_objects()
        )

    census()
    before = census()
    for _ in range(rounds):
        operation()
    after = census()
    grown = {name: (after[name] - before[name]) / rounds for name in after}
    return {name: rate for name, rate in grown.items() if rate >= 0.5}


def dead_caches(operation: Callable[[], Any], *, rounds: int = 20) -> list[str]:
    """Return the ``lru_cache`` functions that each call fills and none reads."""
    caches = [
        item
        for item in gc.get_objects()
        if isinstance(item, functools._lru_cache_wrapper)
        and (item.__module__ or "").startswith("protean")
    ]
    before = [cache.cache_info() for cache in caches]
    for _ in range(rounds):
        operation()
    return [
        f"{cache.__module__}.{cache.__qualname__}"
        for cache, old in zip(caches, before, strict=True)
        if cache.cache_info().hits == old.hits
        and cache.cache_info().misses >= old.misses + rounds
    ]
