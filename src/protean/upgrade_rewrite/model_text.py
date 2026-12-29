"""Write the source text of database models."""

from __future__ import annotations

import ast
import json
from dataclasses import dataclass, field

from protean.upgrade_rewrite.imports import LINE_LIMIT
from protean.upgrade_rewrite.source import SourceFile

# Each adapter with a rename form, with the word a generated class name takes.
TYPE_WORDS = {
    "elasticsearch": "Elasticsearch",
    "memory": "Memory",
    "mssql": "Mssql",
    "mysql": "Mysql",
    "postgresql": "Postgresql",
    "sqlite": "Sqlite",
}
# The adapters that rename with ``sa.Column("<stored name>")``. The others take a string.
COLUMN_TYPES = {"mssql", "mysql", "postgresql", "sqlite"}
# Each dialect of a raw index, with the ``database_type`` of the model that takes it.
DIALECT_TYPES = {
    "mariadb": "mysql",
    "mssql": "mssql",
    "mysql": "mysql",
    "postgresql": "postgresql",
    "sqlite": "sqlite",
}


@dataclass
class ModelText:
    """The parts of a new database model class."""

    name: str
    element: str
    # The receiver text of ``domain=``, for a class that states its domain.
    domain: str | None = None
    database_type: str | None = None
    schema_name: str | None = None
    indexes: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)

    def render(self, indent: str, source: SourceFile) -> str:
        """Return the class statement for ``source``, each line indented by ``indent``."""
        newline = source.newline
        head = f"{indent}class {self.name}("
        parts = ["DatabaseModel"]
        if self.domain is not None:
            parts.append(f"domain={self.domain}")
        parts.append(f"part_of={self.element}")
        if self.database_type is not None:
            parts.append(f"database_type={quoted(self.database_type)}")
        if self.schema_name is not None:
            parts.append(f"schema_name={quoted(self.schema_name, source.encoding)}")
        if self.indexes:
            parts.append(f"indexes=[{', '.join(self.indexes)}]")
        line = f"{head}{', '.join(parts)}):"
        if len(line) > LINE_LIMIT or "\n" in line or "\r" in line:
            inner = f"{indent}    "
            if self.indexes and len(inner) + len(parts[-1]) + 1 > LINE_LIMIT:
                entries = "".join(
                    f"{inner}    {entry},{newline}" for entry in self.indexes
                )
                parts[-1] = f"indexes=[{newline}{entries}{inner}]"
            body = "".join(f"{inner}{part},{newline}" for part in parts)
            line = f"{head}{newline}{body}{indent}):"
        lines = self.lines or ["pass"]
        return "".join(
            [f"{line}{newline}", *(f"{indent}    {each}{newline}" for each in lines)]
        )


def quoted(text: str, encoding: str = "utf-8") -> str:
    """Return ``text`` as a string literal in double quotes.

    The literal escapes each character that ``encoding`` cannot hold.
    """
    literal = json.dumps(text, ensure_ascii=False)
    return literal.encode(encoding, "backslashreplace").decode(encoding)


def rename_value(
    database_type: str, stored: str, alias: str = "sa", encoding: str = "utf-8"
) -> str:
    """Return the value that renames a field on a model of ``database_type``."""
    literal = quoted(stored, encoding)
    if database_type in COLUMN_TYPES:
        return f"{alias}.Column({literal})"
    return literal


def without_entries(
    source: SourceFile,
    option: ast.keyword,
    entries: list[ast.expr],
    moved: list[ast.expr],
) -> str | None:
    """Return the text of ``option`` without the ``moved`` entries, or ``None`` when none stays."""
    kept = [entry for entry in entries if entry not in moved]
    if not kept:
        return None
    start, end = source.start(option), source.end(option)
    text = source.text
    last = entries.index(kept[-1])
    cuts = [
        (source.start(entry), source.start(entries[index + 1]))
        for index, entry in enumerate(entries[:last])
        if entry in moved
    ]
    if last + 1 < len(entries):
        first, stop = source.end(kept[-1]), source.end(entries[-1])
        between = text[first : source.start(entries[last + 1])]
        if "\n" in between:
            # The line of the last entry that stays keeps its comma and its comment.
            first += len(between.rstrip(" \t").rstrip("\r\n"))
            after = text[stop:end]
            if after.lstrip().startswith(","):
                stop += after.index(",") + 1
        cuts.append((first, stop))
    parts = []
    for cut_start, cut_end in cuts:
        parts.append(text[start:cut_start])
        start = cut_end
    result = "".join([*parts, text[start:end]])
    if len(kept) == 1 and isinstance(option.value, ast.Tuple):
        return _with_comma(result, source.segment(kept[0]))
    return result


def _with_comma(option: str, entry: str) -> str:
    """Return ``option`` with a comma after its only entry, which Python needs in a tuple."""
    call = ast.parse(f"f({option})", mode="eval").body
    assert isinstance(call, ast.Call)
    if isinstance(call.keywords[0].value, ast.Tuple):
        return option
    end = option.rindex(entry) + len(entry)
    return f"{option[:end]},{option[end:]}"


def with_entries(
    source: SourceFile, option: ast.keyword, added: list[str]
) -> str | None:
    """Return the text of ``option`` with the ``added`` entries, or ``None`` when its value is not ``None``, a list or a tuple."""
    value = option.value
    if isinstance(value, ast.Constant) and value.value is None:
        return f"indexes=[{', '.join(added)}]"
    if not isinstance(value, (ast.List, ast.Tuple)):
        return None
    if not value.elts:
        return f"indexes=[{', '.join(added)}]"
    start, end = source.start(option), source.end(value.elts[-1])
    head, tail = source.text[start:end], source.text[end : source.end(option)]
    newline = source.newline
    if newline in tail:
        # The line of the last entry keeps its comma and its comment.
        line, rest = tail.split(newline, 1)
        comma = "" if line.lstrip().startswith(",") else ","
        indent = source.indent(value.elts[-1].lineno)
        entries = "".join(f"{indent}{entry},{newline}" for entry in added)
        return f"{head}{comma}{line}{newline}{entries}{rest}"
    text = f"{head}, {', '.join(added)}{tail}"
    if len(text) + 5 <= LINE_LIMIT or newline in head:
        return text
    # An option that shares its line with the class name goes one level deeper.
    indent = source.indent(option.lineno)
    if source.line(option.lineno).lstrip().startswith("class "):
        indent += "    "
    entries = "".join(
        f"{indent}    {entry},{newline}"
        for entry in [*map(source.segment, value.elts), *added]
    )
    return f"indexes=[{newline}{entries}{indent}]"


def literal_call(source: SourceFile, entry: ast.expr) -> str | None:
    """Return ``entry`` as text any module can hold, or ``None`` when an argument is not a constant."""
    if not isinstance(entry, ast.Call):
        return None
    values = [*entry.args, *(keyword.value for keyword in entry.keywords)]
    if not all(isinstance(value, ast.Constant) for value in values):
        return None
    return f"Index.from_sql{source.text[source.end(entry.func) : source.end(entry)]}"
