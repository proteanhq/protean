"""Read the agent guidance pack that ships as package data in the ``protean`` wheel.

The pack holds an AGENTS.md source and the teaching skills. It ships with the
framework, so an agent reads guidance that matches the installed code. The
data files sit beside this module. Read them through :func:`pack_files` and
``importlib.resources``, which also work when ``protean`` is installed zipped.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from importlib import resources
from importlib.resources.abc import Traversable

import protean

logger = logging.getLogger(__name__)

__all__ = [
    "AGENTS_SOURCE",
    "PACK_VERSION",
    "REFERENCES_DIR",
    "SKILLS_DIR",
    "SKILL_FILE",
    "diagnostic_code_skills",
    "iter_skills",
    "load_agents_source",
    "pack_files",
    "read_pack_text",
    "skill_diagnostic_codes",
]

# The pack ships inside the wheel, so its version is the framework version. A
# consumer stamps it to record which version's guidance the pack carries.
PACK_VERSION = protean.__version__

# The skills link into ``references/`` from their own subtree, so anything that
# copies the skills out has to copy ``references/`` too.
AGENTS_SOURCE = "AGENTS.md"
SKILLS_DIR = "skills"
SKILL_FILE = "SKILL.md"
REFERENCES_DIR = "references"


def pack_files() -> Traversable:
    """Return the pack root as an ``importlib.resources`` traversable."""
    return resources.files(__name__)


def read_pack_text(*parts: str) -> str:
    """Return a text resource of the pack, addressed by its path segments.

    Raises:
        ValueError: A segment is empty, ``.`` or ``..``, or contains a path
            separator. The check stops a caller from reading outside the pack
            on a filesystem install.
    """
    resource = pack_files()
    for part in parts:
        if not part or part in (".", "..") or "/" in part or "\\" in part:
            raise ValueError(f"invalid pack path segment: {part!r}")
        resource = resource / part
    return resource.read_text(encoding="utf-8")


def load_agents_source() -> str:
    """Return the packaged AGENTS.md source text."""
    return read_pack_text(AGENTS_SOURCE)


def iter_skills() -> list[str]:
    """Return the sorted names of the skills in the pack.

    A skill is a directory under ``skills/`` that holds a ``SKILL.md``. A stray
    file or a directory without a ``SKILL.md`` is ignored.
    """
    skills_root = pack_files() / SKILLS_DIR
    return sorted(
        child.name
        for child in skills_root.iterdir()
        if child.is_dir() and (child / SKILL_FILE).is_file()
    )


# A skill declares the diagnostic codes it teaches under
# ``metadata.diagnostic_codes`` in the ``---``-fenced frontmatter of its SKILL.md.
# Protean has no YAML dependency. The framework controls the pack format, so a
# line scanner reads that one key. It reads the YAML an author relies on: the
# ``metadata`` nesting, tab or space indentation, same-indent or deeper block
# sequences, comment lines, end-of-line comments and quoted scalars. It is not a
# general YAML reader.
_FRONTMATTER_FENCE = "---"
_METADATA_KEY = "metadata"
_DIAGNOSTIC_CODES_KEY = "diagnostic_codes"
# ``.*?`` lets a bare ``-``, a YAML null item, match with an empty value.
# Otherwise it would fail to match and end the sequence early.
_BLOCK_ITEM = re.compile(r"^\s*-\s*(.*?)\s*$")


def _indent(line: str) -> int:
    """Return the line's indentation width, with tabs expanded.

    A raw character count makes a tab-indented item under a space-indented key
    look shallower than it is, and the item is dropped.
    """
    leading = line[: len(line) - len(line.lstrip())]
    return len(leading.expandtabs())


def _skippable(line: str) -> bool:
    """Return whether the line is blank or comment-only.

    YAML ignores such a line anywhere in a block, so it never ends a mapping
    block or a block sequence.
    """
    stripped = line.strip()
    return stripped == "" or stripped.startswith("#")


def _strip_comment(value: str) -> str:
    """Drop a YAML ``#`` comment that starts the value or follows whitespace.

    A ``#`` inside a token, such as ``a#b``, stays. A value that is only a
    comment becomes empty, as YAML reads a bare ``- # note`` item as null.
    """
    for index in range(len(value)):
        if value[index] == "#" and (index == 0 or value[index - 1] in " \t"):
            return value[:index].rstrip()
    return value


def _clean_scalar(value: str) -> str:
    value = _strip_comment(value.strip()).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1].strip()
    return value


def _dedup(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _frontmatter_lines(text: str) -> list[str]:
    """Return the lines inside a SKILL.md's leading ``---``-fenced block.

    Returns no lines when the first non-empty line is not a fence, or when the
    block has no closing fence.
    """
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if line.strip() == "":
            continue
        if line.strip() == _FRONTMATTER_FENCE:
            start = index
        break
    if start is None:
        return []
    body: list[str] = []
    for line in lines[start + 1 :]:
        if line.strip() == _FRONTMATTER_FENCE:
            return body
        body.append(line)
    return []


def _split_inline_list(value: str) -> list[str]:
    value = _strip_comment(value.strip()).strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    items = [_clean_scalar(item) for item in value.split(",")]
    return [item for item in items if item]


def _metadata_block(lines: list[str]) -> list[str] | None:
    """Return the lines inside the top-level ``metadata:`` mapping, or None.

    ``metadata`` must sit at indent 0 with no inline value. A trailing comment,
    as in ``metadata: # note``, still opens the block. The block ends at the
    next top-level key. An unindented blank or comment-only line does not end
    it. None means a ``diagnostic_codes`` key outside ``metadata`` is never
    read.
    """
    start = None
    for index, line in enumerate(lines):
        if _skippable(line) or _indent(line) != 0:
            continue
        head, sep, rest = line.strip().partition(":")
        if sep and head.strip() == _METADATA_KEY and _strip_comment(rest.strip()) == "":
            start = index
            break
    if start is None:
        return None
    block: list[str] = []
    for line in lines[start + 1 :]:
        if not _skippable(line) and _indent(line) == 0:
            break
        block.append(line)
    return block


def _collect_block_list(lines: list[str], key_indent: int) -> list[str]:
    """Return the items of the YAML block sequence in the lines after a ``key:`` line.

    Items are ``- VALUE`` lines at one indentation. The first item sets it, and
    it must be at least the key's indentation, because a shallower item belongs
    to a parent. The sequence ends at
    a sibling mapping key, a dedent or a re-indented item. A null item, such as
    a bare ``-`` or ``- # note``, sets the indentation and adds no code.
    """
    codes: list[str] = []
    seq_indent: int | None = None
    for line in lines:
        if _skippable(line):
            continue
        match = _BLOCK_ITEM.match(line)
        if match is None:
            break
        indent = _indent(line)
        if seq_indent is None:
            if indent < key_indent:
                break
            seq_indent = indent
        elif indent != seq_indent:
            break
        code = _clean_scalar(match.group(1))
        if code:
            codes.append(code)
    return codes


def _direct_child_indent(block: list[str]) -> int | None:
    """Return the indentation of the metadata block's first non-skippable line, or None.

    In well-formed YAML every direct child of the block shares that indentation.
    """
    for line in block:
        if not _skippable(line):
            return _indent(line)
    return None


def _parse_diagnostic_codes(lines: list[str]) -> list[str]:
    """Return the de-duplicated ``metadata.diagnostic_codes`` of frontmatter lines.

    The key must be a direct child of the top-level ``metadata`` mapping. A
    ``diagnostic_codes`` key one level deeper is not read. It reads the
    block-list form, ``- CODE`` on its own indented line, and the inline form,
    ``[CODE, CODE]``. It ignores a trailing comment on the key line. Returns ``[]`` when there is no ``metadata`` block or no
    ``diagnostic_codes`` key.
    """
    block = _metadata_block(lines)
    if block is None:
        return []
    child_indent = _direct_child_indent(block)
    for index, line in enumerate(block):
        if _skippable(line) or _indent(line) != child_indent:
            continue
        head, sep, rest = line.strip().partition(":")
        if not sep or head.strip() != _DIAGNOSTIC_CODES_KEY:
            continue
        inline = _strip_comment(rest.strip())
        if inline:
            return _dedup(_split_inline_list(inline))
        return _dedup(_collect_block_list(block[index + 1 :], _indent(line)))
    return []


def skill_diagnostic_codes(name: str) -> list[str]:
    """Return the diagnostic codes the named skill declares it teaches.

    A skill lists the codes under ``metadata.diagnostic_codes`` in its
    ``SKILL.md`` frontmatter. The framework keeps no separate map of them. The
    codes are members of :class:`~protean.ir.diagnostics.DiagnosticCode`.
    Returns ``[]`` for a skill with no frontmatter, no ``metadata`` block or no
    ``diagnostic_codes`` key.

    It raises when the skill's ``SKILL.md`` cannot be read. The name can be
    unknown, or the pack not installed. :func:`diagnostic_code_skills` returns
    an empty index instead when the pack is stripped. Core IR uses that
    function.
    """
    text = read_pack_text(SKILLS_DIR, name, SKILL_FILE)
    return _parse_diagnostic_codes(_frontmatter_lines(text))


@lru_cache(maxsize=1)
def diagnostic_code_skills() -> dict[str, list[str]]:
    """Map each diagnostic code to the sorted, de-duplicated skills that teach it.

    Caches the result. After a test points :func:`pack_files` at a different
    pack, it calls ``diagnostic_code_skills.cache_clear()``. It never raises on
    an incomplete pack. Core IR then keeps working when the wheel ships without
    the pack. When it cannot list the skills, it returns an empty index. It
    skips a skill it cannot read.
    """
    index: dict[str, list[str]] = {}
    try:
        skills = iter_skills()
    except Exception:
        logger.debug("Could not list the skills in the pack", exc_info=True)
        return {}
    for skill in skills:
        try:
            codes = skill_diagnostic_codes(skill)
        except Exception:
            logger.debug(
                "Could not read the diagnostic codes of skill %s", skill, exc_info=True
            )
            continue
        for code in codes:
            index.setdefault(code, []).append(skill)
    return {code: sorted(set(names)) for code, names in index.items()}
