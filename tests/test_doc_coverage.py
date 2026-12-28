"""Check that every element type has a building-block concept page or an API reference page.

``ALLOWLIST`` holds the known gaps, each with a reason. A new element type with no
page fails CI. The skills repository runs a matching check from each element
type to its skill.
"""

from pathlib import Path

from protean.utils import DomainObjects

_ROOT = Path(__file__).resolve().parents[1]
_BUILDING_BLOCKS = _ROOT / "docs" / "concepts" / "building-blocks"
_API = _ROOT / "docs" / "reference" / "api"

# The maintainer removes an entry once its element type has a page.
ALLOWLIST = {
    "EVENT_SOURCED_REPOSITORY": "Covered in the event-sourcing / repositories docs; "
    "no standalone page.",
    "UPCASTER": "Infrastructure helper for event schema migration, not a domain "
    "building block; documented under concepts/internals/event-upcasting.md.",
}


def _kebab(element: DomainObjects) -> str:
    return element.name.lower().replace("_", "-")


def _plural(singular: str) -> str:
    return singular[:-1] + "ies" if singular.endswith("y") else singular + "s"


def _is_documented(element: DomainObjects) -> bool:
    singular = _kebab(element)
    return (_BUILDING_BLOCKS / f"{_plural(singular)}.md").exists() or (
        _API / f"{singular}.md"
    ).exists()


def test_every_element_type_is_documented_or_allowlisted():
    missing = []
    for element in DomainObjects:
        if element.name in ALLOWLIST:
            continue
        if not _is_documented(element):
            missing.append(element.name)

    assert not missing, (
        "Protean element type(s) with no building-block or API doc page: "
        f"{sorted(missing)}.\nAdd docs/concepts/building-blocks/<plural>.md or "
        "docs/reference/api/<singular>.md, or add the element to ALLOWLIST with a reason."
    )


def test_allowlist_entries_are_current_elements():
    valid = {e.name for e in DomainObjects}
    stale = sorted(name for name in ALLOWLIST if name not in valid)
    assert not stale, (
        f"ALLOWLIST references element type(s) no longer in DomainObjects: {stale}."
    )
