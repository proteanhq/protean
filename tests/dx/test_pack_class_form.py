"""The skill pack teaches the class form, and no file shows an old class form.

The checks run the decorator pattern and the ``Base*``, inner ``Meta`` and
``register()`` pattern over every text file of the pack. They also check the
class-form findings of ``protean upgrade --check`` over its Python files.
"""

import re
import shutil
from pathlib import Path

import pytest

from protean import dx
from protean.upgrade_rewrite import scan

pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))

_FIELD_FORM_CODES = {
    "OLD_FIELD_FUNCTION",
    "FIELD_LENGTH_LIMIT_DROPPED",
    "FIELD_REFUSES_EMPTY",
    "FIELD_HOLDS_ENUM_MEMBER",
    "FIELD_NO_LONGER_GENERATED",
    "FIELD_HOLDS_UUID",
    "FIELD_HOLDS_INT",
    "FIELD_GENERATOR_CHANGED",
    "FIELD_MAY_HOLD_IDENTITY",
    "FIELD_TIME_FROM_EVENTS",
    "FIELD_TIME_NOW_FILLED",
    "CUSTOM_OPTION_MISSING",
    "SERIALIZER_RETURN_UNANNOTATED",
    "CONVERTER_ON_LEGAL_TYPE",
    "SERIALIZER_FORM_CHANGED",
    "CUSTOM_VALUE_OBJECT_EMBEDDED",
    "IDENTIFIER_NEEDS_MAX_LENGTH",
    "REFERENCE_ATTRIBUTE_REMOVED",
    "OLD_CHILD_METHOD",
    "CHILD_LOOKUP_RETURNS_FIRST",
    "CHILD_REMOVE_RAISES_IF_ABSENT",
    "OLD_VALUE_OBJECT_FROM_ENTITY",
}

# A sample that passes the flattened names on purpose, to show the error they raise.
_KEPT_CALLS = {
    ("value_object_nested", "FLATTENED_VALUE_OBJECT_NAME"),
}

_KINDS = (
    "aggregate|entity|value_object|command|event|query|projection|process_manager"
    "|command_handler|event_handler|query_handler|projector|domain_service"
    "|application_service|repository|database_model|subscriber|upcaster"
)
_BASES = (
    "Aggregate|Entity|ValueObject|Command|Event|Query|Projection|ProcessManager"
    "|CommandHandler|EventHandler|QueryHandler|Projector|DomainService"
    "|ApplicationService|Repository|DatabaseModel|Subscriber|Upcaster"
)
OLD_FORM = re.compile(
    rf"@[a-z_]+\.({_KINDS})\b"
    rf"|\bBase({_BASES})\b"
    r"|^\s*class Meta\b"
    r"|\.register\([A-Za-z_][A-Za-z0-9_.]*, *[a-z_]+="
)

# Each line that shows an old form beside its rewrite, or the error an AI gets.
KEPT = {
    (
        "skills/entity/references/configuration.md",
        "class Meta:  # Raises ConfigurationError",
    ),
}


def old_form_lines(root: Path) -> list[tuple[str, str]]:
    """Return each line under *root* that shows an old form, as (path, stripped line)."""
    found = []
    for path in sorted(root.rglob("*")):
        if path.suffix not in {".md", ".py"} or not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        found.extend(
            (relative, line.strip())
            for line in path.read_text(encoding="utf-8").splitlines()
            if OLD_FORM.search(line)
        )
    return found


def test_the_pack_shows_only_the_kept_old_forms():
    assert set(old_form_lines(PACK_ROOT)) == KEPT


@pytest.mark.parametrize(
    "line",
    [
        "@domain.aggregate",
        "@domain.event(part_of=Order)",
        "class Order(BaseAggregate):",
        "    class Meta:",
        'domain.register(Order, stream_category="order")',
    ],
)
def test_old_form_lines_finds_each_old_form(tmp_path, line):
    page = tmp_path / "skills/aggregate/SKILL.md"
    page.parent.mkdir(parents=True)
    page.write_text(f"```python\n{line}\nclass Order(Aggregate):\n```\n")

    assert old_form_lines(tmp_path) == [("skills/aggregate/SKILL.md", line.strip())]


def test_protean_upgrade_finds_no_old_class_form_in_the_pack(tmp_path):
    # Inside this repository, the scan would match names from every other file too.
    results = scan(shutil.copytree(PACK_ROOT, tmp_path / "pack"))

    assert results, "the scan read no Python file of the pack"
    assert [
        form.line
        for result in results
        for form in result.forms
        if form.finding.code not in _FIELD_FORM_CODES
        and (result.path.parent.name, form.finding.code) not in _KEPT_CALLS
    ] == []
