"""Compute the anchors mkdocs publishes for a Markdown page, without a site build.

A heading publishes the slug of its title. An attribute list after an inline
element, as in ``| **What changed**{#row-anchor} | ... |``, publishes the id it
declares. ``rendered_ids`` renders a page with python-markdown, and the tests
compare the model with it.
"""

from __future__ import annotations

import re

import pytest

# Escaped underscores (`\_`) are part of the id. python-markdown reads an
# unescaped `__` inside the braces as bold markup and drops the id, so an id
# that holds `__` writes each underscore as `\_`.
_ATTR_LIST_ID = re.compile(r"\{:?\s*#((?:[\w-]|\\_)+)\s*\}")

# The extensions of `mkdocs.yml` that change which ids a page publishes, plus
# `toc`, which mkdocs always adds. `mdx_include`, `pymdownx.snippets` and
# `pymdownx.emoji` add no ids, and the snippets base paths would tie a render to
# the working directory.
_RENDER_EXTENSIONS = (
    "admonition",
    "attr_list",
    "def_list",
    "tables",
    "md_in_html",
    "pymdownx.details",
    "pymdownx.superfences",
    "toc",
)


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


_FENCE = re.compile(r"^(\s*)(`{3,}|~{3,})")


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


def _ids_in(lines: list[str]) -> list[str]:
    return [
        declared.replace("\\_", "_")
        for line in lines
        if not line.startswith("#")
        for declared in _ATTR_LIST_ID.findall(line)
        # python-markdown keeps an unescaped `__` between two word characters.
        # The model drops every one, so it asks for the escape in both cases.
        if "__" not in declared
    ]


def declared_ids(text: str) -> list[str]:
    """Return each id an attribute list in ``text`` publishes, repeats included."""
    return _ids_in(unfenced_lines(text))


def _explicit_id(title: str) -> str | None:
    """Return the id a heading's own trailing attribute list declares, if any."""
    declared = _ATTR_LIST_ID.search(title)
    if declared and not title[declared.end() :].strip():
        return declared.group(1).replace("\\_", "_")
    return None


def _headings(lines: list[str], taken: set[str]) -> list[tuple[str, str]]:
    titles = [
        (line, line.lstrip("#").strip()) for line in lines if line.startswith("#")
    ]
    explicit = {title: _explicit_id(title) for _, title in titles}
    # `toc` reserves every explicit heading id before it slugs any heading, so
    # `## Foo` above `## Renamed {#foo}` publishes `foo_1`.
    used = set(taken) | {anchor for anchor in explicit.values() if anchor}
    published: list[tuple[str, str]] = []
    for line, title in titles:
        if anchor := explicit[title]:
            published.append((line, anchor))
            continue
        base = slug(title)
        candidate, repeat = base, 0
        while candidate in used:
            repeat += 1
            candidate = f"{base}_{repeat}"
        used.add(candidate)
        published.append((line, candidate))
    return published


def headings(text: str) -> list[tuple[str, str]]:
    """Return each heading line of ``text`` with the anchor it publishes, in order.

    A repeated heading publishes ``_1``, ``_2`` and so on, with the underscore of
    python-markdown's ``toc``. ``toc`` collects the declared ids before it slugs
    the headings, so a heading whose slug matches a declared id also gets ``_1``.
    """
    lines = unfenced_lines(text)
    return _headings(lines, set(_ids_in(lines)))


def anchors(text: str) -> set[str]:
    """Return every anchor mkdocs publishes for ``text``.

    The guides repeat a "Who is affected" heading for each change, and only
    ``#who-is-affected_3`` reaches the fourth one. GitHub's renderer numbers the
    repeats with a hyphen, and the published links do not resolve against it.
    """
    lines = unfenced_lines(text)
    declared = set(_ids_in(lines))
    return declared | {anchor for _, anchor in _headings(lines, declared)}


def rendered_ids(text: str) -> set[str]:
    """Render ``text`` with the site's id-producing extensions and return its ids.

    Skips the calling test when python-markdown or pymdown-extensions is missing.
    """
    reason = "rendering needs the docs dependency group (uv sync --all-groups)"
    markdown = pytest.importorskip("markdown", reason=reason)
    pytest.importorskip("pymdownx", reason=reason)
    html = markdown.markdown(text, extensions=list(_RENDER_EXTENSIONS))
    return set(re.findall(r' id="([^"]+)"', html))
