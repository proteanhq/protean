"""A parsed Python file, with its text positions and its edits."""

from __future__ import annotations

import ast
import io
import re
import tokenize
from dataclasses import dataclass, replace
from pathlib import Path

_LINE_RE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$")
_LEADING_BLANKS_RE = re.compile(r"\A(?:[ \t\f]*(?:\r\n|\r|\n))+")

# The statements whose first line is a header that ends with a colon.
COMPOUND = (
    ast.ClassDef,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.TryStar,
    ast.Match,
    ast.ExceptHandler,
    ast.match_case,
)


@dataclass(frozen=True)
class Edit:
    """Replace the text from character offset ``start`` to ``end`` with ``text``."""

    start: int
    end: int
    text: str
    # The text is a new import group, which a blank line separates from the code below.
    opens_group: bool = False


class SourceFile:
    """The text and syntax tree of one ``.py`` file.

    Every offset the class returns counts characters of ``text``. ``ast``
    reports columns in UTF-8 bytes, and the class converts them.
    """

    def __init__(
        self, path: Path, text: str, tree: ast.Module, *, encoding: str = "utf-8"
    ) -> None:
        self.path = path
        # The encoding of the file on disk. ``utf-8-sig`` keeps a byte order mark.
        self.encoding = encoding
        self.text = text
        self.tree = tree
        self._lines: list[str] = _LINE_RE.findall(text)
        self._starts: list[int] = []
        offset = 0
        for line in self._lines:
            self._starts.append(offset)
            offset += len(line)
        self._starts.append(offset)
        self.newline = _first_newline(self._lines)
        self.parents: dict[ast.AST, ast.AST] = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
        self._tokens: list[tokenize.TokenInfo] | None = None

    # --- positions -------------------------------------------------------

    def line_start(self, lineno: int) -> int:
        """Return the offset of the first character of line ``lineno``."""
        index = min(max(lineno - 1, 0), len(self._starts) - 1)
        return self._starts[index]

    def offset(self, lineno: int, col: int) -> int:
        """Return the offset of byte column ``col`` on line ``lineno``."""
        line = self.line(lineno)
        chars = len(line.encode("utf-8")[:col].decode("utf-8", errors="ignore"))
        return self.line_start(lineno) + chars

    def line(self, lineno: int) -> str:
        """Return line ``lineno`` with its line break."""
        if 1 <= lineno <= len(self._lines):
            return self._lines[lineno - 1]
        return ""

    def indent(self, lineno: int) -> str:
        """Return the spaces and tabs that start line ``lineno``."""
        line = self.line(lineno)
        return line[: len(line) - len(line.lstrip(" \t"))]

    def start(self, node: ast.AST) -> int:
        """Return the character offset where ``node`` starts."""
        return self.offset(node.lineno, node.col_offset)  # type: ignore[attr-defined]

    def end(self, node: ast.AST) -> int:
        """Return the character offset where ``node`` ends."""
        return self.offset(node.end_lineno, node.end_col_offset)  # type: ignore[attr-defined]

    def segment(self, node: ast.AST) -> str:
        """Return the source text of ``node``."""
        return self.text[self.start(node) : self.end(node)]

    def lineno_of(self, offset: int) -> int:
        """Return the line number that holds ``offset``."""
        low, high = 0, len(self._starts) - 1
        while low < high:
            middle = (low + high + 1) // 2
            if self._starts[middle] <= offset:
                low = middle
            else:
                high = middle - 1
        return low + 1

    # --- tokens ----------------------------------------------------------

    def tokens(self) -> list[tokenize.TokenInfo]:
        """Return the tokens of the file, read once."""
        if self._tokens is None:
            readline = io.StringIO(self.text).readline
            self._tokens = list(tokenize.generate_tokens(readline))
        return self._tokens

    def token_offset(self, position: tuple[int, int]) -> int:
        """Return the offset of a ``tokenize`` position, whose column counts characters."""
        return self.line_start(position[0]) + position[1]

    def header_start(self, node: ast.AST) -> int:
        """Return the offset where the header of compound statement ``node`` starts."""
        if isinstance(node, ast.match_case):
            pattern_start = self.start(node.pattern)
            keyword = None
            for token in self.tokens():
                if self.token_offset(token.start) >= pattern_start:
                    break
                if token.type == tokenize.NAME and token.string == "case":
                    keyword = token
            return self.token_offset(keyword.start) if keyword else pattern_start
        return self.start(node)

    def header_end(self, node: ast.AST) -> int:
        """Return the offset just after the colon that ends the header of ``node``."""
        start = self.header_start(node)
        depth = 0
        for token in self.tokens():
            if self.token_offset(token.start) < start or token.type != tokenize.OP:
                continue
            if token.string in "([{":
                depth += 1
            elif token.string in ")]}":
                depth -= 1
            elif token.string == ":" and depth == 0:
                return self.token_offset(token.end)
        return self.end(node)

    def class_name_end(self, node: ast.ClassDef) -> int:
        """Return the offset after the class name and its type parameters, if any."""
        start = self.start(node)
        tokens = [t for t in self.tokens() if self.token_offset(t.start) >= start]
        index = next(
            i
            for i, token in enumerate(tokens)
            if token.type == tokenize.NAME and token.string == node.name
        )
        if not getattr(node, "type_params", None):
            return self.token_offset(tokens[index].end)
        return self._bracket_end(tokens[index + 1 :])

    def _bracket_end(self, tokens: list[tokenize.TokenInfo]) -> int:
        """Return the offset after the ``]`` that closes the ``[`` opening ``tokens``."""
        depth = 0
        for token in tokens:
            if token.type == tokenize.OP:
                depth += {"[": 1, "]": -1}.get(token.string, 0)
            if depth == 0:
                return self.token_offset(token.end)
        raise ValueError("unclosed type parameter list")

    def holds_comment(self, start: int, end: int) -> bool:
        """Return whether a comment starts between the offsets ``start`` and ``end``."""
        return any(
            token.type == tokenize.COMMENT
            and start <= self.token_offset(token.start) < end
            for token in self.tokens()
        )

    # --- edits -----------------------------------------------------------

    def fills_lines(self, node: ast.stmt) -> bool:
        """Return whether ``node`` shares its lines with nothing but a trailing comment."""
        line_start, line_end = self.statement_lines(node)
        after = self.text[self.end(node) : line_end].strip()
        before = self.text[line_start : self.start(node)].strip()
        return not before and (not after or after.startswith("#"))

    def delete_lines(self, lineno: int, end_lineno: int) -> Edit:
        """Return the edit that deletes lines ``lineno`` to ``end_lineno``.

        When a blank line or the end of the file follows, the deletion takes the
        blank lines before it too, so the code around it keeps the blank lines
        it had before the deleted lines.
        """
        first = lineno
        if not self.line(end_lineno + 1).strip():
            first = self._first_blank_above(lineno)
        return Edit(self.line_start(first), self.line_start(end_lineno + 1), "")

    def _first_blank_above(self, lineno: int) -> int:
        """Return the first of the blank lines directly above ``lineno``, or ``lineno``."""
        first = lineno
        while first > 1 and not self.line(first - 1).strip():
            # An empty line after a backslash ends the statement above it.
            if self._continues(first - 2):
                break
            first -= 1
        return first

    def _continues(self, lineno: int) -> bool:
        """Return whether a backslash joins line ``lineno`` to the next one."""
        if not self.line(lineno).rstrip("\r\n").endswith("\\"):
            return False
        # A backslash that ends a comment is part of the comment.
        return not self.holds_comment(
            self.line_start(lineno), self.line_start(lineno + 1)
        )

    def rewrite(self, edits: list[Edit]) -> str:
        """Return the text with ``edits`` applied and the blank lines around them settled.

        The text does not open with a blank line unless the old text did.

        Raises:
            ValueError: When edits overlap.
        """
        edits = self._join_deletions(edits)
        edits = self.keep_lines_before_insertions(edits)
        text = self.apply(self._set_groups_apart(edits))
        return text if _opens_blank(self.text) else _LEADING_BLANKS_RE.sub("", text)

    def keep_lines_before_insertions(self, edits: list[Edit]) -> list[Edit]:
        """Return ``edits`` with the blank lines above each insertion settled.

        Only an insertion of text at the start of a line counts.

        - A deletion with blank text alone before an insertion inside it starts at
          that insertion, or at the first one when it holds several.
        - A deletion of code that ends where an insertion starts begins at its
          first line of code. When the inserted text opens with a blank line, a
          deletion of whole lines takes the blank lines above it instead.
        """
        inserted = self._inserted_lines(edits)
        kept: list[Edit] = []
        for edit in edits:
            if not edit.text:
                edit = self._make_room(inserted, edit)
                first = min(
                    (i for i in inserted if edit.start < i < edit.end), default=None
                )
                if first is None and self._takes_the_place(inserted, edit.end):
                    first = self._first_code_line(edit)
                if first is not None and not self.text[edit.start : first].strip():
                    edit = Edit(first, edit.end, "")
            kept.append(edit)
        return kept

    def _inserted_lines(self, edits: list[Edit]) -> dict[int, str]:
        """Return the first text that ``edits`` insert at the start of each line, by offset."""
        inserted: dict[int, str] = {}
        for edit in edits:
            if edit.start == edit.end and edit.text and self._starts_line(edit.start):
                inserted.setdefault(edit.start, edit.text)
        return inserted

    def _takes_the_place(self, inserted: dict[int, str], end: int) -> bool:
        """Return whether text inserted at ``end`` stands where a deletion up to ``end`` stood."""
        return end in inserted and not _opens_blank(inserted[end])

    def _first_code_line(self, edit: Edit) -> int | None:
        """Return where the first line with code inside ``edit`` starts, or ``None``."""
        offset = edit.start
        for line in _LINE_RE.findall(self.text[edit.start : edit.end]):
            if line.strip():
                return offset
            offset += len(line)
        return None

    def _make_room(self, inserted: dict[int, str], edit: Edit) -> Edit:
        """Return deletion ``edit`` with the blank lines above it when the text that follows brings its own."""
        code = self._deleted_code(edit)
        if code is None or not _opens_blank(inserted.get(edit.end, "")):
            return edit
        first = self._first_blank_above(self.lineno_of(code))
        return Edit(self.line_start(first), edit.end, "")

    def _join_deletions(self, edits: list[Edit]) -> list[Edit]:
        """Return ``edits`` with whole-line deletions that touch joined into one.

        Two deletions stay apart when an insertion starts between the code that
        each of them deletes.

        :meth:`delete_lines` reads the line after one statement, and that line can
        be a statement that another edit deletes.
        """
        inserted = self._inserted_lines(edits)
        joined: list[Edit] = []
        run: list[Edit] = []
        for edit in sorted(edits, key=lambda e: (e.start, e.end)):
            code = self._deleted_code(edit)
            if code is None:
                joined.append(edit)
                continue
            if run and (
                run[-1].end != edit.start
                or any(edit.start <= offset <= code for offset in inserted)
            ):
                joined.append(self._one_deletion(run))
                run = []
            run.append(edit)
        if run:
            joined.append(self._one_deletion(run))
        return joined

    def _one_deletion(self, run: list[Edit]) -> Edit:
        """Return the edit that deletes the lines of every deletion in ``run``."""
        if len(run) == 1:
            return run[0]
        code = self._first_code_line(run[0])
        assert code is not None
        return self.delete_lines(self.lineno_of(code), self.lineno_of(run[-1].end - 1))

    def _deleted_code(self, edit: Edit) -> int | None:
        """Return where the code starts that ``edit`` deletes as whole lines, or ``None``."""
        if edit.text or not (
            self._starts_line(edit.start) and self._starts_line(edit.end)
        ):
            return None
        return self._first_code_line(edit)

    def _starts_line(self, offset: int) -> bool:
        """Return whether a line starts at ``offset``, or the text ends there."""
        return self.line_start(self.lineno_of(offset)) == offset

    def _set_groups_apart(self, edits: list[Edit]) -> list[Edit]:
        """Return ``edits`` with a blank line after each new import group that needs one."""
        apart: list[Edit] = []
        for edit in edits:
            if edit.opens_group:
                others = [e for e in edits if e is not edit]
                below = self.apply(others, start=edit.start)
                if not _opens_blank(below):
                    edit = replace(edit, text=edit.text + self.newline)
            apart.append(edit)
        return apart

    def statement_lines(self, node: ast.stmt) -> tuple[int, int]:
        """Return the offsets of the whole lines that statement ``node`` spans."""
        return self.line_start(node.lineno), self.line_start(node.end_lineno + 1)  # type: ignore[operator]

    def apply(self, edits: list[Edit], start: int = 0, end: int | None = None) -> str:
        """Return ``text[start:end]`` with every edit that lies inside it applied.

        Raises:
            ValueError: When edits overlap.
        """
        end = len(self.text) if end is None else end
        # An insertion sorts before a deletion that starts at the same offset, so
        # the two apply in turn and do not overlap.
        inside = sorted(
            (e for e in edits if start <= e.start and e.end <= end),
            key=lambda e: (e.start, e.end),
        )
        parts = []
        cursor = start
        for edit in inside:
            if edit.start < cursor:
                raise ValueError(f"Edits overlap at offset {edit.start} of {self.path}")
            parts.append(self.text[cursor : edit.start])
            parts.append(edit.text)
            cursor = edit.end
        parts.append(self.text[cursor:end])
        return "".join(parts)


def _opens_blank(text: str) -> bool:
    """Return whether the first line of ``text`` is blank. Empty text has no line."""
    return _LEADING_BLANKS_RE.match(text) is not None


def _first_newline(lines: list[str]) -> str:
    for line in lines:
        for ending in ("\r\n", "\r", "\n"):
            if line.endswith(ending):
                return ending
    return "\n"


def read_source(path: Path) -> SourceFile:
    """Read and parse the file at ``path``, in the encoding its first lines declare.

    Raises:
        SyntaxError: When the file does not decode in its encoding or Python
            cannot parse it.
        OSError: When the file cannot be read.
    """
    raw = path.read_bytes()
    encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
    try:
        text = raw.decode(encoding)
    except UnicodeDecodeError as exc:
        raise SyntaxError(f"the file is not {encoding} text: {exc.reason}") from exc
    tree = ast.parse(text, filename=str(path))
    return SourceFile(path, text, tree, encoding=encoding)


def write_source(source: SourceFile, text: str) -> None:
    """Write ``text`` over the file of ``source``, in the encoding it was read in."""
    source.path.write_bytes(text.encode(source.encoding))
