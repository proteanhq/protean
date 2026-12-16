"""The event and command skills keep the fixes that made their examples correct.

The snippet runner proves only that each block runs. It misses a block that runs
but teaches a mistake, such as a hand-written snapshot event.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from protean import dx
from tests.dx.support import discover_assets
from tests.support.lifespan import empty_with_blocks, lifespan_yields
from tests.support.snippets import extract_blocks

pytestmark = pytest.mark.no_test_domain

SKILLS_ROOT = Path(str(dx.pack_files())) / dx.SKILLS_DIR

if not SKILLS_ROOT.is_dir():
    pytest.skip(
        "DX pack is not unpacked on disk; the scan reads skills by path",
        allow_module_level=True,
    )

SKILLS = (
    "event",
    "command",
    "add-event",
    "add-command",
    "add-use-case",
    "event-sourced-aggregate",
    "upcaster",
)


def runnable_sources(skill: str) -> list[tuple[str, str]]:
    """Return ``(label, source)`` for every runnable block and asset of ``skill``.

    A ``# fragment`` block shows a wrong example on purpose, so it is left out.
    """
    root = SKILLS_ROOT / skill
    sources = []
    for path in sorted(root.rglob("*.md")):
        for block in extract_blocks(path.read_text(encoding="utf-8")):
            if not block.fragment:
                label = f"{path.relative_to(SKILLS_ROOT)}:{block.line}"
                sources.append((label, block.source))
    sources.extend(
        (str(path.relative_to(SKILLS_ROOT)), path.read_text(encoding="utf-8"))
        for path in discover_assets(SKILLS_ROOT)
        if path.is_relative_to(root)
    )
    return sources


def parsed_classes(skill: str) -> list[tuple[str, ast.ClassDef]]:
    classes = []
    for label, source in runnable_sources(skill):
        tree = ast.parse(source)
        classes.extend(
            (label, node) for node in ast.walk(tree) if isinstance(node, ast.ClassDef)
        )
    return classes


def base_names(node: ast.ClassDef) -> list[str]:
    return [ast.unparse(base) for base in node.bases]


def keyword_names(node: ast.ClassDef) -> set[str]:
    return {keyword.arg for keyword in node.keywords if keyword.arg}


def init_methods_that_raise_events(classes) -> list[str]:
    return [
        f"{label}: {node.name}.__init__"
        for label, node in classes
        for item in node.body
        if isinstance(item, ast.FunctionDef)
        and item.name == "__init__"
        and _calls_raise(item)
    ]


def _calls_raise(function: ast.FunctionDef) -> bool:
    return any(
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "raise_"
        for call in ast.walk(function)
    )


def test_every_skill_has_runnable_code():
    for skill in SKILLS:
        assert parsed_classes(skill), skill


@pytest.mark.parametrize("skill", SKILLS)
def test_no_example_raises_an_event_from_init(skill):
    assert init_methods_that_raise_events(parsed_classes(skill)) == []


def test_the_init_scan_finds_an_init_that_raises():
    tree = ast.parse(
        "class Customer:\n"
        "    def __init__(self, **kwargs):\n"
        "        super().__init__(**kwargs)\n"
        "        self.raise_(CustomerRegistered(id=self.id))\n"
    )
    classes = [("x.md:1", node) for node in tree.body]
    assert init_methods_that_raise_events(classes) == ["x.md:1: Customer.__init__"]


def test_no_event_class_carries_a_version_in_its_name():
    events = [
        (label, node.name)
        for label, node in parsed_classes("event")
        if "Event" in base_names(node)
    ]
    assert events
    versioned = [
        f"{label}: {name}" for label, name in events if re.search(r"V\d", name)
    ]
    assert versioned == []


@pytest.mark.parametrize("skill", ["event", "upcaster"])
def test_every_runnable_upcaster_names_the_event_and_versions_it_converts(skill):
    upcasters = [
        (label, node)
        for label, node in parsed_classes(skill)
        if {"Upcaster", "BaseUpcaster"} & set(base_names(node))
    ]
    assert upcasters
    incomplete = [
        f"{label}: {node.name}"
        for label, node in upcasters
        if "Upcaster" not in base_names(node)
        or not {"event_type", "from_version", "to_version"} <= keyword_names(node)
    ]
    assert incomplete == []


def test_the_event_skill_shows_generated_fact_events():
    text = (SKILLS_ROOT / "event" / "SKILL.md").read_text(encoding="utf-8")
    assert "fact_events=True" in text
    assert "OrderFactEvent" in text
    assert "Snapshot" not in text


def test_the_event_skill_says_event_sourced_aggregates_raise_first():
    text = (SKILLS_ROOT / "event" / "SKILL.md").read_text(encoding="utf-8")
    assert (
        "The business method raises the event, and an `@apply` method changes "
        "the state." in text
    )


def test_the_event_sourced_skill_keeps_rules_13_and_14():
    text = (SKILLS_ROOT / "event-sourced-aggregate" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    assert "13. **A failed handler writes no events**" in text
    assert "14. **`reserved=[...]` names removed fields**" in text


def test_every_add_command_lifespan_closes_the_domain_in_a_finally():
    yields = [
        (label, line, closed)
        for label, source in runnable_sources("add-command")
        for line, closed in lifespan_yields(source)
    ]

    assert len({label for label, _, _ in yields}) >= 4
    assert [y for y in yields if not y[2]] == []


def test_no_add_command_lifespan_keeps_an_empty_cleanup_block():
    sources = [
        (label, source)
        for label, source in runnable_sources("add-command")
        if lifespan_yields(source)
    ]

    assert len(sources) >= 4
    assert [
        (label, empty_with_blocks(s)) for label, s in sources if empty_with_blocks(s)
    ] == []
