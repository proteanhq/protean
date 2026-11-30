"""No test runs Python code that it keeps in a string.

Ruff and mypy never check code inside a string, so a stale name in it fails
only at run time, with the child's output as the only error message. The
"Keep code that a test runs in a real file" section of
``docs/community/contributing/testing.md`` gives the patterns to use instead.

The guard finds every string constant under ``tests/`` that parses as a Python
module with a top-level ``import``, ``def`` or ``class``, and that a test runs:
writes to a file, passes to ``exec``, or hands to ``python -c``. It follows a
string through a name bound to it and through helper functions that write or
run one of their parameters. A string reached through a loop variable or a
container is not followed.

``code_strings_snapshot.txt`` lists the strings that were on ``main`` when the
guard was added. A new string fails the guard, and a converted string must leave
the snapshot, so the list only shrinks. ``EXEMPT`` holds strings that stay
strings on purpose, each with its reason.
"""

from __future__ import annotations

import ast
import functools
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
REPO_ROOT = TESTS.parent
SNAPSHOT = TESTS / "code_strings_snapshot.txt"

# Strings that stay strings on purpose, keyed like the snapshot, with the reason.
EXEMPT: dict[str, str] = {}

SINK_METHODS = frozenset({"write_text", "write", "writelines"})
SINK_FUNCTIONS = frozenset({"exec"})
DEFINITIONS = (
    ast.Import,
    ast.ImportFrom,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
)

pytestmark = pytest.mark.no_test_domain


def _is_code(text: str) -> bool:
    """Return whether ``text`` is a multi-line module with a top-level definition."""
    if "\n" not in text:
        return False
    try:
        module = ast.parse(textwrap.dedent(text))
    except SyntaxError:
        return False
    return any(isinstance(node, DEFINITIONS) for node in module.body)


def _literal_text(node: ast.expr) -> str | None:
    """Return the text of a string literal or f-string, with each field as ``x``."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value if isinstance(part, ast.Constant) else "x"
            for part in node.values
        )
    return None


def _call_name(call: ast.Call) -> str:
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    if isinstance(call.func, ast.Name):
        return call.func.id
    return ""


class _Module:
    """The code strings in one test file, and the places that run them."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.rel = path.relative_to(REPO_ROOT).as_posix()
        self.tree = ast.parse(path.read_text())
        self.scopes: dict[ast.AST, str] = {}
        self.code_names: dict[tuple[str, str], str] = {}
        self._index(self.tree, "")

    def _index(self, node: ast.AST, scope: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                inner = f"{scope}.{child.name}" if scope else child.name
                self.scopes[child] = inner
                self._index(child, inner)
                continue
            if isinstance(child, ast.Assign | ast.AnnAssign):
                self._record_code_names(child, scope)
            self.scopes.setdefault(child, scope)
            self._index(child, scope)

    def _record_code_names(self, node: ast.Assign | ast.AnnAssign, scope: str) -> None:
        """Remember each name that ``node`` binds to a code string."""
        if node.value is None or self._code_text(node.value) is None:
            return
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if isinstance(target, ast.Name):
                key = f"{scope}:{target.id}" if scope else target.id
                self.code_names[(scope, target.id)] = key

    def _code_text(self, node: ast.expr) -> str | None:
        """Return the code text ``node`` builds, or None when it builds no code."""
        if isinstance(node, ast.Call) and _call_name(node) == "dedent" and node.args:
            node = node.args[0]
        text = _literal_text(node)
        return text if text is not None and _is_code(text) else None

    def code_in(self, node: ast.expr, scope: str) -> Iterator[str]:
        """Yield the key of each code string that ``node`` reads."""
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name):
                for owner in _enclosing(scope):
                    key = self.code_names.get((owner, sub.id))
                    if key is not None:
                        yield key
                        break
            elif isinstance(sub, ast.expr) and self._code_text(sub) is not None:
                yield scope or "<module>"

    def functions(self) -> Iterator[ast.FunctionDef | ast.AsyncFunctionDef]:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                yield node

    def calls(self) -> Iterator[tuple[ast.Call, str]]:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call):
                yield node, self.scopes.get(node, "")


def _enclosing(scope: str) -> Iterator[str]:
    """Yield ``scope`` and each scope around it, out to the module."""
    parts = scope.split(".") if scope else []
    for end in range(len(parts), -1, -1):
        yield ".".join(parts[:end])


def _run_args(call: ast.Call, sinks: dict[str, set[int]]) -> list[ast.expr]:
    """Return the arguments of ``call`` that it writes to a file or runs."""
    name = _call_name(call)
    if name in SINK_METHODS or name in SINK_FUNCTIONS:
        return [*call.args, *(kw.value for kw in call.keywords)]
    program = _python_c_args(call)
    if program:
        return program
    if name in sinks:
        return [call.args[i] for i in sinks[name] if i < len(call.args)]
    return []


def _python_c_args(call: ast.Call) -> list[ast.expr]:
    """Return the items after ``-c`` in a command list that ``call`` receives."""
    for arg in call.args:
        if not isinstance(arg, ast.List | ast.Tuple):
            continue
        for index, item in enumerate(arg.elts):
            if isinstance(item, ast.Constant) and item.value == "-c":
                return list(arg.elts[index + 1 :])
    return []


def _helper_sinks(modules: list[_Module]) -> dict[str, set[int]]:
    """Map each helper name to the positions of the parameters it writes or runs."""
    sinks: dict[str, set[int]] = {}
    changed = True
    while changed:
        changed = False
        for module in modules:
            for func in module.functions():
                positions = _params_run_by(func, sinks)
                known = sinks.get(func.name, set())
                if positions - known:
                    sinks[func.name] = known | positions
                    changed = True
    return sinks


def _params_run_by(
    func: ast.FunctionDef | ast.AsyncFunctionDef, sinks: dict[str, set[int]]
) -> set[int]:
    """Return the positions of the parameters that ``func`` writes or runs."""
    params = [a.arg for a in [*func.args.posonlyargs, *func.args.args]]
    calls = (node for node in ast.walk(func) if isinstance(node, ast.Call))
    return {
        params.index(sub.id)
        for call in calls
        for arg in _run_args(call, sinks)
        for sub in ast.walk(arg)
        if isinstance(sub, ast.Name) and sub.id in params
    }


@functools.cache
def _run_code_strings() -> frozenset[str]:
    """Return ``path::key`` for every code string under ``tests/`` that a test runs."""
    modules = [_Module(path) for path in sorted(TESTS.rglob("*.py"))]
    sinks = _helper_sinks(modules)
    found: set[str] = set()
    for module in modules:
        for call, scope in module.calls():
            for arg in _run_args(call, sinks):
                for key in module.code_in(arg, scope):
                    found.add(f"{module.rel}::{key}")
    return frozenset(found)


def _snapshot() -> set[str]:
    lines = SNAPSHOT.read_text().splitlines()
    return {line for line in lines if line and not line.startswith("#")}


def test_no_new_test_runs_code_from_a_string() -> None:
    new = sorted(_run_code_strings() - _snapshot() - EXEMPT.keys())
    assert not new, (
        "These tests run Python code kept in a string, which ruff and mypy never "
        "check:\n  "
        + "\n  ".join(new)
        + "\nMove the code into a real .py file, as the 'Keep code that a test runs "
        "in a real file' section of docs/community/contributing/testing.md "
        "describes."
    )


def test_the_snapshot_lists_only_strings_that_remain() -> None:
    stale = sorted(_snapshot() - _run_code_strings())
    assert not stale, (
        "These snapshot entries no longer match a code string. Remove them from "
        "tests/code_strings_snapshot.txt:\n  " + "\n  ".join(stale)
    )


def test_every_exemption_matches_a_code_string() -> None:
    stale = sorted(EXEMPT.keys() - _run_code_strings())
    assert not stale, f"Remove these EXEMPT entries, which match nothing: {stale}"
