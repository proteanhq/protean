"""Build every DX-pack skill example and require it to initialize.

The examples run in one child interpreter, which keeps their domains and
registrations out of this test process. Each example loads under its own
module name, so their registrations cannot collide. The module name is never
``"__main__"``, so the runner skips each demo block. Several demo blocks start
a uvicorn server that never returns. ``test_example_demos.py`` runs the demo
blocks.

One framework import checks every example in a few seconds, so the module
carries no ``slow`` marker and ``protean test`` runs it.
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from protean import dx
from tests.dx.support import discover_assets
from tests.support.project_tests import passed_count, run_tests_in

pytestmark = pytest.mark.no_test_domain

# The clean-venv wheel check in CI proves that the built wheel ships the pack.
PACK_ROOT = Path(str(dx.pack_files()))
SKILLS_ROOT = PACK_ROOT / dx.SKILLS_DIR

# The runner executes assets by path, so it needs the pack unpacked on disk.
# ``dx.pack_files()`` does not promise a filesystem root, and a zip install has
# none. CI installs unzipped, so the skip fires only in the zip case.
if not PACK_ROOT.is_dir():
    pytest.skip(
        "DX pack is not unpacked on disk; the example runner needs a real "
        "directory to execute assets by path",
        allow_module_level=True,
    )


def _independent_asset_count() -> int:
    """Count example assets with ``os.walk``, apart from the glob in ``discover_assets``.

    A broken glob that matches nothing or too much then shows up as a count
    mismatch instead of an empty run.
    """
    total = 0
    for skill_dir in SKILLS_ROOT.iterdir():
        assets_dir = skill_dir / "assets"
        if not assets_dir.is_dir():
            continue
        for folder, subfolders, files in os.walk(assets_dir):
            # The test scaffolds of ``generate-test-scaffold`` are pytest
            # projects, so the walk skips them.
            if skill_dir.name == "generate-test-scaffold" and folder == str(assets_dir):
                subfolders[:] = [
                    name for name in subfolders if not name.startswith("scaffold_")
                ]
            total += files.count("domain.py")
    return total


ASSETS = discover_assets()

# The script the child interpreter runs.
RUNNER = Path(__file__).parent / "runners/init_examples.py"


def test_example_discovery_is_not_vacuous():
    # The independent walk catches a broken glob. The lower bound is below the
    # corpus size, so only a large deletion fails it.
    assert ASSETS, "discovered no example assets under the DX pack"
    assert len(ASSETS) == _independent_asset_count()
    assert len(ASSETS) >= 130


def test_discovery_leaves_out_the_scaffolds_and_the_relay():
    relative = [path.relative_to(SKILLS_ROOT).as_posix() for path in ASSETS]

    assert not [name for name in relative if "/scaffold_" in name]
    assert not [name for name in relative if name.endswith("app.py")]
    assert {
        "extract-bounded-context/assets/extract_bounded_context_after/sales/domain.py",
        "extract-bounded-context/assets/extract_bounded_context_after/fulfilment/domain.py",
    } <= set(relative)


def _run_examples(skills_root: Path, tmp_path: Path) -> tuple[dict, int]:
    """Run the child runner over ``skills_root``, and return its report and exit code."""
    report_path = tmp_path / "report.json"
    result = subprocess.run(
        [sys.executable, str(RUNNER), str(skills_root), str(report_path)],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )

    assert report_path.is_file(), (
        f"the example runner crashed before writing its report "
        f"(exit {result.returncode}):\n{result.stderr}"
    )
    return json.loads(report_path.read_text()), result.returncode


def test_every_example_builds_and_initializes(tmp_path):
    report, returncode = _run_examples(SKILLS_ROOT, tmp_path)

    # The child globs the assets on its own. This assertion catches a child that
    # checks fewer examples than this process discovered.
    assert report["count"] == len(ASSETS)
    assert report["failures"] == [], (
        "examples failed to build and initialize:\n" + "\n".join(report["failures"])
    )
    assert report["open"] == []
    assert returncode == 0


# Asset files that write a line to ``runs.log`` each time they run.
LOADER_ASSETS = Path(__file__).parent / "loader_assets"


def write_asset(skills_root: Path, case: str, *, empty: bool = False) -> Path:
    """Copy a counted asset to ``skill/assets/<case>/domain.py`` under ``skills_root``.

    With ``empty``, the asset declares no element.
    """
    path = skills_root / "skill" / "assets" / case / "domain.py"
    path.parent.mkdir(parents=True)
    source = LOADER_ASSETS / ("counted_empty.py" if empty else "counted.py")
    shutil.copyfile(source, path)
    return path


def test_the_runner_runs_each_asset_once(tmp_path):
    skills_root = tmp_path / "skills"
    path = write_asset(skills_root, "counted")

    report, returncode = _run_examples(skills_root, tmp_path)

    assert (report, returncode) == ({"count": 1, "failures": [], "open": []}, 0)
    assert (path.parent / "runs.log").read_text(encoding="utf-8") == "run\n"


def test_only_the_projection_error_cases_may_register_no_element(tmp_path):
    skills_root = tmp_path / "skills"
    for case in (
        "reference_field",
        "has_one_field",
        "value_object_field",
    ):
        write_asset(skills_root, case, empty=True)

    report, returncode = _run_examples(skills_root, tmp_path)

    assert report == {
        "count": 3,
        "failures": [
            (
                "skill/assets/value_object_field/domain.py: RuntimeError: example "
                "domain registers no elements"
            )
        ],
        "open": [],
    }
    assert returncode == 1


# `from_events()` builds a blank aggregate with every field `None` and skips
# declared defaults, then replays the events through `@apply`. A field the
# creation handler leaves unset stays `None`. `event-sourced-aggregate/SKILL.md`
# and its `references/anti-patterns.md` ("First Event's @apply Not Setting All
# Required Fields") teach that the first event's `@apply` sets every field.
# The check finds the creation handler from the source: the
# factory classmethod names the event it raises, and the handler is the
# `@apply` method annotated with that event type. A positional rule ("the
# first `@apply` wins") would pass a reordered asset that is wrong.


def _declared_defaults(class_node: ast.ClassDef) -> set[str]:
    """Return the fields the class body gives a default other than `None`.

    The default is the `default=` option of a call, or an assigned value that is
    not a call. A `default_factory` does not count.
    """
    defaults = set()
    for stmt in class_node.body:
        if not isinstance(stmt, ast.AnnAssign) or not isinstance(stmt.target, ast.Name):
            continue
        default = stmt.value
        if isinstance(default, ast.Call):
            default = next(
                (kw.value for kw in default.keywords if kw.arg == "default"), None
            )
        if default is not None and ast.unparse(default) != "None":
            defaults.add(stmt.target.id)
    return defaults


def _is_event_sourced(class_node: ast.ClassDef) -> bool:
    return any(
        kw.arg == "event_sourced" and getattr(kw.value, "value", False) is True
        for kw in class_node.keywords
    )


def _creation_event(class_node: ast.ClassDef) -> str | None:
    """Return the event type the factory classmethod raises, or `None` without a factory."""
    for stmt in class_node.body:
        if not isinstance(stmt, ast.FunctionDef):
            continue
        if not any(
            isinstance(d, ast.Name) and d.id == "classmethod"
            for d in stmt.decorator_list
        ):
            continue
        for node in ast.walk(stmt):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "raise_"
                and node.args
                and isinstance(node.args[0], ast.Call)
                and isinstance(node.args[0].func, ast.Name)
            ):
                return node.args[0].func.id
    return None


def _apply_handler(class_node: ast.ClassDef, event: str) -> ast.FunctionDef | None:
    for stmt in class_node.body:
        if not isinstance(stmt, ast.FunctionDef):
            continue
        if not any(
            isinstance(d, ast.Name) and d.id == "apply" for d in stmt.decorator_list
        ):
            continue
        args = stmt.args.args
        if (
            len(args) == 2
            and isinstance(args[1].annotation, ast.Name)
            and args[1].annotation.id == event
        ):
            return stmt
    return None


def _fields_assigned(func: ast.FunctionDef) -> set[str]:
    assigned = set()
    for node in ast.walk(func):
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AugAssign):
            targets = [node.target]
        for target in targets:
            if (
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id == "self"
            ):
                assigned.add(target.attr)
    return assigned


def _event_sourced_aggregates() -> list[tuple[Path, ast.ClassDef]]:
    found = []
    for path in ASSETS:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found.extend(
            (path, node)
            for node in ast.walk(tree)
            if isinstance(node, ast.ClassDef) and _is_event_sourced(node)
        )
    return found


def test_the_event_sourced_aggregate_sweep_is_not_vacuous():
    aggregates = _event_sourced_aggregates()
    assert len(aggregates) >= 6, (
        "expected the pack's event-sourced example aggregates, found "
        f"{[node.name for _, node in aggregates]}"
    )
    defaulted = [node.name for _, node in aggregates if _declared_defaults(node)]
    assert "Product" in defaulted, defaulted


def test_creation_handler_sets_every_defaulted_field():
    # Regression case: `Product` in `upcaster/assets/upcaster_multi_step_chain/domain.py`
    # declares `discount_pct: float = 0.0`, so an `on_created` that
    # leaves it unset replays it as `None`.
    unset = []
    unchecked = []
    for path, node in _event_sourced_aggregates():
        event = _creation_event(node)
        if event is None:
            unchecked.append(
                f"{path.relative_to(SKILLS_ROOT)}: {node.name} has no factory classmethod that "
                "raises a creation event"
            )
            continue
        handler = _apply_handler(node, event)
        if handler is None:
            unchecked.append(
                f"{path.relative_to(SKILLS_ROOT)}: {node.name} raises {event} but has no `@apply` "
                f"handler annotated with {event}"
            )
            continue
        missing = _declared_defaults(node) - _fields_assigned(handler)
        if missing:
            unset.append(
                f"{path.relative_to(SKILLS_ROOT)}: {node.name}.{handler.name} (handles {event}) "
                f"leaves {sorted(missing)} unset"
            )

    assert not unchecked, (
        "every event-sourced example aggregate must expose the pair this "
        "check reads (a factory that raises a creation event, and the `@apply` "
        "handler for it), or the check goes blind on that aggregate while the "
        "aggregate count still passes:\n  " + "\n  ".join(unchecked)
    )
    assert not unset, (
        "`from_events()` bypasses declared field defaults, so a field the "
        "creation event's `@apply` handler does not set replays as `None`. "
        "These examples teach that bug:\n  " + "\n  ".join(unset)
    )


# A value object counts as used when its name appears elsewhere in its file:
# embedded through `ValueObject(...)`, built in a handler, or named in the demo.
# A name used only by its own class definition is an orphan.


def _is_value_object(class_node: ast.ClassDef) -> bool:
    return any(
        isinstance(base, ast.Name) and base.id == "ValueObject"
        for base in class_node.bases
    )


def _value_objects() -> list[tuple[Path, ast.Module, ast.ClassDef]]:
    found = []
    for path in ASSETS:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found.extend(
            (path, tree, node)
            for node in ast.walk(tree)
            if isinstance(node, ast.ClassDef) and _is_value_object(node)
        )
    return found


def _name_is_referenced(tree: ast.Module, declaration: ast.ClassDef, name: str) -> bool:
    """Return whether `name` appears as a `Name` node outside its own declaration.

    In a value object method that returns `Money(...)`, the declaration holds a
    `Name` node for `Money`. Counting that node would make every such value
    object look used.
    """
    own = {id(node) for node in ast.walk(declaration)}
    return any(
        isinstance(node, ast.Name) and node.id == name and id(node) not in own
        for node in ast.walk(tree)
    )


def test_the_value_object_sweep_is_not_vacuous():
    value_objects = _value_objects()
    assert len(value_objects) >= 40, (
        "expected the pack's example value objects, found "
        f"{sorted(node.name for _, _, node in value_objects)}"
    )


@pytest.mark.parametrize(
    ("label", "source", "referenced"),
    [
        (
            "an operation over its own type",
            """
class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)

    def add(self, other):
        return Money(amount=self.amount + other.amount)


class LineItem(Entity, part_of="Order"):
    unit_price: Decimal = field(precision=19, scale=4)
""",
            False,
        ),
        (
            "embedded in an entity",
            """
class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)


class LineItem(Entity, part_of="Order"):
    unit_price: Money
""",
            True,
        ),
        (
            "constructed in a handler",
            """
class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)


class Order(Aggregate):
    def price(self):
        return Money(amount=Decimal("1"))
""",
            True,
        ),
        (
            "declared and nothing else",
            """
class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
""",
            False,
        ),
    ],
)
def test_the_value_object_sweep_ignores_the_declaration_itself(
    label, source, referenced
):
    tree = ast.parse(source)
    declaration = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and node.name == "Money"
    )

    assert _name_is_referenced(tree, declaration, "Money") is referenced, label


def test_every_value_object_is_referenced():
    # Regression case: `es_aggregate_with_entities/domain.py` declares `Money`, and a
    # plain `Float` for `LineItem.unit_price` leaves `Money` an orphan.
    orphans = []
    for path, tree, declaration in _value_objects():
        if not _name_is_referenced(tree, declaration, declaration.name):
            orphans.append(
                f"{path.relative_to(SKILLS_ROOT)}: value object {declaration.name} is declared but "
                "never used"
            )

    assert not orphans, (
        "a value object an asset declares but never uses shows the reader a "
        "concept the asset does not actually demonstrate:\n  " + "\n  ".join(orphans)
    )


# The reference sweep checks only the source. The example runner skips each
# demo block. The tests in `asset_checks/` run the code that builds and reads
# the value objects, in a child interpreter like the runner's.


def test_the_examples_value_objects_work_at_runtime(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")

    result = run_tests_in(
        tmp_path, [Path(__file__).parent / "asset_checks" / "test_asset_runtime.py"]
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert passed_count(result) == 13, result.stdout
