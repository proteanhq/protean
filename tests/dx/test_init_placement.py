"""Check that a skill page calls ``init()`` only in the last block of a domain.

A domain registers its classes when ``init()`` traverses its folder. The page
runner gives each domain's blocks one module, so a class in a block after the
``init()`` call is declared in a domain that has already initialised, and its
class statement raises. Each block that builds a ``Domain`` starts a new group,
and ``# fragment`` blocks do not run, so the check skips them.
"""

from __future__ import annotations

import io
import tokenize
from pathlib import Path

import pytest

from protean import dx
from tests.support.snippets import builds_domain, extract_blocks

pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))
SKILLS_ROOT = PACK_ROOT / dx.SKILLS_DIR

if not PACK_ROOT.is_dir():
    pytest.skip(
        "DX pack is not unpacked on disk; the check reads pages by path",
        allow_module_level=True,
    )


def calls_init(source: str) -> bool:
    """Return whether ``source`` calls ``.init(`` outside a comment or string.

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
        dot.exact_type == tokenize.DOT
        and name.type == tokenize.NAME
        and name.string == "init"
        and paren.exact_type == tokenize.LPAR
        for dot, name, paren in zip(tokens, tokens[1:], tokens[2:], strict=False)
    )


def early_init_lines(text: str) -> list[int]:
    """Return the first line of each block that calls ``init()`` too early.

    A block calls it too early when a later runnable block belongs to the same
    domain group.
    """
    groups: list[list[int]] = [[]]
    calls: dict[int, bool] = {}
    for block in extract_blocks(text):
        if block.fragment:
            continue
        if builds_domain(block.source):
            groups.append([])
        groups[-1].append(block.line)
        calls[block.line] = calls_init(block.source)
    return [line for group in groups for line in group[:-1] if calls[line]]


def _pages() -> list[Path]:
    return sorted(
        [*SKILLS_ROOT.glob("*/SKILL.md"), *SKILLS_ROOT.glob("*/references/*.md")]
    )


def test_every_page_calls_init_in_the_last_block_of_its_domain():
    pages = _pages()
    assert len(pages) >= 100, f"found only {len(pages)} pages"
    problems = [
        f"{page.relative_to(SKILLS_ROOT).as_posix()}:{line}"
        for page in pages
        for line in early_init_lines(page.read_text(encoding="utf-8"))
    ]
    assert problems == [], (
        "move init() to the last runnable block of its domain:\n" + "\n".join(problems)
    )


def _page(*blocks: str) -> str:
    return "".join(f"Text.\n\n```python\n{block}```\n\n" for block in blocks)


def test_init_before_a_later_block_of_its_domain_fails():
    aggregate_page = (SKILLS_ROOT / "aggregate" / "SKILL.md").read_text("utf-8")
    page = aggregate_page + _page("class Late(Aggregate):\n    name = String()\n")
    assert early_init_lines(page) != []


def test_init_in_the_last_block_of_the_first_domain_passes():
    aggregate_page = (SKILLS_ROOT / "aggregate" / "SKILL.md").read_text("utf-8")
    blocks = [block for block in extract_blocks(aggregate_page) if not block.fragment]
    first_group = [blocks[0]]
    for block in blocks[1:]:
        if builds_domain(block.source):
            break
        first_group.append(block)
    assert len(first_group) > 1
    # Each block keeps no init() call, and the last block of the first group
    # gets one.
    sources = [
        "\n".join(line for line in block.source.splitlines() if ".init(" not in line)
        + "\n"
        for block in blocks
    ]
    sources[len(first_group) - 1] += "domain.init()\n"
    assert early_init_lines(_page(*sources)) == []


def test_init_in_the_last_block_of_each_domain_passes():
    page = _page(
        'first = Domain(name="First")\n',
        "class Order(Aggregate):\n    name = String()\n\nfirst.init()\n",
        'second = Domain(name="Second")\n\nsecond.init()\n',
    )
    assert early_init_lines(page) == []


def test_init_in_the_first_domain_before_its_last_block_fails():
    page = _page(
        'first = Domain(name="First")\nfirst.init()\n',
        "class Order(Aggregate):\n    name = String()\n",
        'second = Domain(name="Second")\n',
    )
    assert early_init_lines(page) == [4]


def test_a_fragment_after_init_is_skipped():
    page = _page(
        'first = Domain(name="First")\nfirst.init()\n',
        "# fragment\nclass Order(Aggregate): ...\n",
    )
    assert early_init_lines(page) == []


@pytest.mark.parametrize(
    "source",
    [
        "# domain.init()\n",
        'text = "domain.init()"\n',
        "initialize()\n",
        "domain.init\n",
    ],
)
def test_a_mention_of_init_that_is_no_call_is_ignored(source):
    assert calls_init(source) is False


def test_a_call_with_arguments_counts():
    assert calls_init("domain.init(traverse=False)\n") is True
