"""No fenced Python block on the skill pack's pages declares a field in the old form.

The check writes each block that parses to its own file and runs
``protean upgrade --check`` over the files. Class-form findings belong to
``test_pack_class_form.py``, and the text around the blocks belongs to
``test_pack_field_text.py``.
"""

import ast
import json
from collections.abc import Collection
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean import dx
from protean.cli import app
from protean.upgrade_rewrite.field_form import SUPPORTED
from tests.support.snippets import Block, extract_blocks

pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))

if not PACK_ROOT.is_dir():
    pytest.skip(
        "DX pack is not unpacked on disk; the pages are read by path",
        allow_module_level=True,
    )

# The pages that show an old field form, in a fragment beside its rewrite.
ALLOWLIST: frozenset[str] = frozenset()

_CLASS_FORM_CODES = {
    "OLD_DECORATOR",
    "OLD_KIND_CALL",
    "OLD_BASE_NAME",
    "OLD_REGISTER_OPTIONS",
    "OLD_REGISTER_IN_FOLDER",
    "OLD_REGISTER_DATABASE_MODEL",
}

# A page's blocks use the field functions without importing them. The import binds
# `Decimal` to the old field function, so a block that calls `Decimal(...)` for a
# number must import it from `decimal`. `ValueObject` also names the base
# class, so only a block that calls it imports the old field.
_FIELDS = sorted(SUPPORTED - {"ValueObject"})


def _import_line(source: str) -> str:
    calls_value_object = any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "ValueObject"
        for node in ast.walk(ast.parse(source))
    )
    names = [*_FIELDS, "ValueObject"] if calls_value_object else _FIELDS
    return f"from protean.fields import {', '.join(names)}\n"


def _parses(source: str) -> bool:
    try:
        ast.parse(source)
    except SyntaxError:
        return False
    return True


def _page_blocks(root: Path) -> list[tuple[str, Block]]:
    """Return ``(page, block)`` for each block under ``root`` that parses."""
    return [
        (page.relative_to(root).as_posix(), block)
        for page in sorted(root.rglob("*.md"))
        for block in extract_blocks(page.read_text(encoding="utf-8"))
        if _parses(block.source)
    ]


def _field_findings(root: Path, folder: Path) -> list[tuple[str, int, str, bool]]:
    """Return ``(page, page line, code, in a fragment)`` for each field finding."""
    folder.mkdir()
    blocks = _page_blocks(root)
    for index, (_, block) in enumerate(blocks):
        (folder / f"block_{index}.py").write_text(
            _import_line(block.source) + block.source, encoding="utf-8"
        )

    result = CliRunner().invoke(
        app, ["upgrade", "--check", "--format", "json", str(folder)]
    )
    assert result.exit_code in (0, 1), result.output

    found = []
    for finding in json.loads(result.stdout):
        if finding["code"] in _CLASS_FORM_CODES:
            continue
        path, line = finding["element"].rsplit(":", 1)
        # `_import_line` wrote the first line, which is not on the page.
        if int(line) == 1:
            continue
        page, block = blocks[int(Path(path).stem.removeprefix("block_"))]
        # The import takes the file's first line, and both counts start at 1.
        found.append(
            (page, block.line + int(line) - 2, finding["code"], block.fragment)
        )
    return sorted(found)


def field_form_problems(
    root: Path, folder: Path, allowlist: Collection[str] = ()
) -> list[str]:
    """Return ``page:line: code`` for each old field form a page may not show."""
    return [
        f"{page}:{line}: {code}"
        for page, line, code, fragment in _field_findings(root, folder)
        if not (fragment and page in allowlist)
    ]


def test_the_pack_shows_no_old_field_form(tmp_path):
    assert len(_page_blocks(PACK_ROOT)) > 1000

    problems = field_form_problems(PACK_ROOT, tmp_path / "blocks", ALLOWLIST)

    assert problems == [], "\n".join(problems)


# The page has a line above the block and a second block below it, so a wrong
# line count points at another line.
_PAGE = """# Product

```python
class Product(Aggregate):
    sku: str
    {declaration}
```

```python
{second}
```
"""
_OLD_FIELD = "name = String(max_length=50)"


def _page(
    root: Path,
    *,
    page: str = "skills/aggregate/SKILL.md",
    declaration: str = "name: str = field(max_length=50)",
    second: str = "class Order(Aggregate):\n    note: str",
) -> Path:
    path = root / "pack" / page
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        _PAGE.format(declaration=declaration, second=second), encoding="utf-8"
    )
    return root / "pack"


def _old_block(marker: str = "") -> str:
    return f"{marker}class X(Aggregate):\n    {_OLD_FIELD}"


def _codes(problems: list[str], location: str) -> set[str]:
    """Return the codes of ``problems``, which must all be at ``location``."""
    assert {problem.rpartition(": ")[0] for problem in problems} == {location}
    return {problem.rpartition(": ")[2] for problem in problems}


def test_a_page_in_the_new_form_has_no_problem(tmp_path):
    root = _page(tmp_path)

    assert len(_page_blocks(root)) == 2
    assert field_form_problems(root, tmp_path / "blocks") == []


def test_a_runnable_old_field_is_reported_at_its_page_line(tmp_path):
    root = _page(tmp_path, declaration=_OLD_FIELD)

    problems = field_form_problems(root, tmp_path / "blocks")

    assert "OLD_FIELD_FUNCTION" in _codes(problems, "skills/aggregate/SKILL.md:6")


def test_an_old_field_in_a_second_block_is_reported_at_its_page_line(tmp_path):
    root = _page(tmp_path, second=_old_block())

    problems = field_form_problems(root, tmp_path / "blocks")

    assert "OLD_FIELD_FUNCTION" in _codes(problems, "skills/aggregate/SKILL.md:11")


def test_an_allowlisted_page_shows_an_old_field_only_in_a_fragment(tmp_path):
    page = "skills/aggregate/SKILL.md"
    root = _page(tmp_path, declaration=_OLD_FIELD, second=_old_block("# fragment\n"))

    problems = field_form_problems(root, tmp_path / "blocks", {page})

    assert "OLD_FIELD_FUNCTION" in _codes(problems, f"{page}:6")


def test_a_fragment_on_any_other_page_is_reported(tmp_path):
    root = _page(tmp_path, second=_old_block("# fragment\n"))

    problems = field_form_problems(
        root, tmp_path / "blocks", {"skills/entity/SKILL.md"}
    )

    assert "OLD_FIELD_FUNCTION" in _codes(problems, "skills/aggregate/SKILL.md:12")


def test_an_old_value_object_field_is_reported_and_the_base_class_is_not(tmp_path):
    root = _page(
        tmp_path,
        declaration="price = ValueObject(Money)",
        second="class Money(ValueObject):\n    currency: str",
    )

    problems = field_form_problems(root, tmp_path / "blocks")

    assert "OLD_FIELD_FUNCTION" in _codes(problems, "skills/aggregate/SKILL.md:6")


def test_an_import_of_a_removed_name_is_reported_at_its_page_line(tmp_path):
    root = _page(tmp_path, second="from protean.fields import HasMany")

    problems = field_form_problems(root, tmp_path / "blocks")

    assert problems == ["skills/aggregate/SKILL.md:10: OLD_FIELD_IMPORT"]


def test_a_block_that_does_not_parse_leaves_the_others_checked(tmp_path):
    root = _page(tmp_path, declaration="name: str = (", second=_old_block())

    problems = field_form_problems(root, tmp_path / "blocks")

    assert "OLD_FIELD_FUNCTION" in _codes(problems, "skills/aggregate/SKILL.md:11")


def test_an_old_class_form_is_left_to_the_class_form_test(tmp_path):
    root = _page(tmp_path, second="@domain.aggregate\nclass X:\n    note: str")

    assert field_form_problems(root, tmp_path / "blocks") == []


def test_a_removed_child_method_is_reported(tmp_path):
    root = _page(
        tmp_path,
        second="""\
class Item(Entity, part_of="Order"):
    note: str

class Order(Aggregate):
    items: list[Item] = field(default_factory=list)

    def add(self):
        self.add_items(Item(note="a"))""",
    )

    problems = field_form_problems(root, tmp_path / "blocks")

    assert problems == ["skills/aggregate/SKILL.md:17: OLD_CHILD_METHOD"]


def test_each_allowlisted_page_still_shows_an_old_form_in_a_fragment(tmp_path):
    findings = _field_findings(PACK_ROOT, tmp_path / "blocks")

    assert {page for page, _, _, fragment in findings if fragment} == ALLOWLIST
