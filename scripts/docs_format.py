#!/usr/bin/env python3
"""Put the docs pages in one format, and report the lines that differ from it.

The format covers fence tags, admonition markers and bodies, notes written as
block quotes, pathway tag classes, heading levels, and sentence case in headings
and nav labels.

    uv run python scripts/docs_format.py check
    uv run python scripts/docs_format.py apply
    uv run python scripts/docs_format.py words
    uv run python scripts/docs_format.py compare-text origin/main
    uv run python scripts/docs_format.py compare-ids <before> <after>

`check` lists each fault on the pages in `PAGES` and on their nav labels. It reports
a lowercase word marked `keep` only when the word follows a colon. `apply` fixes the
faults a script can fix and lists the rest. `words` adds the missing rows to
`scripts/heading_words.csv`. `compare-text` reports the headings and nav labels that
changed in more than letter case, and the pages added or removed, since the branch
left a git ref. `compare-ids` reports a page whose heading ids differ between two
built sites. Each command exits 1 when it reports something, except `words`.

A mark in `heading_words.csv` is `keep` or `lower`. To change how headings write a
word, edit its mark and run `apply`. `apply` gives a capital only to a word after
a colon, so a person restores the other capitals after a change from `lower` to
`keep`.
"""

from __future__ import annotations

import argparse
import ast
import csv
import io
import json
import re
import subprocess
import sys
import textwrap
import tomllib
import warnings
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import override

REPO = Path(__file__).resolve().parents[1]
DOCS = REPO / "docs"
NAV = REPO / "mkdocs.yml"
WORDS = REPO / "scripts" / "heading_words.csv"

# The pages that `check` and `apply` cover, relative to `docs/`.
PAGES = (
    "guides/domain-behavior/domain-services.md",
    "guides/testing/integration-tests.md",
    "patterns/event-versioning-and-evolution.md",
    "patterns/multi-tenancy.md",
    "reference/server/configuration.md",
    "tutorials/bookshelf/16-process-managers.md",
)

# Whether `check` and `apply` also cover the nav labels of sections. A section names
# no page, so `PAGES` cannot select its label.
NAV_SECTIONS = False

# Names that keep their capitals in every heading. A name in all capitals or with
# an inner capital, such as `PostgreSQL`, needs no entry.
KEEP_NAMES = frozenset(
    {
        "Bookshelf",
        "Claude",
        "Django",
        "Docker",
        "Elasticsearch",
        "Fidelis",
        "Flask",
        "Gherkin",
        "Grafana",
        "Jaeger",
        "Kafka",
        "Kubernetes",
        "Prometheus",
        "Protean",
        "Pydantic",
        "Python",
        "Redis",
    }
)
KEEP_PHRASES = (
    "Claude Code",
    "Command Query Responsibility Segregation",
    "GitHub Actions",
    "Github Actions",
    "GitHub Code Scanning",
    "JSON Schema",
    "Message DB",
    "Redis Streams",
    "Scenario Outline",
    "Scenario Outlines",
    "SQL Server",
    "Unit of Work",
    "Units of Work",
    "VS Code",
)

# Names styled in lowercase. The first word after a colon stays lowercase for these.
LOWERCASE_NAMES = frozenset({"mypy", "npm", "pip", "pytest", "structlog", "uv"})

_SHELL_COMMAND = re.compile(
    r"\s*(?:\$|alembic|brew|cat|cd|cp|curl|docker|echo|export|gh|git|ls|make|mkdir|"
    r"mkdocs|npm|pip|poetry|protean|psql|pytest|python3?|redis-cli|source|sudo|uv|"
    r"uvicorn)(?:\s|$)"
)


@dataclass(frozen=True)
class Fault:
    """A line that breaks the format.

    Attributes:
        line: The line number, from 1.
        message: What is wrong.
        fixed: The corrected line, or `None` when a person has to fix it.
    """

    line: int
    message: str
    fixed: str | None = None


# --- Lines of a page ---------------------------------------------------------

_FENCE = re.compile(
    r"^(?P<prefix>[ \t]*(?:>[ \t]*|(?:[-*+]|\d+\.)[ \t]+)*)"  # quote and list markers
    r"(?P<run>`{3,}|~{3,})(?P<info>.*)$"
)


@dataclass(frozen=True)
class Line:
    """One line of a page, with its place in the page's structure.

    `kind` is `front` for front matter, `open`, `code` or `close` for the parts of
    a fenced block, and `text` for the rest.
    """

    number: int
    text: str
    kind: str


def _front_matter_length(lines: list[str]) -> int:
    if lines and lines[0] == "---" and "---" in lines[1:]:
        return lines.index("---", 1) + 1
    return 0


def _follows_list_marker(fence: re.Match[str]) -> bool:
    return bool(fence["prefix"].strip("> \t"))


def _closes(line: str, opener: re.Match[str]) -> bool:
    if _follows_list_marker(opener):
        return line.strip("> \t") == opener["run"]
    return line.rstrip() == opener["prefix"] + opener["run"]


def page_lines(text: str) -> list[Line]:
    """Return every line of `text` with its kind.

    A fence closes on a line that repeats its opening run after the same
    indentation and quote markers, as `pymdownx.superfences` reads it. A fence that
    opens on the line of a list marker closes at any indentation.

    Raises:
        ValueError: A fence never closes.
    """
    lines = text.split("\n")
    front = _front_matter_length(lines)
    found = [Line(n, line, "front") for n, line in enumerate(lines[:front], 1)]
    opener: re.Match[str] | None = None
    for number, line in enumerate(lines[front:], front + 1):
        fence = _FENCE.match(line)
        if opener is None:
            # An inline span such as ```x``` is no fence.
            if fence and "`" not in fence["info"]:
                opener = fence
            found.append(Line(number, line, "open" if opener else "text"))
        elif _closes(line, opener):
            opener = None
            found.append(Line(number, line, "close"))
        else:
            found.append(Line(number, line, "code"))
    if opener is not None:
        raise ValueError(f"the fence {opener.string.strip()!r} never closes")
    return found


def _text_lines(text: str) -> Iterator[Line]:
    return (line for line in page_lines(text) if line.kind == "text")


# --- Code blocks -------------------------------------------------------------


def _parses(parse: Callable[[str], object], body: str) -> bool:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            parse(body)
    except (SyntaxError, ValueError):
        return False
    return True


def code_language(body: str) -> str | None:
    """Return the language an untagged block seems to hold, or `None`."""
    body = textwrap.dedent(body)
    if _SHELL_COMMAND.match(body):
        return "shell"
    parsers: dict[str, Callable[[str], object]] = {
        "json": json.loads,
        "toml": tomllib.loads,
        "python": ast.parse,
    }
    return next((name for name, parse in parsers.items() if _parses(parse, body)), None)


def _blocks(text: str) -> Iterator[tuple[Line, str]]:
    opener: Line | None = None
    body: list[str] = []
    for line in page_lines(text):
        if line.kind == "open":
            opener, body = line, []
        elif line.kind == "code":
            body.append(line.text)
        elif line.kind == "close" and opener is not None:
            yield opener, "\n".join(body)


# A tag is the first word after the fence, or a class that opens an attribute list.
# Only an id can come before the class. An option such as `title="x"` is no tag.
_TAG = re.compile(r"\s*(?:\.?[\w#.+-]+(?!\S)|\{\s*(?:#\S+\s+)?\.\w)")


def _tag_fault(opener: Line, body: str) -> Fault | None:
    fence = _FENCE.match(opener.text)
    if fence is None:
        return None
    if _follows_list_marker(fence):
        return Fault(opener.number, "open the fence on the line after the list marker")
    if _TAG.match(fence["info"]):
        return None
    if fence["info"].strip() or ">" in fence["prefix"]:
        return Fault(opener.number, "the fence has no tag")
    if language := code_language(body):
        message = f"the fence has no tag, and its body looks like {language}"
        return Fault(opener.number, message)
    return Fault(opener.number, "the fence has no tag", f"{opener.text.rstrip()}text")


def untagged_fences(text: str) -> list[Fault]:
    """Report each fence that `_TAG` finds no tag on, or that follows a list marker.

    The fix tags a fence `text`. A person fixes a fence whose body looks like code,
    one with other text after its opening run, one in a block quote and one after a
    list marker.
    """
    faults = (_tag_fault(opener, body) for opener, body in _blocks(text))
    return [fault for fault in faults if fault]


_SHELL_TAG = re.compile(r"^([\s>]*(?:`{3,}|~{3,})\s*)(bash|sh)(?!\S)")


def shell_tags(text: str) -> list[Fault]:
    """Report each fence whose tag is the bare word `bash` or `sh`.

    The fix tags it `shell`. A class such as `{ .bash }` or `.sh` is not reported.
    `untagged_fences` reports a fence on the line of a list marker.
    """
    return [
        Fault(
            line.number,
            f"tag the fence `shell` in place of `{found[2]}`",
            _SHELL_TAG.sub(r"\1shell", line.text),
        )
        for line in page_lines(text)
        if line.kind == "open" and (found := _SHELL_TAG.match(line.text))
    ]


# --- Admonitions -------------------------------------------------------------

_TIGHT_MARKER = re.compile(r"^([\s>]*(?:!!!|\?\?\?\+?))(?=[A-Za-z])")
_MARKER = re.compile(r"^(?P<prefix>[\s>]*)(?:!!!|\?\?\?\+?)\s*[A-Za-z]")
_QUOTE_MARK = re.compile(r" *> ?")


def admonition_markers(text: str) -> list[Fault]:
    """Report each admonition marker with no space before its type."""
    return [
        Fault(
            line.number,
            "the admonition marker needs a space before the type",
            _TIGHT_MARKER.sub(r"\1 ", line.text),
        )
        for line in _text_lines(text)
        if _TIGHT_MARKER.match(line.text)
    ]


def _unquote(text: str, levels: int) -> tuple[int, str]:
    """Return how many quote marks, up to `levels`, open `text`, and the rest of it."""
    text = text.expandtabs(4)
    for removed in range(levels):
        mark = _QUOTE_MARK.match(text)
        if mark is None:
            return removed, text
        text = text[mark.end() :]
    return levels, text


def _indent(text: str) -> int:
    return len(text) - len(text.lstrip())


def _body_fault(marker: re.Match[str], following: Iterable[Line]) -> Fault | None:
    """Return the first body line at the wrong indent.

    The rule takes a line that follows with no blank line as meant for the body,
    although Python-Markdown renders it outside the box when its indent is too
    small. After a blank line, a line indented no deeper than the marker ends the
    body, and so does a line outside the marker's block quote. The indent is counted
    after the quote marks of the marker. Lines inside a fence are not checked.
    """
    levels = marker["prefix"].count(">")
    _, previous = _unquote(marker.string, levels)
    marker_indent, first = _indent(previous), True
    for line in following:
        quoted, text = _unquote(line.text, levels)
        if text.strip() and line.kind != "code":
            depth = _indent(text) - marker_indent
            if (depth <= 0 or quoted < levels) and not previous.strip():
                return None
            if depth < 4 or (first and depth != 4):
                return Fault(
                    line.number,
                    f"the admonition body is indented {max(depth, 0)} spaces, "
                    "and it needs 4",
                )
            first = False
        previous = text
    return None


def admonition_bodies(text: str) -> list[Fault]:
    """Report the first line at the wrong indent in each admonition body.

    The first line of a body needs 4 spaces, and a later line needs 4 or more.
    """
    lines = page_lines(text)
    faults = [
        _body_fault(marker, lines[position + 1 :])
        for position, line in enumerate(lines)
        if line.kind == "text" and (marker := _MARKER.match(line.text))
    ]
    return [fault for fault in faults if fault]


_QUOTED_NOTE = re.compile(r"^\s*> ?\*\*Note:?\*\*")


def quoted_notes(text: str) -> list[Fault]:
    """Report each line that opens with `> **Note**` or `> **Note:**`."""
    return [
        Fault(line.number, "write the note as a `!!! note` admonition")
        for line in _text_lines(text)
        if _QUOTED_NOTE.match(line.text)
    ]


# --- Pathway tags ------------------------------------------------------------

# The places on a line that can name a class. The scan takes a code span and every
# other attribute whole, so a class name quoted inside one is left alone.
_CLASS_PLACE = re.compile(
    r"""
      (?<!`)(?P<ticks>`+)(?!`).+?(?<!`)(?P=ticks)(?!`)
    | (?P<attribute>[\w:-]+)\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'>}]+)
    | (?<=[\s{:]\.)[\w-]+(?=(?:\s[^{}]*)?\})     # `.name` in an attribute list
    """,
    re.VERBOSE,
)
_PATHWAY_CLASS = re.compile(r"(?<![^\s\"'=])pathway-(?=(?:cqrs|es|ddd)(?![^\s\"']))")


def _tag_pathway_classes(place: re.Match[str]) -> str:
    if place["ticks"] or (place["attribute"] or "class").lower() != "class":
        return place[0]
    return _PATHWAY_CLASS.sub("pathway-tag-", place[0])


def pathway_classes(text: str) -> list[Fault]:
    """Report each line with the class `pathway-cqrs`, `pathway-es` or `pathway-ddd`.

    The class counts in a `class` attribute or an attribute list. The same word in
    prose or in a code span is not reported.
    """
    return [
        Fault(line.number, "the pathway class needs the prefix `pathway-tag-`", fixed)
        for line in _text_lines(text)
        if (fixed := _CLASS_PLACE.sub(_tag_pathway_classes, line.text)) != line.text
    ]


# --- Headings ----------------------------------------------------------------

_HEADING = re.compile(r"^(#{1,6})(\s+)(\S.*)$")


def headings(text: str) -> list[tuple[Line, int, str]]:
    """Return each heading written as `# Title`, as its line, level and title."""
    return [
        (line, len(found[1]), found[3])
        for line in _text_lines(text)
        if (found := _HEADING.match(line.text))
    ]


def heading_levels(text: str) -> list[Fault]:
    """Report each heading that skips a level, and every heading nested under it.

    The fix raises each one to one level below its corrected parent.
    """
    faults = []
    parents: list[tuple[int, int]] = []
    for line, level, _ in headings(text):
        while parents and parents[-1][0] >= level:
            parents.pop()
        fixed = min(level, parents[-1][1] + 1) if parents else level
        parents.append((level, fixed))
        if fixed != level:
            faults.append(
                Fault(
                    line.number,
                    f"the H{level} skips a level, so make it an H{fixed}",
                    "#" * fixed + line.text[level:],
                )
            )
    return faults


# --- Sentence case -----------------------------------------------------------

_PHRASES = "|".join(phrase.replace(" ", r"\s") for phrase in KEEP_PHRASES)
_TOKEN = re.compile(
    r"""
      (?P<prefix>^\d+\.(?=\s))                  # the `1.` of a numbered heading
    | (?P<code>(?P<ticks>`+).+?(?P=ticks))
    | (?P<skip>
          (?<=\])\([^)]*\) | (?<=\])\[[^\]]*\]   # a link target
        | <[^>]+> | \{[^}]*\}                    # an HTML tag, an attribute list
        | :[a-z0-9_+-]+:                         # an emoji
      )
    | (?P<colon>:(?=\s))
    | (?P<phrase>\b(?:PHRASES)\b)
    | (?P<name>\w+(?:[._]\w+)+ | (?<!\w)--?[A-Za-z][\w-]* | \d\w*)
    | (?P<word>[^\W\d_]\w*(?:['’]\w+)*)
    """.replace("PHRASES", _PHRASES),
    re.VERBOSE,
)


def base_word(word: str) -> str:
    """Return `word` without a possessive ending."""
    return re.sub(r"['’]s$", "", word)


def _is_candidate(word: str) -> bool:
    """Tell whether sentence case could lower `word`.

    A word in all capitals or with an inner capital never changes. "A" is the one
    word of a single letter that does.
    """
    if word in KEEP_NAMES:
        return False
    if len(word) == 1:
        return word == "A"
    return word[0].isupper() and not word.isupper() and word[1:] == word[1:].lower()


def _words(title: str) -> Iterator[tuple[int, str, str]]:
    """Return the column of each word, the word, and what it opens.

    A word opens the `title`, the text after a `colon`, or nothing. Any token except
    a `prefix` or a `skip` takes the opening place, so no word opens a title that
    starts with a code span.
    """
    opens = "title"
    for token in _TOKEN.finditer(title):
        if token.lastgroup in ("prefix", "skip"):
            continue
        if token.lastgroup == "colon":
            opens = "colon"
            continue
        if token.lastgroup == "word":
            yield token.start(), token[0], opens
        opens = ""


def _is_label(title: str, column: int) -> bool:
    """Tell whether the word at `column` is the "A" of a title such as "Option A: x"."""
    return re.match(r"A\s*(?:[:{]|$)", title[column:]) is not None


def sentence_case(title: str, marks: Mapping[str, str]) -> tuple[str, list[str]]:
    """Return `title` in sentence case, and the words it could lower with no mark.

    `marks` maps a word to `keep` or `lower`. An all-lowercase word right after a
    colon takes a capital whatever its mark, unless it is in `LOWERCASE_NAMES`. Any
    other word with no mark stays as it is. What `_words` takes as the opening of the
    title counts as its first word, a code span included. An "A" before a colon or an
    attribute list, or at the end of the title, is a label and keeps its capital.
    """
    letters = list(title)
    unmarked = []
    for column, text, opens in _words(title):
        word = base_word(text)
        if opens == "colon" and word.islower() and word not in LOWERCASE_NAMES:
            letters[column] = text[0].upper()
        if opens or not _is_candidate(word) or _is_label(title, column):
            continue
        if word not in marks:
            unmarked.append(word)
        elif marks[word] == "lower":
            letters[column] = text[0].lower()
    return "".join(letters), unmarked


def _case_faults(
    line: Line, title: str, at: int, marks: Mapping[str, str]
) -> list[Fault]:
    """Return the faults of one title that starts at column `at` of its line."""
    fixed, unmarked = sentence_case(title, marks)
    faults = [
        Fault(line.number, f"{word!r} has no mark in {WORDS.name}") for word in unmarked
    ]
    if fixed != title:
        new = line.text[:at] + fixed + line.text[at + len(title) :]
        faults.append(Fault(line.number, f"write {fixed!r} in sentence case", new))
    return faults


def heading_case(text: str, marks: Mapping[str, str]) -> list[Fault]:
    """Report each heading that `sentence_case` changes, and each word it returns."""
    return [
        fault
        for line, _, title in headings(text)
        for fault in _case_faults(line, title, line.text.index(title), marks)
    ]


# --- Nav labels --------------------------------------------------------------

_NAV_ENTRY = re.compile(
    r"""^\s*-\ (?P<quote>["']?)(?P<label>(?(quote).+?|[^"'\s][^:]*))(?P=quote):"""
    r"""(?:\s+(?P<page>\S+))?\s*$"""
)


def nav_labels(config: str) -> list[tuple[Line, int, str, str | None]]:
    """Return each label in the `nav:` of an `mkdocs.yml`.

    Each item is the line, the column of the label, the label, and the page it
    names. The page is `None` for a section.
    """
    lines = config.split("\n")
    start = lines.index("nav:") + 1
    found = []
    for number, text in enumerate(lines[start:], start + 1):
        if text and not text.startswith((" ", "#", "-")):
            break
        if entry := _NAV_ENTRY.match(text):
            line = Line(number, text, "text")
            found.append((line, entry.start("label"), entry["label"], entry["page"]))
    return found


def nav_case(
    config: str,
    marks: Mapping[str, str],
    pages: Iterable[str],
    *,
    sections: bool = False,
) -> list[Fault]:
    """Report each nav label that `sentence_case` changes, and each word it returns.

    The labels are those of `pages`, and with `sections` those of every section.
    """
    pages = set(pages)
    return [
        fault
        for line, at, label, page in nav_labels(config)
        if (sections if page is None else page in pages)
        for fault in _case_faults(line, label, at, marks)
    ]


# --- The word list -----------------------------------------------------------

_COLUMNS = ("word", "mark", "count", "example heading")


def read_rows(path: Path) -> dict[str, dict[str, str]]:
    """Return the rows of the word list by word, or nothing when there is no file.

    Raises:
        ValueError: The header is wrong, a row has a missing or an extra field, or
            a word has two rows.
    """
    if not path.exists():
        return {}
    rows: dict[str, dict[str, str]] = {}
    with path.open(newline="", encoding="utf-8") as file:
        reader = csv.reader(file)
        if next(reader, None) != list(_COLUMNS):
            raise ValueError(f"{path.name}:1: the header is not {','.join(_COLUMNS)}")
        for fields in reader:
            where = f"{path.name}:{reader.line_num}"
            if len(fields) != len(_COLUMNS):
                raise ValueError(
                    f"{where}: the row has {len(fields)} fields, "
                    f"and it needs {len(_COLUMNS)}"
                )
            row = dict(zip(_COLUMNS, fields, strict=True))
            if row["word"] in rows:
                raise ValueError(f"{where}: {row['word']!r} already has a row")
            rows[row["word"]] = row
    return rows


def read_marks(path: Path) -> dict[str, str]:
    """Return the mark of each word in the word list.

    Raises:
        ValueError: `read_rows` refuses the file, or a mark is neither `keep` nor
            `lower`.
    """
    marks = {word: row["mark"] for word, row in read_rows(path).items()}
    wrong = sorted(
        word for word, mark in marks.items() if mark not in ("keep", "lower")
    )
    if wrong:
        raise ValueError(f"{path.name}: the mark is not keep or lower for {wrong}")
    return marks


def _listed_pages() -> list[Path]:
    """Return each file whose headings the word list covers."""
    pages = [
        page
        for page in sorted(DOCS.rglob("*.md"))
        if page != DOCS / "changelog.md" and DOCS / "adr" not in page.parents
    ]
    return pages + sorted((REPO / "changes" / "migration").rglob("*.md"))


_NOT_PROSE = re.compile(r"^\s*(?:\||!!!|\?\?\?|===|#|--8<--|\[[^\]]+\]:)")
_INLINE = re.compile(
    r"^\s*(?:[-*+]|\d+\.)\s+(?:\*\*.+?\*\*)?"  # a list marker and its bold lead-in
    r"|(`+).+?\1|!?\[[^\]]*\](?:\([^)]*\)|\[[^\]]*\])|<[^>]+>|\{[^}]*\}|https?://\S+",
    re.DOTALL,
)
_MID_SENTENCE = re.compile(r"(?<=[\w,;]\s)[^\W\d_]+")


def _paragraphs(text: str) -> Iterator[str]:
    paragraph: list[str] = []
    for line in page_lines(text):
        is_prose = line.kind == "text" and not _NOT_PROSE.match(line.text)
        starts_item = re.match(r"^\s*(?:[-*+]|\d+\.)\s", line.text)
        if paragraph and (not is_prose or not line.text.strip() or starts_item):
            yield " ".join(paragraph)
            paragraph = []
        if is_prose and line.text.strip():
            paragraph.append(line.text.strip())
    if paragraph:
        yield " ".join(paragraph)


def prose_uses(text: str) -> Counter[str]:
    """Estimate how often the prose of `text` writes each word inside a sentence.

    A word counts only when one space comes before it, and a word, a comma or a
    semicolon comes before the space. The placeholder `x` stands for a code span, a
    link, a URL, a tag, a kept phrase, and a list marker with its bold lead-in.
    """
    phrases = re.compile("|".join(map(re.escape, KEEP_PHRASES)))
    uses: Counter[str] = Counter()
    for paragraph in _paragraphs(text):
        plain = phrases.sub("x", _INLINE.sub("x", paragraph)).replace("*", "")
        uses.update(_MID_SENTENCE.findall(plain))
    return uses


@contextmanager
def _naming(path: Path) -> Iterator[None]:
    """Add the path of the file to a `ValueError` that its text raises."""
    try:
        yield
    except ValueError as error:
        raise ValueError(f"{path.relative_to(REPO)}: {error}") from error


def missing_rows(existing: Mapping[str, object]) -> list[dict[str, str]]:
    """Return a row for each heading word that `existing` does not hold.

    The words are those `sentence_case` returns, given no marks, for the headings of
    `_listed_pages` and for the nav labels that name no page under `adr/`. The
    proposed mark is `keep` when `prose_uses` counts the word more often with a
    capital than without.
    """
    titles: list[str] = []
    uses: Counter[str] = Counter()
    for page in _listed_pages():
        text = page.read_text(encoding="utf-8")
        with _naming(page):
            titles += [title for _, _, title in headings(text)]
            uses += prose_uses(text)
    titles += [
        label
        for _, _, label, page in nav_labels(NAV.read_text(encoding="utf-8"))
        if not (page or "").startswith("adr/")
    ]
    counts: Counter[str] = Counter()
    examples: dict[str, str] = {}
    for title in titles:
        for word in sentence_case(title, {})[1]:
            counts[word] += 1
            examples.setdefault(word, title)
    return [
        {
            "word": word,
            "mark": "keep" if uses[word] > uses[word.lower()] else "lower",
            "count": str(count),
            "example heading": examples[word],
        }
        for word, count in counts.items()
        if word not in existing
    ]


# --- Commands ----------------------------------------------------------------

_RULES: tuple[Callable[[str], list[Fault]], ...] = (
    untagged_fences,
    shell_tags,
    admonition_markers,
    admonition_bodies,
    quoted_notes,
    pathway_classes,
    heading_levels,
)


def page_rules(marks: Mapping[str, str]) -> list[Callable[[str], list[Fault]]]:
    """Return every rule for a page. `marks` is the word list."""
    return [*_RULES, lambda text: heading_case(text, marks)]


def nav_rules(marks: Mapping[str, str]) -> list[Callable[[str], list[Fault]]]:
    """Return every rule for `mkdocs.yml`. `marks` is the word list."""
    return [lambda text: nav_case(text, marks, PAGES, sections=NAV_SECTIONS)]


def fix(text: str, rules: Iterable[Callable[[str], list[Fault]]]) -> str:
    """Return `text` with every fault that has a fix corrected."""
    for rule in rules:
        lines = text.split("\n")
        for fault in rule(text):
            if fault.fixed is not None:
                lines[fault.line - 1] = fault.fixed
        text = "\n".join(lines)
    return text


def _scope() -> list[tuple[Path, list[Callable[[str], list[Fault]]]]]:
    marks = read_marks(WORDS)
    return [
        *((DOCS / page, page_rules(marks)) for page in PAGES),
        (NAV, nav_rules(marks)),
    ]


def check() -> list[str]:
    """Return `path:line: message` for each fault in scope."""
    found = []
    for path, rules in _scope():
        text = path.read_text(encoding="utf-8")
        with _naming(path):
            found += [
                f"{path.relative_to(REPO)}:{fault.line}: {fault.message}"
                for rule in rules
                for fault in rule(text)
            ]
    return found


def apply() -> list[str]:
    """Fix every fault in scope that has a fix, and return the faults left.

    Raises:
        ValueError: The word list or a page cannot be read. No file has changed.
    """
    fixed = {}
    for path, rules in _scope():
        with _naming(path):
            fixed[path] = fix(path.read_text(encoding="utf-8"), rules)
    for path, text in fixed.items():
        path.write_text(text, encoding="utf-8")
    return check()


def words() -> list[str]:
    """Add the missing rows to the word list, and return no problem."""
    rows = read_rows(WORDS)
    rows.update({row["word"]: row for row in missing_rows(rows)})
    table = io.StringIO()
    writer = csv.DictWriter(table, _COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(sorted(rows.values(), key=lambda row: row["word"]))
    WORDS.write_text(table.getvalue(), encoding="utf-8", newline="")
    return []


def _titles(path: str, text: str) -> list[str]:
    if path == NAV.name:
        return [label for _, _, label, _ in nav_labels(text)]
    return [title for _, _, title in headings(text)]


def changed_titles(path: str, before: str, after: str) -> list[str]:
    """Report each heading or nav label that changed in more than letter case.

    When the number of titles differs, the report gives only the two numbers.
    """
    old, new = _titles(path, before), _titles(path, after)
    if len(old) != len(new):
        return [f"{path}: {len(old)} titles before and {len(new)} after"]
    return [
        f"{path}: {was!r} became {now!r}"
        for was, now in zip(old, new, strict=True)
        if was.lower() != now.lower()
    ]


def _git(*arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(REPO), *arguments],
        check=True,
        capture_output=True,
        encoding="utf-8",
    ).stdout


def _changed_files(fork: str) -> list[tuple[str, str]]:
    """Return the status and path of each changed file in `docs/`, and of `mkdocs.yml`.

    An untracked file has the status `A`. With `-z`, git prints a path that is not
    ASCII as it is.
    """
    scope = ("--", "docs", NAV.name)
    fields = _git("diff", "-z", "--name-status", "--no-renames", fork, *scope)
    parts = fields.split("\0")[:-1]
    new = _git("ls-files", "-z", "--others", "--exclude-standard", *scope)
    return [
        *zip(parts[::2], parts[1::2], strict=True),
        *(("A", path) for path in new.split("\0")[:-1]),
    ]


def compare_text(base: str) -> list[str]:
    """Report what changed in the docs titles since the branch left `base`.

    The report holds the `changed_titles` of each page in `docs/` and of
    `mkdocs.yml`, and each page that was added or removed.
    """
    fork = _git("merge-base", base, "HEAD").strip()
    changed = _changed_files(fork)
    problems = []
    for status, path in changed:
        if not path.endswith((".md", NAV.name)):
            continue
        if status != "M":
            problems.append(f"{path}: the page was added or removed")
            continue
        after = (REPO / path).read_text(encoding="utf-8")
        with _naming(REPO / path):
            problems += changed_titles(path, _git("show", f"{fork}:{path}"), after)
    print(f"Compared {len(changed)} changed files with {fork[:9]}.")
    return problems


class _HeadingIds(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if re.fullmatch("h[1-6]", tag):
            self.ids += [value or "" for name, value in attrs if name == "id"]


def heading_ids(site: Path) -> dict[str, list[str]]:
    """Return the heading ids of each page in a built site, in page order.

    Raises:
        ValueError: The folder holds no page with a heading id.
    """
    found = {}
    for page in sorted(site.rglob("*.html")):
        parser = _HeadingIds()
        parser.feed(page.read_text(encoding="utf-8"))
        found[page.relative_to(site).as_posix()] = parser.ids
    if not any(found.values()):
        raise ValueError(f"{site} holds no page with a heading id")
    return found


def compare_ids(before: Path, after: Path) -> list[str]:
    """Report each page whose heading ids differ between two built sites."""
    old, new = heading_ids(before), heading_ids(after)
    print(f"Compared {len(old)} pages and {sum(map(len, old.values()))} heading ids.")
    return [
        f"{page}: {old.get(page)} became {new.get(page)}"
        for page in sorted(old.keys() | new.keys())
        if old.get(page) != new.get(page)
    ]


def main(argv: list[str] | None = None) -> int:
    """Run one command, print what it reports, and return the exit code."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name, run in (("check", check), ("apply", apply), ("words", words)):
        commands.add_parser(name).set_defaults(run=lambda _, run=run: run())
    text = commands.add_parser("compare-text")
    text.add_argument("base")
    text.set_defaults(run=lambda options: compare_text(options.base))
    ids = commands.add_parser("compare-ids")
    ids.add_argument("before", type=Path)
    ids.add_argument("after", type=Path)
    ids.set_defaults(run=lambda options: compare_ids(options.before, options.after))

    options = parser.parse_args(argv)
    problems = options.run(options)
    print("\n".join(problems) or "Nothing to report.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
