"""Run the fenced Python blocks in Markdown files, one namespace per file.

``tests/dx/test_skill_snippets.py`` runs the DX-pack skills through this module.
``tests/docs/test_doc_pages_run.py`` runs the documentation pages through it.

A Python block is a fence opened with ``python`` or ``py``, optionally followed
by attributes such as ``hl_lines="2"`` or ``title="x.py"``, using backticks or
tildes. ``pycon``, ``ipython`` and every other language are not Python blocks.
The reader removes the fence indent from a block indented under a list item, a
tab (``=== "Tab"``) or an admonition, and then dedents the block. The reader
skips a fence in any other language up to its closing fence. A fence written
inside another fence is therefore content of the outer fence and is never a
block. Indented code blocks without a fence are not read.

The blocks of one file run top to bottom in one namespace. Most blocks build on
an earlier block or name an element a later block defines (``part_of="Order"``).
The namespace starts with a prelude: ``domain = Domain(...)``, the public names
from ``protean``, the field types from ``protean.fields``, and ``__file__`` set
to the Markdown file's path. After the last block, the runner calls
``init(traverse=False)`` on each ``Domain`` built while the file ran. It skips a
``Domain`` that registered no element. A forward reference must therefore
resolve by the end of the file. A reference that is still unresolved there fails
the file at the ``init`` step. A file that binds its own ``domain`` replaces the prelude's, and
its domain is initialized the same way.

A block can register an upcaster under a name that an earlier block used for a
different edge (event, from-version, to-version). That block fails, because the
registry would drop the earlier upcaster before init checks the chains.

A block whose first line is ``# fragment`` is not run and does not touch the
namespace.

All files run in one child interpreter, each under its own module name and its
own ``Domain``, so registrations stay out of the test process. The child starts
in a temporary directory, so a relative path in a block resolves inside it.
A caller can put folders at the front of the child's ``sys.path``. A block can
then import a package that one of them holds.
Each file has a timeout, enforced with ``SIGALRM`` where the platform has it.
When the runner closes what a file left open (a unit of work or a domain
context), it allows the same timeout again. A rollback or a teardown callback can
hang. A file can still be running at twice the timeout, in its blocks or its
closing, when its code catches the timeout or the platform has no ``SIGALRM``.
A watchdog in the child then stops the child. The file is reported as stuck,
and a new child runs the files after it.

A file can leave a non-daemon thread running after its closing. That thread
would keep the child from exiting, so the file fails at the cleanup step, and
the failure names the thread. A thread counts as the file's when the file's
code started it. A thread started by such a thread counts too. A file that
already failed at an earlier step keeps that failure. After the last file, the
child waits for its non-daemon threads and runs its ``atexit`` handlers for up
to twice the timeout. A watchdog ends a child still waiting then. A child fails
the run when it exits with a non-zero code, or is killed, after reporting every
file. One case is exempt. The shutdown limit ended the child. A thread was
still running then. A file of that child had left that thread running past its
cleanup step. That file has already failed. The exemption does not apply
when, at the end, a thread is still running and that thread's file passed its
cleanup step.

:func:`include_expander` builds a source transform. The transform replaces
``--8<-- "<spec>"`` lines with the code they include, as ``pymdownx.snippets``
does when it builds the docs. :func:`expand_includes` does the same to a whole
page. Any other ``--8<--`` line in a block is an include form the expander does
not know, and fails.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import textwrap
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

FILE_TIMEOUT = 30.0

_FENCE_OPEN = (
    r"^(?P<indent>[ \t]*)(?P<fence>`{{3,}}|~{{3,}})[ \t]*{language}(?:[ \t]+.*)?[ \t]*$"
)
_PYTHON_FENCE = re.compile(_FENCE_OPEN.format(language="(?:python|py)"))
_TOML_FENCE = re.compile(_FENCE_OPEN.format(language=r"(?i:toml)(?:\{.*\})?"))
_ANY_FENCE = re.compile(r"^[ \t]*(?P<fence>`{3,}|~{3,})")
# The parts of an info string where ``pymdownx.superfences`` accepts a backtick.
# A ``{...}`` list runs to the last ``}``, so a quoted ``}`` inside it does not end it.
_QUOTED_INFO = re.compile(r"\"[^\"]*\"|'[^']*'|\{.*\}")
_FRAGMENT = re.compile(r"^# fragment\b")


@dataclass(frozen=True)
class Block:
    # The block's first code line, counted from 1.
    line: int
    source: str
    fragment: bool


class SnippetError(ValueError):
    """A block cannot be prepared to run, for example a broken include."""


def extract_blocks(text: str) -> list[Block]:
    """Return the fenced Python blocks in ``text``, in order.

    The fence's indentation is removed from every line of the block, and the
    block is then dedented, so a block nested under a list item, a tab or an
    admonition reads as top-level code.
    """
    return _extract_fenced(text, _PYTHON_FENCE)


def extract_toml_blocks(text: str) -> list[Block]:
    """Return the fenced TOML blocks in ``text``, in order.

    A TOML block is a fence opened with ``toml`` in any case, optionally
    followed by attributes, with or without a space (``toml{.no-copy}``). Its
    indentation and ``# fragment`` marker are read as :func:`extract_blocks`
    reads a Python block's.
    """
    return _extract_fenced(text, _TOML_FENCE)


def _extract_fenced(text: str, fence_open: re.Pattern[str]) -> list[Block]:
    blocks = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        target = _match_opener(fence_open, lines[index])
        opener = target or _match_opener(_ANY_FENCE, lines[index])
        if not opener:
            index += 1
            continue
        start = index + 1
        end = _close_index(lines, start, opener.group("fence"))
        if target:
            indent = target.group("indent")
            body = [
                line[len(indent) :] if line.startswith(indent) else line.lstrip()
                for line in lines[start:end]
            ]
            blocks.append(make_block(start + 1, "\n".join(body) + "\n"))
        index = end + 1
    return blocks


def _match_opener(pattern: re.Pattern[str], line: str) -> re.Match[str] | None:
    """Match ``pattern`` against ``line`` as a fence opener.

    A backtick fence's info string may hold a backtick only inside a quoted
    option value or a ``{...}`` attribute list, as in ``title="`x`"``. A line
    with a backtick anywhere else in its info string is not an opener.
    """
    match = pattern.match(line)
    if match and match.group("fence")[0] == "`":
        info = line[match.end("fence") :]
        if "`" in _QUOTED_INFO.sub("", info):
            return None
    return match


def _close_index(lines: list[str], start: int, fence: str) -> int:
    """Return the index of the line that closes ``fence``, or ``len(lines)``.

    A close is a line of the fence's character, at least as many of them as
    the fence has, and no info string.
    """
    close = re.compile(
        r"^[ \t]*" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}[ \t]*$"
    )
    end = start
    while end < len(lines) and not close.match(lines[end]):
        end += 1
    return end


def make_block(line: int, source: str) -> Block:
    """Dedent ``source`` and read its ``# fragment`` marker."""
    source = textwrap.dedent(source)
    first = source.split("\n", 1)[0].strip()
    return Block(line=line, source=source, fragment=bool(_FRAGMENT.match(first)))


_INCLUDE = re.compile(r'^(?P<indent>[ \t]*)--8<--[ \t]+"(?P<spec>[^"]*)"[ \t]*$')
# Every line the docs build reads as an include, in any of its forms.
_ANY_INCLUDE = re.compile(r"^[ \t]*;?-+8<-+")
_SECTION_MARKER = re.compile(
    r"^.*?-+8<-+[ \t]+\[[ \t]*(?P<kind>start|end)[ \t]*:[ \t]*(?P<name>[\w-]+)[ \t]*\]"
)
_RANGE = re.compile(r"^(?P<file>[^:]+):(?P<start>[0-9]+):(?P<end>[0-9]+)$")
_SECTION = re.compile(r"^(?P<file>[^:]+):(?P<name>[\w-]+)$")


def _resolve(path: str, bases: Sequence[Path]) -> Path:
    for base in bases:
        candidate = (base / path).resolve()
        # The docs build refuses a path that leaves its base folder.
        if not candidate.is_relative_to(base.resolve()):
            continue
        if candidate.is_file():
            return candidate
    names = ", ".join(base.name for base in bases)
    raise SnippetError(f"no file {path!r} under {names}")


def _without_markers(lines: list[str]) -> list[str]:
    return [line for line in lines if not _SECTION_MARKER.match(line)]


def _parse_include_spec(spec: str) -> tuple[str, re.Match[str] | None]:
    """Return the include's file path and its range or section match.

    The match is ``None`` for a whole-file include.
    """
    if ":" not in spec:
        path, match = spec, None
    elif (match := _RANGE.match(spec)) or (match := _SECTION.match(spec)):
        path = match.group("file")
    else:
        raise SnippetError(f"unknown include form {spec!r}")
    if not path:
        raise SnippetError(f"unknown include form {spec!r}")
    return path, match


def _range_lines(
    lines: list[str], match: re.Match[str], spec: str, path: str
) -> list[str]:
    start, end = int(match.group("start")), int(match.group("end"))
    # The docs build stops a range at the end of the file, so an end
    # past it is accepted. A range with no lines in it is not.
    if start < 1 or end < start or start > len(lines):
        raise SnippetError(
            f"include {spec!r} asks for lines {start} to {end}, "
            f"but {path} has {len(lines)} lines"
        )
    return lines[start - 1 : end]


def _section_lines(lines: list[str], name: str, spec: str, path: str) -> list[str]:
    bounds = [
        (index, marker.group("kind"))
        for index, line in enumerate(lines)
        if (marker := _SECTION_MARKER.match(line)) and marker.group("name") == name
    ]
    starts = [index for index, kind in bounds if kind == "start"]
    if not starts:
        raise SnippetError(f"include {spec!r}: no section {name!r} in {path}")
    ends = [index for index, kind in bounds if kind == "end" and index > starts[0]]
    if not ends:
        raise SnippetError(f"include {spec!r}: section {name!r} has no end marker")
    return lines[starts[0] + 1 : ends[0]]


def read_include(spec: str, bases: Sequence[Path]) -> str:
    """Return the code ``--8<-- "<spec>"`` includes.

    ``file`` includes the whole file. ``file:start:end`` includes lines
    ``start`` to ``end``, counted from 1, both included. An ``end`` past the
    last line stops at the last line. ``file:name`` includes
    the lines between ``# --8<-- [start:name]`` and ``# --8<-- [end:name]``.
    Section marker lines are left out of every form. Any other form raises
    :class:`SnippetError`.
    """
    path, match = _parse_include_spec(spec)
    lines = _resolve(path, bases).read_text(encoding="utf-8").splitlines()

    if match is None:
        selected = lines
    elif match.re is _RANGE:
        selected = _range_lines(lines, match, spec, path)
    else:
        selected = _section_lines(lines, match.group("name"), spec, path)
    return "\n".join(_without_markers(selected))


def include_expander(bases: Sequence[Path]) -> Callable[[Block], Block]:
    """Return a transform that expands the ``--8<--`` lines in a block.

    Each included line gets the include line's indentation in front of its own,
    as the docs build renders it. The block is not dedented again, so a section
    whose code is indented in its file (a method) stays indented, and a block
    holding only that include does not parse. ``bases`` are the folders an
    include path is relative to, searched in order.

    A ``--8<--`` line in any other form raises :class:`SnippetError`.
    """

    def expand(block: Block) -> Block:
        source = expand_includes(block.source, bases)
        if source == block.source:
            return block
        # The marker is read from the page, never from included code.
        return replace(block, source=source)

    return expand


def expand_includes(text: str, bases: Sequence[Path]) -> str:
    """Return ``text`` with each ``--8<--`` line replaced by the code it includes.

    Each included line gets the include line's indentation in front of its own.
    ``bases`` are the folders an include path is relative to, searched in
    order. A ``--8<--`` line in any other form raises :class:`SnippetError`.
    """
    lines = []
    changed = False
    for line in text.splitlines():
        match = _INCLUDE.match(line)
        if match is None:
            if _ANY_INCLUDE.match(line):
                raise SnippetError(f"unknown include form {line.strip()!r}")
            lines.append(line)
            continue
        changed = True
        indent = match.group("indent")
        code = read_include(match.group("spec"), bases)
        lines.extend(indent + part if part else part for part in code.split("\n"))
    if not changed:
        return text
    return "\n".join(lines) + "\n"


def load_blocks(
    path: Path, expand: Callable[[Block], Block] | None = None
) -> list[Block]:
    """Return the Python blocks of the file at ``path``, expanded by ``expand``.

    Raises :class:`SnippetError` naming the block's line when ``expand`` fails.
    """
    blocks = extract_blocks(path.read_text(encoding="utf-8"))
    if expand is None:
        return blocks
    expanded = []
    for block in blocks:
        try:
            expanded.append(expand(block))
        except SnippetError as exc:
            raise SnippetError(f"line {block.line}: {exc}") from None
    return expanded


def parse_problems(
    path: Path, label: str, expand: Callable[[Block], Block] | None = None
) -> list[str]:
    """List the blocks of ``path`` that cannot run for a reason in the page itself.

    A problem is an include that does not resolve, a ``python`` block that is a
    ``>>>`` REPL transcript, or a block that is not a fragment and does not
    parse. Each problem starts with ``label`` and the block's line.
    """
    try:
        blocks = load_blocks(path, expand)
    except SnippetError as exc:
        return [f"{label}: {exc}"]
    problems = []
    for block in blocks:
        first = next((line for line in block.source.splitlines() if line.strip()), "")
        if first.lstrip().startswith(">>>"):
            problems.append(
                f"{label}: line {block.line}: a '>>>' transcript; "
                "fence it as 'pycon', not 'python'"
            )
        elif not block.fragment:
            try:
                ast.parse(block.source)
            except SyntaxError as exc:
                problems.append(
                    f"{label}: line {block.line}: SyntaxError on line {exc.lineno} "
                    f"of the block: {exc.msg}"
                )
    return problems


# A child exits with this code when a file runs past its hard limit.
_STUCK_EXIT = 86
# A child exits with this code when its shutdown runs past the hard limit.
_SHUTDOWN_EXIT = 87
# A child exits with this code instead when, at that limit, a thread that a
# file left running past its cleanup step is still running, and no thread of a
# file that passed that step is.
_HELD_EXIT = 88

# The child-interpreter runner. argv[1] is a JSON file holding the files and
# their blocks, the per-file timeout, the hard limit, and the report path. For
# each file it builds a fresh namespace, runs the non-fragment blocks in order,
# initializes every Domain built for the file that registered an element, and
# then closes any unit of work or domain context the file left open, and checks
# that no non-daemon thread the file started is still running. It records the
# first failure (the block's starting line, "init" or "cleanup") and the
# starting lines of the blocks it did not run. A file the parent could
# not prepare carries an "error" and runs nothing.
#
# The report is a file of JSON lines, written and flushed as the child goes: a
# "step" line before each block, the init step and the cleanup step, a
# "lingering" line naming the threads a file left running, a "result" line
# after each file, and a "late" line after the last file naming any thread
# still running that no "lingering" line covers. If a file is still running at
# the hard limit, a watchdog thread ends the child, and the parent reads which
# step was running from the report. After the last file, another watchdog ends
# a thread join or an atexit handler that runs past the hard limit. Writing to
# a file keeps start-up logging and the blocks' own output out of it.
_RUNNER = """
import builtins
import json
import os
import signal
import sys
import tempfile
import threading
import types

import protean
import protean.fields
from protean.domain import Domain
from protean.utils.globals import _domain_context_stack, _uow_context_stack


class SnippetTimeout(BaseException):
    pass


def on_alarm(signum, frame):
    raise SnippetTimeout()


has_alarm = hasattr(signal, "setitimer")

# The first domain a process initializes loads the default adapters, and a
# busy machine can stretch that past a short timeout. Pay it here, before any
# file's timeout starts, so the first file that initializes a domain is not
# charged for it.
warm_up = Domain(name="snippet-runner-warm-up")
warm_up.init(traverse=False)
with warm_up.domain_context():
    warm_up_uow = protean.UnitOfWork()
    warm_up_uow.start()
    warm_up_uow.rollback()
del warm_up, warm_up_uow

# Record every Domain built while a file runs, so the init step reaches a
# Domain that a later block rebinds, deletes or stores out of the namespace.
# Hook ``__new__``, not ``__init__``: ``Domain.__init__`` names an unnamed
# domain after its caller's module, so its caller must stay the block.
built = []

# Give each Domain an empty root folder of its own. Every page's file sits
# under one docs folder, so a domain rooted there by its caller's file would
# claim the classes of every other domain on the page. ``__new__`` runs before
# ``__init__`` reads the variable, and a ``root_path`` argument still wins.
roots = tempfile.TemporaryDirectory()


def recording_new(cls, *args, **kwargs):
    instance = object.__new__(cls)
    built.append(instance)
    os.environ["DOMAIN_ROOT_PATH"] = tempfile.mkdtemp(dir=roots.name)
    return instance


Domain.__new__ = recording_new


# Python 3.14 defers annotations (PEP 649); earlier versions evaluate them
# when the module, function or class is defined. Evaluate the ones a block
# defined right after it runs, so a block that names an undefined type fails
# on every version.
def evaluate_annotations(obj, module):
    if not isinstance(obj, (type, types.FunctionType)) or obj.__module__ != module:
        return
    annotate = getattr(obj, "__annotate__", None)
    if annotate is not None:
        annotate(1)
    if isinstance(obj, type):
        for member in vars(obj).values():
            member = getattr(member, "__func__", member)
            if isinstance(member, property):
                member = member.fget
            if isinstance(member, types.FunctionType):
                evaluate_annotations(member, module)


# The registry keys an element by its qualified name and silently replaces an
# earlier class registered under the same name. Most elements are checked when
# their class body runs, so a block may redefine ``Order`` to show it growing.
# An upcaster is checked only at init, when its chain is built from each
# upcaster's edge: the event it targets and the versions it maps between. A
# block that reuses an upcaster name for a different edge drops the earlier
# edge from that check, so the file fails at that block. Reusing a name for the
# same edge drops nothing init would check, and passes.
class DuplicateElement(Exception):
    pass


def edge(cls):
    meta = cls.meta_
    target = meta.event_type
    return (getattr(target, "__name__", target), meta.from_version, meta.to_version)


def registered():
    records = {}
    for candidate in built:
        upcasters = candidate.registry._elements.get("UPCASTER", {})
        for qualname, record in upcasters.items():
            records[(id(candidate), qualname)] = record.cls
    return records


def check_no_replacement(earlier):
    for key, cls in registered().items():
        if key in earlier and edge(earlier[key]) != edge(cls):
            raise DuplicateElement(
                "%s replaces an upcaster of the same name for %s v%s to v%s;"
                " give each upcaster its own class name"
                % ((key[1],) + edge(earlier[key]))
            )

with open(sys.argv[1], encoding="utf-8") as handle:
    job = json.load(handle)
sys.path[:0] = job["pythonpath"]
timeout = job["timeout"]
report = open(job["report"], "a", encoding="utf-8")


def emit(record):
    report.write(json.dumps(record) + "\\n")
    report.flush()


# A file may push a domain context or open a unit of work and leave it open.
# Close both, so the next file cannot pass by using this file's domain.
# Rolling back and popping through the objects releases any session and runs
# the domain's teardown callbacks. Closing runs under its own timeout, because
# a rollback or a teardown callback is page code and can hang. Return the
# first problem, because the page left something it could not close. Whatever
# a timeout leaves on the stacks is dropped without running more page code.
#
# A rollback or teardown callback is page code, so its failure is read the way
# a block's is: anything it raises, ``SystemExit`` included, is the page's
# failure. Only the runner's own timeout and an interrupt pass through.
def close_one(close):
    try:
        close()
    except (SnippetTimeout, KeyboardInterrupt):
        raise
    except BaseException as exc:
        return "%s: %s" % (type(exc).__name__, exc)
    return None


def close_left_open():
    problem = None
    if has_alarm:
        signal.signal(signal.SIGALRM, on_alarm)
        signal.setitimer(signal.ITIMER_REAL, timeout)
    try:
        while (uow := _uow_context_stack.top) is not None:
            found = close_one(uow.rollback)
            problem = problem or found
            if _uow_context_stack.top is uow:
                _uow_context_stack.pop()
        while (context := _domain_context_stack.top) is not None:
            found = close_one(lambda: context.pop(None))
            problem = problem or found
            # Pop the stack directly only when pop() failed. A context pushed
            # twice is still on top after a clean pop, and popping it through
            # again is what runs its teardown.
            if found is not None and _domain_context_stack.top is context:
                _domain_context_stack.pop()
    except SnippetTimeout:
        problem = problem or "timed out after %s seconds" % timeout
    finally:
        if has_alarm:
            signal.setitimer(signal.ITIMER_REAL, 0)
        while _uow_context_stack.top is not None:
            _uow_context_stack.pop()
        while _domain_context_stack.top is not None:
            _domain_context_stack.pop()
    return problem


def start_watchdog():
    watchdog = threading.Timer(job["hard_timeout"], os._exit, args=(job["stuck_exit"],))
    watchdog.daemon = True
    watchdog.start()
    return watchdog


# Tag each thread with the file whose code started it: the running file when
# the main thread starts it, and the starting thread's file otherwise. A thread
# that a file's thread starts while a later file runs is then still the first
# file's thread.
current_file = None
start_thread = threading.Thread.start


def tagged_start(self):
    parent = threading.current_thread()
    if parent is threading.main_thread():
        self._snippet_file = current_file
    else:
        self._snippet_file = getattr(parent, "_snippet_file", None)
    return start_thread(self)


threading.Thread.start = tagged_start
# Bound once, so a block that replaces threading.enumerate cannot hide a thread.
enumerate_threads = threading.enumerate


def thread_name(thread):
    # A page's Thread subclass may override ``name``.
    try:
        return str(thread.name)
    except Exception:
        return object.__repr__(thread)


def live_threads(label):
    return [
        thread
        for thread in enumerate_threads()
        if getattr(thread, "_snippet_file", None) == label and not thread.daemon
    ]


reported = set()


def end_shutdown():
    # A reported thread that finished before the shutdown hung did not hold it
    # up, so only a reported thread still running here earns the held code. A
    # thread of an unreported file may have started after the "late" check, and
    # nothing else would report it, so it rules the held code out.
    files = {
        getattr(thread, "_snippet_file", None)
        for thread in enumerate_threads()
        if not thread.daemon
    }
    files.discard(None)
    held = bool(files) and files <= reported
    os._exit(job["held_exit"] if held else job["shutdown_exit"])


try:
    for index, item in enumerate(job["files"], start=job["first_index"]):
        label = item["file"]
        blocks = [b for b in item["blocks"] if not b["fragment"]]
        if item.get("error"):
            emit(
                {
                    "result": {
                        "file": label,
                        "failure": item["error"],
                        "not_run": [b["line"] for b in blocks],
                    }
                }
            )
            continue
        # Register the namespace as a real module: code that looks a class's
        # module up in ``sys.modules`` (dataclasses, typing) must find it.
        module = types.ModuleType("_dx_snippet_%d_" % index)
        sys.modules[module.__name__] = module
        namespace = module.__dict__
        namespace["__file__"] = item["path"]
        namespace["__builtins__"] = builtins
        for name in protean.__all__:
            namespace[name] = getattr(protean, name)
        for name in protean.fields.__all__:
            namespace[name] = getattr(protean.fields, name)
        built.clear()
        current_file = None
        namespace["domain"] = Domain(name="Snippet%d" % index)
        # Set after the prelude's Domain, so a thread that building it starts is
        # not the page's.
        current_file = label
        failure = None
        not_run = []
        step = None
        watchdog = start_watchdog()
        if has_alarm:
            # A block may replace the handler; put it back for every file.
            signal.signal(signal.SIGALRM, on_alarm)
            signal.setitimer(signal.ITIMER_REAL, timeout)
        try:
            try:
                try:
                    for position, block in enumerate(blocks):
                        step = "line %d" % block["line"]
                        not_run = [b["line"] for b in blocks[position + 1 :]]
                        emit({"step": step, "not_run": not_run})
                        padded = "\\n" * (block["line"] - 1) + block["source"]
                        before = {key: id(value) for key, value in namespace.items()}
                        earlier = registered()
                        # Domain() takes its root folder from the caller's file
                        # name; a relative name would resolve against the scratch
                        # folder.
                        exec(compile(padded, item["path"], "exec"), namespace)
                        check_no_replacement(earlier)
                        annotate = namespace.pop("__annotate__", None)
                        if annotate is not None:
                            annotate(1)
                        for key, value in list(namespace.items()):
                            if before.get(key) != id(value):
                                evaluate_annotations(value, namespace["__name__"])
                    not_run = []
                    step = "init"
                    emit({"step": step, "not_run": not_run})
                    for candidate in list(built):
                        if candidate.registry.elements:
                            candidate.init(traverse=False)
                finally:
                    if has_alarm:
                        signal.setitimer(signal.ITIMER_REAL, 0)
            except SnippetTimeout:
                failure = "%s: timed out after %s seconds" % (step, timeout)
            except KeyboardInterrupt:
                raise
            except BaseException as exc:
                failure = "%s: %s: %s" % (step, type(exc).__name__, exc)
            if failure is None:
                not_run = []
            # Closing gets its own hard limit, so a page whose block ran to the
            # timeout still has the full limit to close what it left open. A close
            # that ignores the timeout stops there, reported as the cleanup step.
            watchdog.cancel()
            watchdog = start_watchdog()
            emit({"step": "cleanup", "not_run": not_run})
            problem = close_left_open()
            if failure is None and problem is not None:
                failure = "cleanup: " + problem
            # Checked after closing, because a teardown callback may join a
            # thread the page started.
            lingering = [thread_name(thread) for thread in live_threads(label)]
            if lingering:
                # A live non-daemon thread holds up the child's exit whatever the
                # page's reported failure is, so the report records it even when
                # a block failed first.
                emit({"lingering": lingering})
                reported.add(label)
                if failure is None:
                    failure = "cleanup: " + "; ".join(
                        "thread %s is still running" % name for name in lingering
                    )
        finally:
            watchdog.cancel()
        emit({"result": {"file": label, "failure": failure, "not_run": not_run}})

    # A thread a file's thread started after that file's cleanup check, still
    # running now, holds up the exit as well.
    late = [
        "%s: thread %s" % (thread._snippet_file, thread_name(thread))
        for thread in enumerate_threads()
        if getattr(thread, "_snippet_file", None) not in (None, *reported)
        and not thread.daemon
    ]
    if late:
        emit({"late": late})
finally:
    report.close()
    # Interpreter shutdown joins every non-daemon thread and then runs the
    # atexit handlers. A daemon thread keeps running during both, so this
    # timer ends a thread join or an atexit handler that never finishes. It
    # starts here even when the loop above raised, because a thread a page
    # left running would otherwise hold the child until the outer timeout.
    shutdown_watchdog = threading.Timer(job["hard_timeout"], end_shutdown)
    shutdown_watchdog.daemon = True
    shutdown_watchdog.start()
"""


def _job_entry(
    root: Path, path: Path, expand: Callable[[Block], Block] | None
) -> dict[str, object]:
    error = None
    try:
        blocks = load_blocks(path, expand)
    except SnippetError as exc:
        error = str(exc)
        blocks = extract_blocks(path.read_text(encoding="utf-8"))
    return {
        "file": path.relative_to(root).as_posix(),
        "path": str(path),
        "error": error,
        "blocks": [
            {"line": b.line, "source": b.source, "fragment": b.fragment} for b in blocks
        ],
    }


def _read_report(path: Path) -> tuple[list[dict], dict | None, bool, list[str]]:
    """Return the four parts of a child's report that the parent reads.

    - the finished results
    - the last step after them
    - whether a file left a thread running past its cleanup step
    - the threads still running after the last file, from files that left no
      thread running past their cleanup step
    """
    results: list[dict] = []
    step = None
    lingering = False
    late: list[str] = []
    if not path.is_file():
        return results, step, lingering, late
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        if "result" in record:
            results.append(record["result"])
            step = None
        elif "lingering" in record:
            lingering = True
        elif "late" in record:
            late = record["late"]
        else:
            step = record
    return results, step, lingering, late


def run_snippets(
    root: Path,
    files: list[Path],
    tmp_path: Path,
    timeout: float = FILE_TIMEOUT,
    expand: Callable[[Block], Block] | None = None,
    pythonpath: Sequence[Path] = (),
) -> list[dict]:
    """Run each file's blocks in a child interpreter and return its results.

    Each result is ``{"file", "failure", "not_run"}``, with ``file`` relative
    to ``root``. ``expand`` transforms each block before it runs. A
    :class:`SnippetError` it raises becomes the file's failure, and none of the
    file's blocks run. ``pythonpath`` folders go at the front of the child's
    ``sys.path`` before the first file runs. A block can then import a package
    from one of them. A relative folder resolves against the caller's working
    directory, because the child runs in a temporary one.

    A file fails when it is still running at twice ``timeout`` or when it
    crashes the child. The failure names the step that was running. A new child
    then runs the files after it. A file fails at the cleanup step when it leaves a
    non-daemon thread running, unless it already failed at an earlier step. A
    watchdog ends the child's wait for its non-daemon threads and its
    ``atexit`` handlers at twice ``timeout``.

    Raises :class:`AssertionError` when a child stops outside a file. Also
    raises it when the last child exits with a non-zero code, or is killed,
    after reporting every file. One case is exempt. The shutdown watchdog ended
    the child. A thread was still running then. A file of that child had left
    that thread running past its cleanup step. Every thread still running then
    came from a file that did not pass that step.
    """
    work = tmp_path / "snippet-run"
    work.mkdir()
    entries = [_job_entry(root, path, expand) for path in files]
    hard_timeout = timeout * 2
    results: list[dict] = []
    attempt = 0
    while len(results) < len(entries):
        attempt += 1
        pending = entries[len(results) :]
        job = {
            "timeout": timeout,
            "hard_timeout": hard_timeout,
            "stuck_exit": _STUCK_EXIT,
            "shutdown_exit": _SHUTDOWN_EXIT,
            "held_exit": _HELD_EXIT,
            "report": str(work / f"report-{attempt}.jsonl"),
            "first_index": len(results),
            "pythonpath": [str(Path(folder).resolve()) for folder in pythonpath],
            "files": pending,
        }
        child = _run_child(work, attempt, job)
        done, step, lingering, late = _read_report(Path(job["report"]))
        results.extend(done)
        if len(results) == len(entries):
            _check_last_child(child, hard_timeout, lingering, late)
            break
        assert step is not None, (
            f"the snippet runner stopped outside a file ({child.stopped}):\n"
            f"{child.stderr[-4000:]}"
        )
        results.append(
            {
                "file": pending[len(done)]["file"],
                "failure": _child_failure(child, step, timeout, hard_timeout),
                "not_run": step["not_run"],
            }
        )
    return results


@dataclass(frozen=True)
class _ChildExit:
    """How one child interpreter ended."""

    returncode: int | None  # None when the parent killed the child.
    stuck: bool
    stopped: str
    stderr: str


def _run_child(work: Path, attempt: int, job: dict) -> _ChildExit:
    """Write ``job`` to a file and run the child interpreter on it."""
    job_path = work / f"job-{attempt}.json"
    job_path.write_text(json.dumps(job), encoding="utf-8")
    # Each file may use the hard limit for its blocks and again for its
    # cleanup, and the shutdown after the last file gets one more.
    budget = job["hard_timeout"] * (2 * len(job["files"]) + 1) + 60
    try:
        result = subprocess.run(
            [sys.executable, "-c", _RUNNER, str(job_path)],
            capture_output=True,
            text=True,
            cwd=work,
            stdin=subprocess.DEVNULL,
            check=False,
            timeout=budget,
        )
    except subprocess.TimeoutExpired as exc:
        raw = exc.stderr or ""
        stderr = raw.decode(errors="replace") if isinstance(raw, bytes) else raw
        return _ChildExit(None, True, "killed", stderr)
    return _ChildExit(
        result.returncode,
        result.returncode == _STUCK_EXIT,
        f"exit {result.returncode}",
        result.stderr,
    )


def _check_last_child(
    child: _ChildExit, hard_timeout: float, lingering: bool, late: list[str]
) -> None:
    """Fail unless the child that reported the last file exited as expected."""
    stopped = child.stopped
    if child.returncode in (_SHUTDOWN_EXIT, _HELD_EXIT):
        stopped += (
            f"; its shutdown was still running at {hard_timeout} "
            "seconds and the runner ended it"
        )
    if late:
        stopped += "; still running: " + "; ".join(late)
    # A thread a failed page left running holds up the shutdown until
    # the shutdown watchdog ends it. That failure already covers it.
    expected = lingering and not late and child.returncode == _HELD_EXIT
    assert child.returncode == 0 or expected, (
        f"the snippet runner stopped after its last file ({stopped}):\n"
        f"{child.stderr[-4000:]}"
    )


def _child_failure(
    child: _ChildExit, step: dict, timeout: float, hard_timeout: float
) -> str:
    """Return the failure of the file that was running when ``child`` stopped."""
    if child.stuck:
        return (
            f"{step['step']}: still running at {hard_timeout} seconds, "
            f"past the {timeout}-second timeout; the runner stopped it"
        )
    # A thread an earlier page left running can also end the child.
    # The step names the page that was running when it did.
    return (
        f"{step['step']}: the runner crashed ({child.stopped}): "
        f"{child.stderr[-2000:].strip()}"
    )


def describe(result: dict) -> str:
    """Return the problem line for a failed result: file, failure, blocks not run."""
    message = f"{result['file']}: {result['failure']}"
    if result["not_run"]:
        lines = ", ".join(str(line) for line in result["not_run"])
        message += f"; not run: blocks at lines {lines}"
    return message


def evaluate(results: list[dict], allowlist: frozenset[str]) -> list[str]:
    """Compare the results with the allowlist and list the problems."""
    problems = []
    seen = set()
    for result in results:
        label = result["file"]
        seen.add(label)
        problems.extend(evaluate_one(result, allowlist))
    problems.extend(
        f"{label}: is on the allowlist but has no python blocks to run; "
        "remove the entry"
        for label in sorted(allowlist - seen)
    )
    return problems


def evaluate_one(result: dict, allowlist: frozenset[str]) -> list[str]:
    """Compare one file's result with the allowlist and list its problems."""
    label = result["file"]
    if result["failure"] is None and label in allowlist:
        return [f"{label}: every block passes; remove {label!r} from the allowlist"]
    if result["failure"] is not None and label not in allowlist:
        return [describe(result)]
    return []
