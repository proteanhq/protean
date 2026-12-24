"""Find which functions, classes and imports of a Python file two versions differ in."""

import ast
import io
import tokenize
from collections.abc import Iterator
from dataclasses import dataclass
from difflib import SequenceMatcher
from enum import Enum, auto

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_DOCUMENTED = (ast.Module, ast.ClassDef, *_FUNCTIONS)


class OwnerKind(Enum):
    """What a line of code belongs to."""

    FUNCTION = auto()
    DECORATOR = auto()
    CLASS = auto()
    IMPORT = auto()
    MODULE = auto()


@dataclass(frozen=True)
class Owner:
    """The part of a file that a line belongs to.

    A line of a nested function or of a class inside a function belongs to the
    outermost function. `name` is the qualified name, and is empty for an import
    line and for other module-level code.
    """

    kind: OwnerKind
    name: str = ""


_IMPORT = Owner(OwnerKind.IMPORT)
_MODULE = Owner(OwnerKind.MODULE)


class SourceFile:
    """One version of a Python file, with the owner of each line of code.

    Args:
        text: The source of the file.

    Raises:
        SyntaxError: The source does not parse.
    """

    def __init__(self, text: str) -> None:
        self._lines = text.replace("\r\n", "\n").split("\n")
        tree = ast.parse("\n".join(self._lines))
        self._owners: dict[int, Owner] = {}
        # The lines of each function's body. Several functions can share a name,
        # as the getter and the setter of a property do.
        self.function_bodies: dict[str, list[tuple[int, int]]] = {}
        self._classes: set[str] = set()
        self._assign_owners(tree, "")
        self._code = self._code_lines(tree)

    def _assign_owners(self, parent: ast.AST, prefix: str) -> None:
        for node in ast.iter_child_nodes(parent):
            if isinstance(node, _FUNCTIONS):
                self._assign_function(node, prefix + node.name)
            elif isinstance(node, ast.ClassDef):
                name = prefix + node.name
                self._classes.add(name)
                self._assign(node, Owner(OwnerKind.CLASS, name))
                self._assign_owners(node, f"{name}.")
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                if not prefix and self._has_own_lines(node):
                    self._assign(node, _IMPORT)
            elif isinstance(node, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                # A definition or an import can be inside `if` or `try`.
                self._assign_owners(node, prefix)

    def _assign_function(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef, name: str
    ) -> None:
        self._assign(node, Owner(OwnerKind.FUNCTION, name))
        for line in range(_first_line(node), node.lineno):
            self._owners[line] = Owner(OwnerKind.DECORATOR, name)
        body = (_first_line(node.body[0]), node.end_lineno or node.lineno)
        self.function_bodies.setdefault(name, []).append(body)

    def _assign(self, node: ast.stmt, owner: Owner) -> None:
        for line in range(_first_line(node), (node.end_lineno or node.lineno) + 1):
            self._owners[line] = owner

    def _has_own_lines(self, node: ast.stmt) -> bool:
        """Whether no other code shares a line with the statement."""
        (first, start), (last, end) = self._span(node)
        before = self._lines[first - 1][:start].strip()
        after = self._lines[last - 1][end:].strip()
        return not before and (not after or after.startswith("#"))

    def _code_lines(self, tree: ast.Module) -> dict[int, str]:
        """Return each line that holds code, without its comment or docstring."""
        code = dict(enumerate(self._lines, start=1))
        docstrings = [
            docstring
            for node in ast.walk(tree)
            if isinstance(node, _DOCUMENTED) and (docstring := _docstring(node))
        ]
        for start, end in [*self._comments(), *map(self._span, docstrings)]:
            _blank(code, start, end)
        inside_strings = _lines_inside_strings(tree, docstrings)
        return {
            line: text if line in inside_strings else text.rstrip()
            for line, text in code.items()
            if text.strip() or line in inside_strings
        }

    def _comments(self) -> Iterator[tuple[tuple[int, int], tuple[int, int]]]:
        readline = io.StringIO("\n".join(self._lines)).readline
        try:
            for token in tokenize.generate_tokens(readline):
                if token.type == tokenize.COMMENT:
                    yield token.start, token.end
        except tokenize.TokenError as exc:
            # `ast` accepts a few files that `tokenize` refuses.
            raise SyntaxError(str(exc)) from exc

    def _span(
        self, node: ast.expr | ast.stmt
    ) -> tuple[tuple[int, int], tuple[int, int]]:
        end_line, end_offset = node.end_lineno or node.lineno, node.end_col_offset or 0
        return (
            (node.lineno, self._column(node.lineno, node.col_offset)),
            (end_line, self._column(end_line, end_offset)),
        )

    def _column(self, line: int, byte_offset: int) -> int:
        """Return the character column of a UTF-8 byte offset, which `ast` reports."""
        return len(self._lines[line - 1].encode()[:byte_offset].decode())

    def defines(self, name: str) -> bool:
        """Whether the file has a function or a class of this qualified name."""
        return name in self.function_bodies or name in self._classes

    def code_by_owner(self) -> dict[Owner, list[str]]:
        """Return the code of each owner, line by line."""
        code: dict[Owner, list[str]] = {}
        for line, text in self._code.items():
            code.setdefault(self._owners.get(line, _MODULE), []).append(text)
        return code

    def owner_order(self, owners: set[Owner]) -> list[tuple[Owner, str]]:
        """Return `owners` in file order.

        A function has one entry per unbroken run of lines. Other code has one
        entry per line, with its text, so a line that moves past a function shows.
        """
        order: list[tuple[Owner, str]] = []
        for line, text in self._code.items():
            owner = self._owners.get(line, _MODULE)
            entry = (owner, "" if owner.kind is OwnerKind.FUNCTION else text)
            if owner in owners and (not order or order[-1] != entry):
                order.append(entry)
        return order


def _first_line(node: ast.stmt) -> int:
    decorators = getattr(node, "decorator_list", [])
    return min([node.lineno, *(decorator.lineno for decorator in decorators)])


def _docstring(
    node: ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef,
) -> ast.Constant | None:
    if not node.body or not isinstance(node.body[0], ast.Expr):
        return None
    value = node.body[0].value
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return value
    return None


def _lines_inside_strings(tree: ast.Module, docstrings: list[ast.Constant]) -> set[int]:
    """Return the lines of multi-line strings, where a blank line is data."""
    left_out = {id(docstring) for docstring in docstrings}
    lines: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.Constant, ast.JoinedStr))
            and node.end_lineno is not None
            and node.end_lineno > node.lineno
            and id(node) not in left_out
        ):
            lines.update(range(node.lineno, node.end_lineno + 1))
    return lines


def _blank(code: dict[int, str], start: tuple[int, int], end: tuple[int, int]) -> None:
    """Remove the text between two positions from the lines that hold it."""
    (first, first_column), (last, last_column) = start, end
    after = code[last][last_column:]
    code[first] = code[first][:first_column] + (after if first == last else "")
    if first != last:
        for line in range(first + 1, last):
            code[line] = ""
        code[last] = after


def changed_owners(old: SourceFile, new: SourceFile) -> list[Owner]:
    """Return the owner of every line of code that differs, in a stable order.

    A docstring, a comment or a blank line is no code. When code moved within the
    file, the owners that swapped places count as changed, because module-level code
    runs in order.
    """
    before, after = old.code_by_owner(), new.code_by_owner()
    changed = [
        owner
        for owner in dict.fromkeys([*before, *after])
        if before.get(owner) != after.get(owner)
    ]
    same = (before.keys() & after.keys()) - set(changed)
    old_order, new_order = old.owner_order(same), new.owner_order(same)
    matcher = SequenceMatcher(None, old_order, new_order, autojunk=False)
    moves = [code for code in matcher.get_opcodes() if code[0] != "equal"]
    if moves:
        # The code between the ends of a move swapped places with what moved.
        moved = [
            *old_order[moves[0][1] : moves[-1][2]],
            *new_order[moves[0][3] : moves[-1][4]],
        ]
        changed += [owner for owner, _ in moved]
    return list(dict.fromkeys(changed))
