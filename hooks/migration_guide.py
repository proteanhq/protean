"""Build a migration guide from its page and one file per entry.

The page, such as ``docs/guides/migration/v0-19.md``, holds the hand-written text
and three kinds of marker:

- ``<!-- migration-table: fields -->`` stands for the rows of one change table.
- ``<!-- migration-checklist: migrate-data -->`` stands for the links of one
  checklist step.
- ``<!-- migration-sections -->`` stands for the sections with steps.

The entries are in ``changes/migration/<guide>/``, and the name of each file is the
anchor that its entry publishes. ``changes/README.md`` describes the format.

A test failure names a line of the built page. This command prints that page:

    uv run python hooks/migration_guide.py docs/guides/migration/v0-19.md
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parent.parent
GUIDES = REPO / "docs" / "guides" / "migration"
ENTRIES = REPO / "changes" / "migration"

FIX_SEPARATOR = "---fix---"

_FIELDS = {"table", "section", "order", "checklist", "checklist_text"}
_MARKER = re.compile(
    r"^(?P<indent> *)<!-- migration-(?P<kind>table|checklist|sections)"
    r"(?:: (?P<name>[a-z-]+))? -->$",
    re.MULTILINE,
)
_FRONT_MATTER = re.compile(r"\A---\n(.*?)^---\n", re.DOTALL | re.MULTILINE)
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
_ANCHOR = re.compile(r"[\w-]+")
_CODE_SPAN = re.compile(r"`[^`]*`")
# `slug` reads the source of a heading, and python-markdown slugs its rendered
# text. The two differ for a tag, an entity and bold markup made of underscores.
_RENDERS_DIFFERENTLY = re.compile(r"<|&#?\w+;|__")
_FENCE = re.compile(r"^(\s*)(`{3,}|~{3,})")

# Escaped underscores (`\_`) are part of the id. python-markdown reads an
# unescaped `__` inside the braces as bold markup and drops the id, so an id
# that holds `__` writes each underscore as `\_`.
ATTR_LIST_ID = re.compile(r"\{:?\s*#((?:[\w-]|\\_)+)\s*\}")


class MigrationEntryError(ValueError):
    """An entry file or a marker that the build cannot place on the page."""


def slug(title: str) -> str:
    """Return the anchor python-markdown's ``toc`` gives a heading titled ``title``."""
    # The two lines below copy `markdown.extensions.toc.slugify` with the
    # default `-` separator. They keep its order: strip the punctuation, trim,
    # lower, then collapse each run of hyphens and spaces into one separator.
    # The separator is never trimmed, so a heading naming a CLI flag
    # (`--dialects`) publishes `-dialects`. With another order, or with the
    # boundary hyphen trimmed, these slugs differ from the published anchors,
    # and the link test passes links that return 404.
    text = re.sub(r"[^\w\s-]", "", title).strip().lower()
    return re.sub(r"[-\s]+", "-", text)


def explicit_id(title: str) -> str | None:
    """Return the id a heading's own trailing attribute list declares, if any."""
    declared = ATTR_LIST_ID.search(title)
    if declared and not title[declared.end() :].strip():
        return declared.group(1).replace("\\_", "_")
    return None


def unfenced_lines(text: str) -> list[str]:
    """Return the lines of ``text`` outside fenced code blocks.

    A fence closes on a line that repeats its opening run, at the same
    indentation, with nothing after it. ``pymdownx.superfences`` keeps a longer
    or an indented run inside the block.
    """
    lines: list[str] = []
    fence: tuple[str, str] | None = None
    for line in text.splitlines():
        # A fenced block publishes no anchor. A `#` in it starts a shell prompt
        # or a Python comment, and a `{#id}` in it is example text. Counting
        # either invents an anchor, so a link to it passes. A code comment whose
        # slug matches a real heading also takes the base name and pushes the
        # real section to `_1`.
        opener = _FENCE.match(line)
        if fence is None:
            if opener:
                fence = (opener.group(1), opener.group(2))
                continue
            lines.append(line)
        elif (
            opener
            and (opener.group(1), opener.group(2)) == fence
            and not line[opener.end() :].strip()
        ):
            fence = None
    return lines


@dataclass(frozen=True)
class Entry:
    """One table row or one section of a guide.

    Attributes:
        anchor: The id that the entry publishes, which is its file name.
        table: The table that holds the row, or ``None`` for a section.
        title: The bold text of a row, or the heading of a section.
        markdown: The whole table row, or the whole section.
        order: The place on the page. An entry with no order goes last.
        checklist: The checklist step that links the entry, if any.
        checklist_text: The text of that link.
    """

    anchor: str
    table: str | None
    title: str
    markdown: str
    order: int | None
    checklist: str | None
    checklist_text: str

    @property
    def sort_key(self) -> tuple[bool, int, str]:
        return self.order is None, self.order or 0, self.anchor


def read_entry(path: Path) -> Entry:
    """Read one entry file.

    Raises:
        MigrationEntryError: The file name is no anchor, the front matter or the
            body breaks the format, or a section's heading publishes an anchor
            that differs from the file name.
    """
    if path.suffix != ".md" or not _ANCHOR.fullmatch(path.stem):
        raise MigrationEntryError(
            f"{path}: name the file <anchor>.md, with letters, digits, `-` and `_`"
        )
    text = path.read_text(encoding="utf-8")
    front = _FRONT_MATTER.match(text)
    if front is None:
        raise MigrationEntryError(f"{path}: the file does not start with front matter")
    fields = _fields(path, front.group(1))
    body = text[front.end() :].strip()
    anchor = path.stem
    if "table" in fields:
        title, markdown = _row(path, anchor, body)
    else:
        title, markdown = _section(path, anchor, body)
    return Entry(
        anchor=anchor,
        table=fields.get("table"),
        title=title,
        markdown=markdown,
        order=fields.get("order"),
        checklist=fields.get("checklist"),
        checklist_text=fields.get("checklist_text", title),
    )


def _fields(path: Path, source: str) -> dict[str, Any]:
    try:
        fields = yaml.safe_load(source)
    except yaml.YAMLError as exc:
        raise MigrationEntryError(f"{path}: the front matter is not YAML") from exc
    if not isinstance(fields, dict):
        raise MigrationEntryError(f"{path}: the front matter has no fields")
    if unknown := sorted(str(name) for name in fields.keys() - _FIELDS):
        raise MigrationEntryError(f"{path}: unknown field {', '.join(unknown)}")
    if ("table" in fields) == ("section" in fields):
        raise MigrationEntryError(f"{path}: set one of `table` and `section: true`")
    if fields.get("section", True) is not True:
        raise MigrationEntryError(f"{path}: `section` takes only `true`")
    for name in ("table", "checklist", "checklist_text"):
        if name in fields and not (isinstance(fields[name], str) and fields[name]):
            raise MigrationEntryError(f"{path}: `{name}` takes text")
    if "order" in fields and type(fields["order"]) is not int:
        raise MigrationEntryError(f"{path}: `order` takes a whole number")
    if "checklist_text" in fields and "checklist" not in fields:
        raise MigrationEntryError(f"{path}: `checklist_text` needs `checklist`")
    return fields


def _row(path: Path, anchor: str, body: str) -> tuple[str, str]:
    """Return the bold title and the whole table row."""
    change, separator, fix = f"{body}\n".partition(f"\n{FIX_SEPARATOR}\n")
    title, _, symptom = change.partition("\n\n")
    if not separator:
        raise MigrationEntryError(f"{path}: the row has no `{FIX_SEPARATOR}` line")
    cells = [_cell(path, cell) for cell in (title, symptom, fix)]
    bold = re.fullmatch(r"\*\*(.+)\*\*", cells[0])
    if bold is None:
        raise MigrationEntryError(f"{path}: the row does not open with a bold title")
    published = anchor.replace("_", r"\_") if "__" in anchor else anchor
    cells[0] += f"{{#{published}}}"
    return bold.group(1), f"| {' | '.join(cells)} |"


def _cell(path: Path, text: str) -> str:
    lines = [line.strip() for line in text.strip().splitlines()]
    if not lines:
        raise MigrationEntryError(
            f"{path}: a row needs a title, a symptom and a fix, and one is missing"
        )
    if "" in lines:
        raise MigrationEntryError(f"{path}: a table cell holds one paragraph")
    cell = " ".join(lines)
    if _UNESCAPED_PIPE.search(cell):
        raise MigrationEntryError(f"{path}: a `|` ends the table cell, use `&#124;`")
    return cell


def _section(path: Path, anchor: str, body: str) -> tuple[str, str]:
    """Return the heading's text, without its id, and the whole section."""
    headings = [line for line in unfenced_lines(body) if re.match(r"##? ", line)]
    if len(headings) != 1 or not body.startswith("## "):
        raise MigrationEntryError(
            f"{path}: a section opens with its `##` heading and holds no other"
        )
    heading = headings[0].removeprefix("## ")
    declared = explicit_id(heading)
    if not declared and _RENDERS_DIFFERENTLY.search(_CODE_SPAN.sub("", heading)):
        raise MigrationEntryError(
            f"{path}: the heading holds HTML or `__`, so declare its anchor, as in "
            f"`## Heading {{#{anchor}}}`"
        )
    published = declared or slug(heading)
    if published != anchor:
        raise MigrationEntryError(
            f"{path}: the heading publishes #{published}, so name the file "
            f"{published}.md"
        )
    return ATTR_LIST_ID.sub("", heading).strip(), body


def read_entries(folder: Path) -> list[Entry]:
    """Return every entry in ``folder``, in page order."""
    if not folder.is_dir():
        return []
    entries = [
        read_entry(path) for path in folder.iterdir() if not path.name.startswith(".")
    ]
    return sorted(entries, key=lambda entry: entry.sort_key)


def assemble(guide: Path, entries: Path = ENTRIES) -> str:
    """Return the Markdown of ``guide`` with its entries in place.

    A page with no markers and no entries returns unchanged.

    Args:
        guide: The page. Its file name selects the folder of its entries.
        entries: The folder that holds one folder of entries per guide.

    Raises:
        MigrationEntryError: An entry breaks the format, names a table or a
            checklist that the page lacks, or repeats an anchor. A marker is
            misspelled or repeats.
    """
    return _fill(guide.read_text(encoding="utf-8"), guide, entries)


def _fill(text: str, guide: Path, entries: Path) -> str:
    markers = Counter(
        (match["kind"], match["name"]) for match in _MARKER.finditer(text)
    )
    found = read_entries(entries / guide.stem)
    if not markers and not found:
        return text

    if repeated := [name or kind for (kind, name), n in markers.items() if n > 1]:
        raise MigrationEntryError(f"{guide}: repeated marker {', '.join(repeated)}")
    for entry in found:
        wanted = [("table", entry.table) if entry.table else ("sections", None)]
        if entry.checklist:
            wanted.append(("checklist", entry.checklist))
        for kind, name in wanted:
            if (kind, name) not in markers:
                raise MigrationEntryError(
                    f"{entry.anchor}.md: {guide.name} has no marker for "
                    f"{kind} {name or ''}".rstrip()
                )

    def fill(match: re.Match[str]) -> str:
        kind, name, indent = match["kind"], match["name"], match["indent"]
        if kind == "table":
            return "\n".join(e.markdown for e in found if e.table == name)
        if kind == "checklist":
            return "\n".join(
                f"{indent}- [{e.checklist_text}](#{e.anchor})"
                for e in found
                if e.checklist == name
            )
        return "\n\n---\n\n".join(e.markdown for e in found if e.table is None)

    page = _MARKER.sub(fill, text)
    if unknown := re.search(r"<!-- migration-.*", page):
        raise MigrationEntryError(f"{guide}: unknown marker {unknown.group()}")
    _refuse_repeated_anchors(guide, page, {entry.anchor for entry in found})
    return page


def _refuse_repeated_anchors(
    guide: Path, page: str, entry_anchors: Iterable[str]
) -> None:
    """Refuse an entry's anchor, or a declared id, that the page publishes twice.

    Two headings may repeat a title, as "Who is affected" does. python-markdown
    numbers those.
    """
    published: Counter[str] = Counter()
    declared: set[str] = set()
    for line in unfenced_lines(page):
        ids = [found.replace("\\_", "_") for found in ATTR_LIST_ID.findall(line)]
        declared.update(ids)
        published.update(ids)
        if re.match(r"#+ ", line) and not explicit_id(line):
            published[slug(line.lstrip("#"))] += 1
    repeated = sorted(a for a in declared.union(entry_anchors) if published[a] > 1)
    if repeated:
        raise MigrationEntryError(f"{guide}: repeated anchor {', '.join(repeated)}")


def on_page_markdown(markdown: str, page: Any, config: Any, files: Any) -> str:
    """Fill the markers of a migration guide during the docs build."""
    source = Path(page.file.abs_src_path or "")
    if source.resolve().parent != GUIDES:
        return markdown
    return _fill(markdown, source, ENTRIES)


if __name__ == "__main__":
    sys.stdout.write(assemble(Path(sys.argv[1])))
