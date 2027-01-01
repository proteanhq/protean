"""The prose of the dx pack names the new field form and the upgrade command.

``test_pack_field_form.py`` reads the fenced code. These checks read the text
around it.
"""

import re
from pathlib import Path

import pytest

from protean import dx
from protean.upgrade_rewrite.field_form import SUPPORTED
from tests.dx.support import SKILLS_ROOT, load_asset

pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))
PROJECTION = SKILLS_ROOT / "projection"

_OLD_FIELD_IN_BACKTICKS = re.compile(
    r"`(String|Text|Integer|Float|Decimal|Boolean|Date|DateTime|Identifier|Auto|List"
    r"|Dict|HasOne|HasMany|Reference|ValueObject|Custom)\("
    r"|`(String|Text|Integer|Float|Boolean|Date|DateTime|Identifier|Auto|HasOne"
    r"|HasMany|Reference|Custom)`"
)


def _old_names(root: Path) -> list[tuple[str, str]]:
    """Return the page and text of each line that names an old field function."""
    return [
        (page.relative_to(root).as_posix(), line)
        for page in sorted(root.rglob("*.md"))
        for line in page.read_text(encoding="utf-8").splitlines()
        if _OLD_FIELD_IN_BACKTICKS.search(line)
    ]


def _read(page: str) -> str:
    return (PACK_ROOT / page).read_text(encoding="utf-8")


def test_the_pack_text_names_no_old_field_function():
    assert list(PACK_ROOT.rglob("*.md")), "the pack has no page to read"
    assert _old_names(PACK_ROOT) == []


@pytest.mark.parametrize("name", ["`String(max_length=50)`", "`HasMany`"])
def test_an_old_field_name_in_prose_is_found(tmp_path, name):
    (tmp_path / "page.md").write_text(f"Declare it with {name}.\n", encoding="utf-8")

    assert _old_names(tmp_path) == [("page.md", f"Declare it with {name}.")]


def test_the_conventions_show_one_field_form():
    text = _read("rules/protean-conventions.md")

    assert "Declare a field with a type annotation" in text
    assert "both patterns" not in text.lower()
    assert re.findall(rf"\b(?:{'|'.join(SUPPORTED)})\(", text) == []


@pytest.mark.parametrize("page", ["AGENTS.md", "skills/add-field/SKILL.md"])
def test_a_page_names_both_upgrade_commands(page):
    text = _read(page)

    assert "`field()`" in text
    assert "`protean upgrade --check <path>`" in text
    assert "`protean upgrade <path>`" in text


def test_add_field_leaves_the_remaining_sites_to_the_author():
    text = _read("skills/add-field/SKILL.md")

    assert "The author resolves each site the command cannot rewrite." in text


@pytest.mark.parametrize("case", ["reference_field", "has_one_field"])
def test_the_restrictions_page_quotes_the_error_raised(case):
    folder = PROJECTION / "assets/projection_field_validation" / case
    error = load_asset(folder / "domain.py").error

    text = _read("skills/projection/references/field-type-restrictions.md")

    assert f"Error: ``{error}``" in text


def test_the_projection_page_quotes_the_error_raised():
    folder = PROJECTION / "assets/projection_field_validation/reference_field"
    error = load_asset(folder / "domain.py").error
    # The page's example has other names than the asset.
    for name, page_name in [
        ("UserRoleView", "OrderView"),
        ("Role", "Customer"),
        ("role", "customer"),
    ]:
        error = error.replace(name, page_name)

    assert error in _read("skills/projection/SKILL.md").splitlines()
