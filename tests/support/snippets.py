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
The namespace is a module whose file name lies in an empty temporary folder.
It starts with a prelude: the field types from ``protean.fields``, the public
names from ``protean``, ``typing.Any``, the ``datetime`` and ``decimal``
modules, and ``domain``, a ``Domain`` rooted at that folder.

A block that builds a ``Domain`` (:func:`builds_domain`) starts a new module
in a new empty folder, with the same names and no ``domain``. That block and
the blocks after it run in the new module, until the next block that builds a
``Domain``. A ``Domain`` built in a block takes the block's folder as its root,
so a class declared with no ``domain=`` joins the ``Domain`` of its module at
``init()``. Before a block that builds a ``Domain`` runs, the runner calls
``init()`` on each ``Domain`` built for the earlier module that is still open,
and closes every ``Domain`` built for that module. The
prelude ``domain`` is the first of them. After the last block, it does the
same for the last module. A forward reference must therefore resolve by the
end of its module. A reference that is still unresolved there fails the file
at the ``init`` step. A block that uses a name an earlier module bound fails,
and so does a class statement after its domain's ``init()``.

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
import io
import itertools
import json
import re
import shutil
import subprocess
import sys
import textwrap
import tokenize
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from hooks.migration_guide import assemble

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
    # For a block with expanded includes, the page line of each source line.
    lines: tuple[int, ...] | None = field(default=None, compare=False, repr=False)

    def page_line(self, number: int) -> int:
        """Return the page line of source line ``number``, counted from 1.

        A line an include brought in is at the page line of its ``--8<--`` line.
        """
        if self.lines is None:
            return self.line + number - 1
        return self.lines[number - 1]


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
        expanded = _expand_lines(block.source, bases)
        if expanded is None:
            return block
        # The marker is read from the page, never from included code.
        return replace(
            block,
            source=_join(expanded),
            lines=tuple(block.line + index for _, index in expanded),
        )

    return expand


def expand_includes(text: str, bases: Sequence[Path]) -> str:
    """Return ``text`` with each ``--8<--`` line replaced by the code it includes.

    Each included line gets the include line's indentation in front of its own.
    ``bases`` are the folders an include path is relative to, searched in
    order. A ``--8<--`` line in any other form raises :class:`SnippetError`.
    """
    expanded = _expand_lines(text, bases)
    return text if expanded is None else _join(expanded)


def _join(expanded: list[tuple[str, int]]) -> str:
    return "\n".join(line for line, _ in expanded) + "\n"


def _expand_lines(text: str, bases: Sequence[Path]) -> list[tuple[str, int]] | None:
    """Return each line of the expanded ``text`` with the index of its source line.

    The index counts the lines of ``text`` from 0. Returns ``None`` when
    ``text`` has no include.
    """
    lines: list[tuple[str, int]] = []
    changed = False
    for index, line in enumerate(text.splitlines()):
        match = _INCLUDE.match(line)
        if match is None:
            if _ANY_INCLUDE.match(line):
                raise SnippetError(f"unknown include form {line.strip()!r}")
            lines.append((line, index))
            continue
        changed = True
        indent = match.group("indent")
        code = read_include(match.group("spec"), bases)
        lines.extend(
            (indent + part if part else part, index) for part in code.split("\n")
        )
    return lines if changed else None


def load_blocks(
    path: Path, expand: Callable[[Block], Block] | None = None
) -> list[Block]:
    """Return the Python blocks of the file at ``path``, expanded by ``expand``.

    Raises :class:`SnippetError` naming the block's line when ``expand`` fails.
    """
    blocks = extract_blocks(assemble(path))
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

# The script the child interpreter runs. Its docstring describes the job file
# it reads and the report it writes.
_RUNNER = Path(__file__).parent / "snippet_runner" / "snippet_child.py"


def _job_entry(
    root: Path, path: Path, expand: Callable[[Block], Block] | None
) -> dict[str, object]:
    error = None
    try:
        blocks = load_blocks(path, expand)
    except SnippetError as exc:
        error = str(exc)
        blocks = extract_blocks(assemble(path))
    return {
        "file": path.relative_to(root).as_posix(),
        "path": str(path),
        "error": error,
        "blocks": [
            {
                "line": b.line,
                "source": b.source,
                "fragment": b.fragment,
                "builds_domain": builds_domain(b.source),
            }
            for b in blocks
        ],
    }


def builds_domain(source: str) -> bool:
    """Return whether ``source`` calls ``Domain(`` outside a comment or string.

    A source that does not tokenize returns ``False``.
    """
    try:
        tokens = [
            token
            for token in tokenize.generate_tokens(io.StringIO(source).readline)
            if token.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT)
        ]
    except (tokenize.TokenError, SyntaxError):
        return False
    return any(
        token.type == tokenize.NAME
        and token.string == "Domain"
        and following.exact_type == tokenize.LPAR
        for token, following in itertools.pairwise(tokens)
    )


def read_domains(tmp_path: Path) -> dict[str, list[dict]]:
    """Return each file's Domains from the reports of a :func:`run_snippets` run.

    ``tmp_path`` is the folder passed to :func:`run_snippets`. Each Domain is
    ``{"name", "root", "elements", "closed_before"}``. ``elements`` holds the
    qualified names in its registry after the file ran. ``closed_before`` is
    the line of the block that the runner closed it before, or ``None`` when
    it closed at the end of the file.
    """
    domains: dict[str, list[dict]] = {}
    for report in sorted((tmp_path / "snippet-run").glob("report-*.jsonl")):
        for line in report.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            if "domains" in record:
                domains[record["domains"]["file"]] = record["domains"]["domains"]
    return domains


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
        elif "domains" in record:
            pass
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
    shutdown_timeout: float | None = None,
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
    ``atexit`` handlers at ``shutdown_timeout``, or at twice ``timeout`` when
    that is ``None``.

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
    if shutdown_timeout is None:
        shutdown_timeout = hard_timeout
    results: list[dict] = []
    attempt = 0
    while len(results) < len(entries):
        attempt += 1
        pending = entries[len(results) :]
        job = {
            "timeout": timeout,
            "hard_timeout": hard_timeout,
            "shutdown_timeout": shutdown_timeout,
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
            _check_last_child(child, shutdown_timeout, lingering, late)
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
    # Run the copy in the scratch folder. The prelude's Domain then takes that
    # folder as its root and finds no ``domain.toml`` above it. The folder is
    # on the child's ``sys.path``, after any folders the caller passes.
    runner = work / _RUNNER.name
    shutil.copyfile(_RUNNER, runner)
    # Each file may use the hard limit for its blocks and again for its
    # cleanup, and the shutdown after the last file has its own limit.
    files_budget = job["hard_timeout"] * 2 * len(job["files"])
    budget = files_budget + job["shutdown_timeout"] + 60
    try:
        result = subprocess.run(
            [sys.executable, str(runner), str(job_path)],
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
    child: _ChildExit, shutdown_timeout: float, lingering: bool, late: list[str]
) -> None:
    """Fail unless the child that reported the last file exited as expected."""
    stopped = child.stopped
    if child.returncode in (_SHUTDOWN_EXIT, _HELD_EXIT):
        stopped += (
            f"; its shutdown was still running at {shutdown_timeout} "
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
