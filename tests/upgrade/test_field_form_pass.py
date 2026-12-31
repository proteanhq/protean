"""The field-form rewrite, its findings and its committed round-trip tree."""

import ast
import json
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean.cli import app
from protean.upgrade_rewrite import _check_compiles, scan
from protean.upgrade_rewrite.field_types import class_binds
from tests.support import removed_fields

runner = CliRunner()
TREES = Path(__file__).parents[1] / "support" / "upgrade_trees"
LEFT = TREES / "field_form_left"
LOAD_TREE = TREES / "scripts" / "load_tree.py"
BEHAVIOUR_CODES = {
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
    "REFERENCE_ATTRIBUTE_REMOVED",
}


def _upgrade(*args):
    return runner.invoke(app, ["upgrade", *(str(arg) for arg in args)])


def _tree(tmp_path: Path) -> Path:
    tree = tmp_path / "field_form"
    shutil.copytree(TREES / "field_form_old", tree)
    (tree / "pyproject.toml").touch()
    return tree


def _case(tmp_path: Path, name: str, *extra: str) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    (root / "pyproject.toml").touch()
    path = root / "module.py"
    shutil.copy(LEFT / name, path)
    for other in extra:
        shutil.copy(LEFT / other, root / other)
    return path


def _snapshot(tree: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(tree)): path.read_bytes()
        for path in sorted(tree.rglob("*"))
        if path.is_file()
    }


def _lines_at(result, line: int) -> list[str]:
    return [text for text in result.stdout.splitlines() if f"module.py:{line}:" in text]


@pytest.fixture(scope="module")
def rewritten_models(tmp_path_factory):
    tree = _tree(tmp_path_factory.mktemp("models"))
    result = _upgrade(tree)
    return tree / "shop" / "models.py", result


@pytest.fixture(scope="module")
def model_check(tmp_path_factory):
    tree = _tree(tmp_path_factory.mktemp("model-check"))
    result = _upgrade("--check", tree, "--format", "json")
    return json.loads(result.stdout), result, tree / "shop" / "models.py"


FIELD_REWRITES = {
    "name = String(max_length=50, required=True)": (
        "name: str = field(max_length=50)  # Keep this comment."
    ),
    "code = String(max_length=8, default=make_code)": (
        "code: str = field(max_length=8, default_factory=make_code)"
    ),
    "title = String(required=True)": "title: str",
    "order_id = Identifier()": "order_id: str | None = None",
    "body = Text(required=True)": "body: str",
    "amount = Integer(required=True)": "amount: int",
    "ratio = Float(required=True)": "ratio: float",
    "price = Decimal(precision=10, scale=2, required=True)": (
        "price: decimal.Decimal = field(precision=10, scale=2)"
    ),
    "flag = Boolean()": "flag: bool | None = None",
    "born_on = Date(required=True)": "born_on: datetime.date",
    "placed_at = DateTime(required=True)": "placed_at: datetime.datetime",
    "tags = List(String, required=True)": "tags: list[str]",
    "rows = List(content_type=Dict(), required=True)": "rows: list[dict[str, Any]]",
    "items = List()": "items: list[Any] = field(default_factory=list)",
    "metadata = Dict()": (
        "metadata: dict[str, Any] | list[Any] = field(default_factory=dict)"
    ),
    "state = Dict(required=True)": "state: dict[str, Any] | list[Any]",
    "count = Integer(required=True, default=0)": "count: int = 0",
    "size = String(max_length=2, required=True)": "size: str = field(max_length=2)",
    'note = String(max_length=50, default="")': (
        'note: str = field(max_length=50, min_length=0, default="")'
    ),
    'nickname = String(max_length=20, default="anon")': (
        'nickname: str = field(max_length=20, default="anon")'
    ),
    "notes = String(max_length=100)": (
        "notes: str | None = field(max_length=100, default=None)"
    ),
    "optional_tags = List(content_type=String)": (
        "optional_tags: list[str] = field(default_factory=list)"
    ),
    'color = String(choices=Color, default="RED")': "color: Color = Color.RED",
    "status = Status(OrderStatus, transitions=T, default=OrderStatus.DRAFT)": (
        "status: OrderStatus = field(transitions=T, default=OrderStatus.DRAFT)"
    ),
    "a = Integer(min_value=1)": "a: int | None = field(min_value=1, default=None)",
    "b: Integer(min_value=1)": "b: int | None = field(min_value=1, default=None)",
    "c: int = Integer(min_value=1)": "c: int | None = field(min_value=1, default=None)",
}


@pytest.mark.parametrize(("old", "statement"), FIELD_REWRITES.items())
def test_rewrites_field_statements(rewritten_models, old, statement):
    path, result = rewritten_models
    assert result.exit_code == 0, result.stdout
    assert statement in path.read_text(), old


def test_round_trip_matches_expected_loads_and_is_idempotent(tmp_path):
    tree = _tree(tmp_path)

    first = _upgrade(tree)
    check = _upgrade("--check", tree)
    rewritten = _snapshot(tree)
    second = _upgrade(tree)

    assert first.exit_code == 0, first.stdout
    assert check.stdout.splitlines() == ["No old forms found."]
    assert check.exit_code == 0
    assert second.exit_code == 0
    assert second.stdout.splitlines() == [
        "0 file(s) rewritten, 0 form(s) left unchanged"
    ]
    assert _snapshot(tree) == rewritten
    (tree / "pyproject.toml").unlink()
    assert _snapshot(tree) == _snapshot(TREES / "field_form_expected")
    done = subprocess.run(
        [
            sys.executable,
            str(LOAD_TREE),
            str(TREES / "field_form_expected"),
            "shop.domain:shop",
        ],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert done.returncode == 0, done.stderr


def test_json_entries_keep_source_fixes_and_behaviour_order(model_check, tmp_path):
    entries, result, path = model_check
    old = [entry for entry in entries if entry["code"] == "OLD_FIELD_FUNCTION"]
    expected = {
        path: FIELD_REWRITES,
        path.parent / "layout.py": {
            "name = String(max_length=50, required=True)": (
                "name: str = field(max_length=50)  # After the field."
            ),
            "order_id = Identifier()": "order_id: str | None = None",
        },
    }
    assert result.exit_code == 1
    assert len(old) == sum(len(rewrites) for rewrites in expected.values())
    assert len({entry["element"] for entry in old}) == len(old)
    for entry in old:
        file, _line = entry["element"].rsplit(":", 1)
        entry_path = Path(file)
        detail = entry["detail"]
        assert entry_path in expected
        assert detail in expected[entry_path]
        source_lines = entry_path.read_text().splitlines()
        line = (
            source_lines.index(next(text for text in source_lines if detail in text))
            + 1
        )
        assert entry["element"] == f"{entry_path}:{line}"
        assert entry["level"] == "warning"
        assert entry["title"] == "Field declared with a legacy field function"
        remediation = expected[entry_path][detail].split("  #", 1)[0]
        assert entry["remediation"] == remediation
    behaviours = [entry for entry in entries if entry["code"] in BEHAVIOUR_CODES]
    assert behaviours
    for entry in behaviours:
        related = [
            candidate
            for candidate in entries
            if candidate["element"] == entry["element"]
        ]
        assert related[0]["code"] == "OLD_FIELD_FUNCTION"
        assert related[1:] == [
            candidate for candidate in related if candidate["code"] in BEHAVIOUR_CODES
        ]
        assert entry["level"] == "warning"
    rich = _upgrade("--check", _tree(tmp_path))
    non_behaviour = [entry for entry in entries if entry["code"] not in BEHAVIOUR_CODES]
    assert f"{len(non_behaviour)} old form(s) found" in rich.stdout


def test_main_tree_emits_only_the_expected_empty_and_length_findings(model_check):
    entries, _, _ = model_check
    by_element = {}
    for entry in entries:
        by_element.setdefault(entry["element"], []).append(entry["code"])
    title = next(
        entry["element"]
        for entry in entries
        if entry["detail"] == "title = String(required=True)"
    )
    color = next(
        entry["element"]
        for entry in entries
        if entry["detail"] == 'color = String(choices=Color, default="RED")'
    )
    body = next(
        entry["element"]
        for entry in entries
        if entry["detail"] == "body = Text(required=True)"
    )
    assert "FIELD_LENGTH_LIMIT_DROPPED" in by_element[title]
    length = next(
        entry
        for entry in entries
        if entry["element"] == title and entry["code"] == "FIELD_LENGTH_LIMIT_DROPPED"
    )
    assert length["title"] == "String field loses the limit of 255 characters"
    assert "FIELD_LENGTH_LIMIT_DROPPED" not in by_element[color]
    assert "FIELD_HOLDS_ENUM_MEMBER" in by_element[color]
    assert "FIELD_LENGTH_LIMIT_DROPPED" not in by_element[body]


def test_a_rewritten_value_object_field_needs_no_alias(tmp_path):
    tree = tmp_path / "imports"
    shutil.copytree(TREES / "imports", tree)
    (tree / "pyproject.toml").touch()
    path = tree / "shop" / "money.py"

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "EmbeddedValueObject" not in text
    assert "class Money(ValueObject):" in text
    assert "amount: float | None = None" in text
    assert "name: str | None = None" in text
    assert "balance: Money | None = None" in text


def test_application_string_is_not_a_field(tmp_path):
    path = _case(tmp_path, "application_string.py", "probe.py")
    before = path.read_bytes()

    check = _upgrade("--check", path)
    result = _upgrade(path.parent)

    assert check.stdout.splitlines() == ["No old forms found."]
    assert result.exit_code == 0
    assert path.read_bytes() == before
    assert "count: int" in (path.parent / "probe.py").read_text()


def test_imported_fields_module_is_rewritten(tmp_path):
    path = _case(tmp_path, "fields_module.py")

    result = _upgrade(path)

    assert result.exit_code == 0
    text = path.read_text()
    assert "code: str = field(max_length=5)" in text
    assert "from protean.fields import field" in text


def test_module_level_call_is_left(tmp_path):
    path = _case(tmp_path, "module_level.py")
    before = path.read_bytes()

    check = _upgrade("--check", path)
    result = _upgrade(path)

    assert check.exit_code == 1
    assert _lines_at(check, 3) == [
        f"{path}:3: OLD_FIELD_FUNCTION Left unchanged: a field call outside a class field statement becomes a shared field type. Declare that type, then reference it here."
    ]
    assert result.exit_code == 1
    assert path.read_bytes() == before


def test_aliased_imports_and_positional_arguments_are_rewritten(tmp_path):
    path = _case(tmp_path, "import_alias.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "name: str = field(max_length=50)" in text
    assert "count: int = field(min_value=1)" in text
    assert "tags: list[str]" in text
    assert "TextField" not in text
    assert "from protean.fields import field" in text


def test_default_kinds_are_sorted_from_source(tmp_path):
    path = _case(tmp_path, "defaults.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    for statement in [
        "first: str = field(default_factory=list)",
        "second: str = field(default_factory=lambda: [1, 2])",
        "third: str = field(default_factory=datetime.now)",
        "fourth: str = field(default_factory=make_code)",
        "fifth: str = PREFIX",
        "sixth: str = field(default_factory=uuid4)",
        "seventh: str = field(default_factory=set)",
        "count: int = -1",
    ]:
        assert statement in text


def test_ambiguous_default_is_left_with_both_fixes(tmp_path):
    path = _case(tmp_path, "ambiguous_default.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert "default=" in result.stdout
    assert "default_factory=" in result.stdout
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "name",
    ["star_args.py", "identifier.py", "auto_now.py", "kwargs.py"],
)
def test_unpacked_and_deferred_options_are_left(tmp_path, name):
    path = _case(tmp_path, name)
    before = path.read_bytes()

    check = _upgrade("--check", path)
    result = _upgrade(path)

    assert check.exit_code == 1
    assert "OLD_FIELD_FUNCTION" in check.stdout
    assert result.exit_code == 1
    assert path.read_bytes() == before


def test_optional_required_error_key_is_left(tmp_path):
    path = _case(tmp_path, "optional_error.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert "`required`" in result.stdout
    assert path.read_bytes() == before


def test_unresolved_enum_is_left(tmp_path):
    path = _case(tmp_path, "unresolved_enum.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert any("OLD_FIELD_FUNCTION" in line for line in _lines_at(result, 7))
    assert path.read_bytes() == before


def test_imported_enum_is_resolved_through_the_project(tmp_path):
    path = _case(tmp_path, "imported_enum.py", "colors.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert "color: Color = Color.RED" in path.read_text()


def test_standard_type_bindings_cover_direct_module_and_any_imports(tmp_path):
    path = _case(tmp_path, "import_bindings.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "born_on: datetime.date" in text
    assert "price: Decimal" in text
    assert "items: list[Any] = field(default_factory=list)" in text
    assert "metadata: dict[str, Any] | list[Any] = field(default_factory=dict)" in text


def test_class_any_binding_forces_the_module_annotation(tmp_path):
    path = _case(tmp_path, "class_any.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "import typing" in text
    assert "items: list[typing.Any] = field(default_factory=list)" in text


def test_class_method_with_a_module_name_forces_a_from_import(tmp_path):
    path = _case(tmp_path, "datetime_method.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "from datetime import date" in text
    assert "born_on: date\n" in text


def test_dotted_enum_module_is_resolved(tmp_path):
    path = _case(tmp_path, "enum_dotted.py", "colors.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert "color: colors.Color = colors.Color.RED" in path.read_text()


def test_enum_reexport_is_followed_to_its_declaration(tmp_path):
    path = _case(tmp_path, "enum_reexport.py", "actual.py")
    shutil.copy(LEFT / "forward.py", path.parent / "colors.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert "color: Color = Color.RED" in path.read_text()


def test_enum_reexport_cycle_is_left(tmp_path):
    path = _case(tmp_path, "enum_cycle.py", "reexport.py")
    shutil.copy(LEFT / "cycle.py", path.parent / "colors.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert path.read_bytes() == before


def test_missing_enum_reexport_is_left(tmp_path):
    path = _case(tmp_path, "enum_reexport.py")
    shutil.copy(LEFT / "missing_reexport.py", path.parent / "colors.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert path.read_bytes() == before


def test_dotted_enum_reached_through_a_from_import(tmp_path):
    path = _case(tmp_path, "enum_dotted_from.py")
    package = path.parent / "pkg"
    package.mkdir()
    for name in ("__init__.py", "colors.py"):
        shutil.copy(LEFT / "pkg" / name, package / name)

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert "color: colors.Color = colors.Color.RED" in path.read_text()


def test_enum_reader_skips_compound_and_computed_members(tmp_path):
    path = _case(tmp_path, "enum_members.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert "color: Color = Color.RED" in path.read_text()


def test_class_that_is_not_an_enum_is_left(tmp_path):
    path = _case(tmp_path, "not_enum.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert path.read_bytes() == before


def test_remaining_default_and_error_dictionary_edges(tmp_path):
    path = _case(tmp_path, "default_edges.py")

    result = _upgrade(path)

    assert result.exit_code == 1
    text = path.read_text()
    assert "empty_list: str = field(default_factory=list)" in text
    assert "empty_dict: str = field(default_factory=dict)" in text
    assert "empty_set: str = field(default_factory=lambda: {1, 2})" in text
    assert 'lambda_default: str = field(default_factory=lambda: "X")' in text
    assert "unknown = String(default=make_code())" in text
    assert "items = List(content_type=CustomType)" in text
    assert "bad_messages = String(error_messages=[])" in text
    assert 'bad_keys = String(error_messages={1: "Bad"})' in text


def test_item_with_options_is_left_and_names_a_shared_type(tmp_path):
    path = _case(tmp_path, "item_options.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert "shared field type" in result.stdout
    assert path.read_bytes() == before


@pytest.mark.parametrize("name", ["value_object_item.py", "dict_value_type.py"])
def test_value_object_item_and_value_types_are_left(tmp_path, name):
    path = _case(tmp_path, name)
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert any("OLD_FIELD_FUNCTION" in line for line in _lines_at(result, 9))
    assert path.read_bytes() == before


def test_collection_inside_a_collection_is_left(tmp_path):
    path = _case(tmp_path, "nested_list.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert any("OLD_FIELD_FUNCTION" in line for line in _lines_at(result, 5))
    assert path.read_bytes() == before


def test_required_error_key_depends_on_the_final_field(tmp_path):
    path = _case(tmp_path, "required_keys.py")

    result = _upgrade(path)

    assert result.exit_code == 1
    text = path.read_text()
    assert (
        'nickname: str = field(max_length=20, error_messages={"required": "Give one"}, default="anon")'
        in text
    )
    assert 'count = Integer(default=0, error_messages={"required": "Give one"})' in text
    assert (
        'tags: list[str] | None = field(error_messages={"required": "Give one"}, '
        "default=None)"
    ) in text
    assert "`required`" in result.stdout


def test_unbounded_unique_and_indexed_strings_are_left(tmp_path):
    path = _case(tmp_path, "unique_unbounded.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert (
        len(
            [
                line
                for line in result.stdout.splitlines()
                if "OLD_FIELD_FUNCTION" in line
            ]
        )
        == 3
    )
    assert all(
        "max_length" in line
        for line in result.stdout.splitlines()
        if "OLD_FIELD_FUNCTION" in line
    )
    for line_number in (6, 8):
        old = next(
            line
            for line in _lines_at(result, line_number)
            if "OLD_FIELD_FUNCTION" in line
        )
        assert "The stored column holds 255 characters" in old
    text = next(line for line in _lines_at(result, 7) if "OLD_FIELD_FUNCTION" in line)
    assert "255 characters" not in text
    assert path.read_bytes() == before


def test_explicit_none_max_length_does_not_warn_about_255(tmp_path):
    path = _case(tmp_path, "unbounded_none.py")

    result = _upgrade(path)

    assert result.exit_code == 0
    assert "title: str = field(max_length=None)" in path.read_text()
    assert "FIELD_LENGTH_LIMIT_DROPPED" not in result.stdout


def test_field_name_clash_leaves_only_statements_that_need_field(tmp_path):
    path = _case(tmp_path, "field_clash.py")

    result = _upgrade(path)

    assert result.exit_code == 1
    text = path.read_text()
    assert "name = String(max_length=5, required=True)" in text
    assert "active: bool" in text
    assert "already binds `field`" in result.stdout


def test_typing_module_binding_is_reused(tmp_path):
    path = _case(tmp_path, "typing_module.py")

    result = _upgrade(path)

    assert result.exit_code == 0
    text = path.read_text()
    assert "items: list[typing.Any] = field(default_factory=list)" in text
    assert (
        "metadata: dict[str, typing.Any] | list[typing.Any] = field(default_factory=dict)"
        in text
    )
    assert "from typing import Any" not in text


def test_datetime_from_import_is_reused(tmp_path):
    path = _case(tmp_path, "datetime_short.py")

    result = _upgrade(path)

    assert result.exit_code == 0
    text = path.read_text()
    assert "placed_at: datetime\n" in text
    assert not text.startswith("import datetime")


def test_class_datetime_binding_forces_a_from_import(tmp_path):
    path = _case(tmp_path, "datetime_class.py")

    result = _upgrade(path)

    assert result.exit_code == 0
    text = path.read_text()
    assert "from datetime import date" in text
    assert "born_on: date\n" in text


def test_class_and_field_import_changes_merge(tmp_path):
    path = _case(tmp_path, "class_merge.py")

    check = _upgrade("--check", path, "--format", "json")
    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "import datetime\n" in text
    assert "from protean import Aggregate, Domain\n" in text
    assert "from protean.fields import field\n" in text
    entries = json.loads(check.stdout)
    locations = {
        entry["code"]: entry["element"].rsplit(":", 1)[1]
        for entry in entries
        if entry["code"] == "OLD_DECORATOR"
    }
    field_lines = [
        entry["element"].rsplit(":", 1)[1]
        for entry in entries
        if entry["code"] == "OLD_FIELD_FUNCTION"
    ]
    assert locations["OLD_DECORATOR"] == "7"
    assert field_lines == ["9", "10"]


def test_rewrite_output_orders_left_and_behaviour_findings(tmp_path):
    path = _case(tmp_path, "behaviour_output.py")

    result = _upgrade(path)

    assert result.exit_code == 1
    assert "from protean.fields import String, field\n" in path.read_text()
    lines = result.stdout.splitlines()
    assert lines[0] == f"rewrote {path}"
    assert "module.py:3: OLD_FIELD_FUNCTION" in lines[1]
    assert len([line for line in lines if "FIELD_LENGTH_LIMIT_DROPPED" in line]) == 1
    assert len([line for line in lines if "FIELD_REFUSES_EMPTY" in line]) == 1
    assert lines[-1] == "1 file(s) rewritten, 1 form(s) left unchanged"
    assert (
        lines.index(
            next(line for line in lines if "FIELD_LENGTH_LIMIT_DROPPED" in line)
        )
        > 1
    )


def test_behaviour_findings_alone_leave_rewrite_exit_code_unchanged(tmp_path):
    path = _case(tmp_path, "behaviour_only.py")

    result = _upgrade(path)
    check = _upgrade("--check", path)

    assert result.exit_code == 0
    assert (
        result.stdout.splitlines()[-1]
        == "1 file(s) rewritten, 0 form(s) left unchanged"
    )
    assert "FIELD_LENGTH_LIMIT_DROPPED" in result.stdout
    assert "FIELD_REFUSES_EMPTY" in result.stdout
    assert check.stdout.splitlines() == ["No old forms found."]
    assert check.exit_code == 0


def test_empty_value_findings_and_their_negative_cases(tmp_path):
    path = _case(tmp_path, "required_empty.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    for line in (5, 6, 7):
        assert any("FIELD_REFUSES_EMPTY" in text for text in _lines_at(result, line))
    tags = next(text for text in _lines_at(result, 5) if "FIELD_REFUSES_EMPTY" in text)
    assert "[]" in tags
    assert 'item `""`' in tags
    metadata = next(
        text for text in _lines_at(result, 6) if "FIELD_REFUSES_EMPTY" in text
    )
    assert "The new form refuses `{}` and `[]`." in metadata
    for line in (8, 9, 10):
        assert not any(
            "FIELD_REFUSES_EMPTY" in text for text in _lines_at(result, line)
        )


def test_required_string_with_a_default_keeps_refusing_empty_text(tmp_path):
    path = _case(tmp_path, "required_empty_default.py")

    result = _upgrade(path)

    assert result.exit_code == 1, result.stdout
    for line in (5, 6):
        assert any(
            "refuses its own default" in text for text in _lines_at(result, line)
        )
    text = path.read_text()
    assert 'note = String(max_length=20, required=True, default="")' in text
    assert 'body = Text(required=True, default="")' in text
    assert (
        "nickname: str | None = field(max_length=20, min_length=1, default=None)"
        in text
    )
    assert 'label: str = field(max_length=20, default="anon")' in text
    assert not any("FIELD_REFUSES_EMPTY" in text for text in _lines_at(result, 8))


def test_options_keep_source_order_and_choices_become_a_list(tmp_path):
    path = _case(tmp_path, "options.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert (
        'size: str = field(max_length=2, unique=True, choices=["S", "M"], '
        'description="Size", sanitize=True)'
    ) in path.read_text()


def test_status_keeps_transitions_and_converts_its_default(tmp_path):
    path = _case(tmp_path, "status.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert (
        "status: OrderStatus = field("
        "transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]}, "
        "default=OrderStatus.DRAFT)"
    ) in path.read_text()


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (
            '{"DRAFT": ["PLACED"], "PLACED": ("DRAFT",)}',
            (
                "{OrderStatus.DRAFT: [OrderStatus.PLACED], "
                "OrderStatus.PLACED: (OrderStatus.DRAFT,)}"
            ),
        ),
        (
            "{OrderStatus.DRAFT.value: [OrderStatus.PLACED]}",
            "{OrderStatus.DRAFT: [OrderStatus.PLACED]}",
        ),
        ("MOVES", "MOVES"),
        (
            "{OrderStatus.DRAFT: [OrderStatus.PLACED]}",
            "{OrderStatus.DRAFT: [OrderStatus.PLACED]}",
        ),
        ("{**MOVES, OrderStatus.PLACED: DONE}", "{**MOVES, OrderStatus.PLACED: DONE}"),
        ("(moves := MOVES)", "(moves := MOVES)"),
        ("None", "None"),
        (
            '{"DRAFT": {"PLACED"}, FIRST: [*DONE, SECOND]}',
            "{OrderStatus.DRAFT: {OrderStatus.PLACED}, FIRST: [*DONE, OrderStatus.PLACED]}",
        ),
        (
            '{**{"DRAFT": ["PLACED"]}}',
            "{**{OrderStatus.DRAFT: [OrderStatus.PLACED]}}",
        ),
    ],
)
def test_transitions_name_each_state_as_a_member(tmp_path, old, new):
    path = _case(tmp_path, "status_map_values.py")
    path.write_text(path.read_text().replace('{"DRAFT": ["PLACED"]}', old))

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert (
        f"status: OrderStatus = field(transitions={new}, default=OrderStatus.DRAFT)"
    ) in path.read_text()
    runpy.run_path(str(path))


@pytest.mark.parametrize(
    "transitions",
    [
        '{"DRAFT": ["PLACED", "LOST"]}',
        '{"LOST": ["PLACED"]}',
        "VALUES",
        '{"DRAFT": VALUE_TARGETS}',
        '{"DRAFT": [*VALUE_TARGETS]}',
        "{**VALUES}",
        "(states := VALUES)",
        "CHANGED",
        '{"DRAFT": frozenset({"PLACED"})}',
        '{"DRAFT": ["PLACED"] + ["DRAFT"]}',
        'dict(DRAFT=["PLACED"])',
        '{OtherStatus.DRAFT: ["PLACED"]}',
        '{OtherStatus.DRAFT.value: ["PLACED"]}',
        '{"DRAFT": ["PLA"  # Keep this comment.\n        "CED"]}',
    ],
)
def test_transitions_with_an_unsettled_state_stay_and_are_reported(
    tmp_path, transitions
):
    path = _case(tmp_path, "status_map_values.py")
    path.write_text(
        path.read_text()
        .replace('{"DRAFT": ["PLACED"]}', transitions)
        .replace(
            "\n\nclass Order(",
            """
VALUES = {"DRAFT": ["PLACED"]}
VALUE_TARGETS = ["PLACED"]
CHANGED = {OrderStatus.DRAFT: [OrderStatus.PLACED]}
CHANGED[OrderStatus.PLACED] = ["DRAFT"]


class OtherStatus(Enum):
    DRAFT = "DRAFT"


class Order(""",
        )
    )
    old = f'status = Status(OrderStatus, transitions={transitions}, default="DRAFT")'
    assert old in path.read_text()

    result = _upgrade(path)

    assert result.exit_code == 1, result.stdout
    assert old in path.read_text()
    assert (
        "OLD_FIELD_FUNCTION Left unchanged: the source does not show that each state"
        " in `transitions` is a member of `OrderStatus`."
    ) in result.stdout


MEMBER_STATES = "OrderStatus.DRAFT: [OrderStatus.PLACED]"


def _named_map_case(tmp_path: Path, declared: str, after: str) -> Path:
    """Return a module whose field takes the map that ``declared`` assigns to ``MOVES``."""
    path = _case(tmp_path, "status_map_values.py")
    source = path.read_text().replace('{"DRAFT": ["PLACED"]}', "MOVES")
    (old,) = [line for line in source.splitlines() if line.startswith("MOVES = ")]
    path.write_text(source.replace(old, f"{declared}\n{after}"))
    return path


@pytest.mark.parametrize(
    "transitions", ["CHANGED", "{OrderStatus.DRAFT: CHANGED[OrderStatus.DRAFT]}"]
)
@pytest.mark.parametrize(
    "change",
    [
        'CHANGED[OrderStatus.DRAFT].append("DRAFT")',
        'CHANGED.get(OrderStatus.DRAFT).append("DRAFT")',
        'for targets in CHANGED.values(): targets.append("DRAFT")',
        'list.append(CHANGED[OrderStatus.DRAFT], "DRAFT")',
        'dict.update(CHANGED, {"DRAFT": []})',
        'dict(transitions=CHANGED)["transitions"].clear()',
        'alias = CHANGED\nalias[OrderStatus.DRAFT].append("DRAFT")',
        'targets = CHANGED[OrderStatus.DRAFT]\ntargets += ["DRAFT"]',
        'held = {"moves": CHANGED}\nheld["moves"].clear()',
        "(alias := CHANGED).keys()\nalias.clear()",
        "OrderStatus.moves = CHANGED",
        "for targets in [CHANGED]: targets.clear()",
        "def moves(): return CHANGED",
    ],
)
def test_a_map_changed_through_its_name_keeps_the_old_call(
    tmp_path, transitions, change
):
    path = _case(tmp_path, "status_map_values.py")
    path.write_text(
        path.read_text()
        .replace('{"DRAFT": ["PLACED"]}', transitions)
        .replace(
            "DONE = [",
            "CHANGED = {OrderStatus.DRAFT: [OrderStatus.PLACED]}\n"
            f"{change}\nDONE = [",
        )
    )

    result = _upgrade(path)

    assert result.exit_code == 1, result.stdout
    assert f"status = Status(OrderStatus, transitions={transitions}" in path.read_text()


@pytest.mark.parametrize(
    ("declared", "change"),
    [
        ("MOVES = OTHER = {STATES}", 'OTHER[OrderStatus.DRAFT] = ["DRAFT"]'),
        ("OTHER = MOVES = {STATES}", "OTHER.clear()"),
        ("MOVES = OTHER = {STATES}", "alias = OTHER\nalias.clear()"),
        ("MOVES = OrderStatus.moves = {STATES}", "OrderStatus.moves.clear()"),
        ("MOVES = (OTHER := {STATES})", "OTHER.clear()"),
        (
            "MOVES = {OrderStatus.DRAFT: (OTHER := [OrderStatus.PLACED])}",
            'OTHER.append("DRAFT")',
        ),
    ],
)
def test_a_map_changed_through_another_name_of_its_statement_keeps_the_old_call(
    tmp_path, declared, change
):
    path = _named_map_case(
        tmp_path, declared.replace("STATES", MEMBER_STATES), f"{change}\n"
    )

    result = _upgrade(path)

    assert result.exit_code == 1, result.stdout
    assert "status = Status(OrderStatus, transitions=MOVES" in path.read_text()


@pytest.mark.parametrize(
    "declared",
    [
        "MOVES = OTHER = {STATES}",
        "MOVES = (OTHER := {STATES})",
        "MOVES = {OrderStatus.DRAFT: (OTHER := [OrderStatus.PLACED])}",
    ],
)
def test_a_map_only_read_through_each_name_of_its_statement_is_kept(tmp_path, declared):
    path = _named_map_case(
        tmp_path,
        declared.replace("STATES", MEMBER_STATES),
        "assert len([*OTHER]) == 1\n",
    )

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert "status: OrderStatus = field(transitions=MOVES," in path.read_text()
    runpy.run_path(str(path))


@pytest.mark.parametrize(
    "read",
    [
        "def can_move(old, new): return new in MOVES[old]",
        "for state in MOVES: print(state)",
        "STATES = [*MOVES, *DONE]",
        "STATES = {state.name for state in MOVES.keys()}",
        "alias: dict = MOVES\nassert OrderStatus.DRAFT in alias",
        (
            "class Other(BaseAggregate):\n"
            "    status = Status(OrderStatus, transitions={**MOVES})"
        ),
    ],
)
def test_a_map_that_the_module_only_reads_is_kept(tmp_path, read):
    path = _case(tmp_path, "status_map_values.py")
    path.write_text(
        path.read_text()
        .replace('{"DRAFT": ["PLACED"]}', "MOVES")
        .replace("\n\nclass Order(", f"\n{read}\n\n\nclass Order(")
    )

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert (
        "status: OrderStatus = field(transitions=MOVES, default=OrderStatus.DRAFT)"
    ) in path.read_text()
    runpy.run_path(str(path))


@pytest.mark.parametrize(
    ("before_class", "in_class"),
    [
        ("", "    STEPS = {OrderStatus.DRAFT: [OrderStatus.PLACED]}\n"),
        ("from steps import STEPS\n", ""),
    ],
    ids=["class body", "import"],
)
def test_a_map_of_members_bound_outside_the_module_level_keeps_the_old_call(
    tmp_path, before_class, in_class
):
    path = _case(tmp_path, "status_map_values.py")
    (path.parent / "steps.py").write_text(
        path.read_text().partition("\n\nclass Order(")[0]
        + "\n\nSTEPS = {OrderStatus.DRAFT: [OrderStatus.PLACED]}\n"
    )
    head, class_line, body = (
        path.read_text()
        .replace('{"DRAFT": ["PLACED"]}', "STEPS")
        .partition("class Order(BaseAggregate):\n")
    )
    assert class_line
    path.write_text(before_class + head + class_line + in_class + body)

    result = _upgrade(path)

    assert result.exit_code == 1, result.stdout
    assert "status = Status(OrderStatus, transitions=STEPS," in path.read_text()


LOCAL_NAMES = {
    "constant": """
STATE = "DRAFT"


def build():
    STATE = "PLACED"

    class Order(BaseAggregate):
        status = Status(OrderStatus, transitions={STATE: ["DRAFT"]})
""",
    "enum": """
def build():
    class OrderStatus(Enum):
        DRAFT = "PLACED"
        PLACED = "DRAFT"

    class Order(BaseAggregate):
        status = Status(OrderStatus, transitions={"DRAFT": ["PLACED"]})
""",
    "default": """
STATE = "DRAFT"


def build(STATE):
    class Order(BaseAggregate):
        status = Status(OrderStatus, default=STATE)
""",
    "plain default": """
STATE = "DRAFT"


def build(STATE):
    class Order(BaseAggregate):
        status = String(default=STATE)
""",
    "class body": """
STATE = "DRAFT"


class Order(BaseAggregate):
    STATE: ClassVar[str] = "PLACED"
    status = Status(OrderStatus, transitions={STATE: ["DRAFT"]})
""",
    "class body in a function": """
STATE = "DRAFT"


def build():
    class Order(BaseAggregate):
        STATE: ClassVar[str] = "PLACED"
        status = Status(OrderStatus, transitions={STATE: ["DRAFT"]})
""",
    "plain default in a class body": """
STATE = "DRAFT"


def build():
    class Order(BaseAggregate):
        STATE: ClassVar[str] = "PLACED"
        status = String(default=STATE)
""",
}


def test_a_field_named_as_its_default_function_is_rewritten(tmp_path):
    path = _case(tmp_path, "field_named_as_default.py")

    result = _upgrade(path)

    assert "field(default_factory=date)" in path.read_text(), result.stdout


@pytest.mark.parametrize("name", LOCAL_NAMES)
def test_a_name_bound_around_the_field_is_not_the_module_name(tmp_path, name):
    path = _case(tmp_path, "status_map_values.py")
    head = path.read_text().partition("\n\nclass Order(")[0]
    source = (
        "from typing import ClassVar\n"
        + head.replace("import Status", "import Status, String")
        + LOCAL_NAMES[name]
    )
    path.write_text(source)
    (statement,) = [line for line in source.splitlines() if "status = S" in line]

    result = _upgrade(path)

    assert result.exit_code == 1, result.stdout
    assert statement in path.read_text().splitlines()


@pytest.mark.parametrize(
    ("extra", "member"),
    [
        ('__hidden = "PLACED"', "OLD"),
        ('_ignore_ = ["OLD"]', "PLACED"),
        ('_ignore_ = "OLD, OTHER"', "PLACED"),
        ('_ignore_ = {"OLD"}', "PLACED"),
    ],
)
def test_an_enum_name_that_is_no_member_is_never_written(tmp_path, extra, member):
    path = _case(tmp_path, "status_map_values.py")
    path.write_text(
        path.read_text().replace(
            '    DRAFT = "DRAFT"\n',
            f'    {extra}\n    OLD = "PLACED"\n    DRAFT = "DRAFT"\n',
        )
    )

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert f"{{OrderStatus.DRAFT: [OrderStatus.{member}]}}" in path.read_text()
    runpy.run_path(str(path))


def _size_case(tmp_path: Path, call: str) -> Path:
    path = _case(tmp_path, "default_limits.py")
    old = "Integer(default=LOW, min_value=FLOOR)"
    source = path.read_text()
    assert old in source
    function = call.partition("(")[0]
    path.write_text(
        source.replace(old, call).replace("import Integer", f"import {function}")
    )
    return path


REFUSED_DEFAULTS = {
    "Integer(default=0, min_value=1)": "min_value=1",
    "Float(default=2.5, max_value=2)": "max_value=2",
    'String(default="abc", max_length=2)': "max_length=2",
    'Text(default="a", min_length=2)': "min_length=2",
    'String(default="c", choices=["a", "b"])': 'choices=["a", "b"]',
    "Integer(default=LOW, min_value=FLOOR)": "min_value=FLOOR",
}


@pytest.mark.parametrize("call", REFUSED_DEFAULTS)
def test_a_default_that_its_field_refuses_keeps_the_old_call(tmp_path, call):
    path = _size_case(tmp_path, call)

    result = _upgrade(path)

    assert result.exit_code == 1, result.stdout
    assert f"size = {call}" in path.read_text()
    assert f"because it breaks `{REFUSED_DEFAULTS[call]}`" in result.stdout


@pytest.mark.parametrize(
    ("call", "new"),
    [
        ("Integer(default=1, min_value=1)", "int = field(min_value=1, default=1)"),
        (
            "Integer(default=2, choices=[1, 2])",
            "int = field(choices=[1, 2], default=2)",
        ),
        (
            "Integer(default=None, min_value=1)",
            "int | None = field(min_value=1, default=None)",
        ),
        (
            'String(default="ab", min_length=2, max_length=2)',
            'str = field(min_length=2, max_length=2, default="ab")',
        ),
    ],
)
def test_a_default_that_its_field_accepts_is_written(tmp_path, call, new):
    path = _size_case(tmp_path, call)

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert f"size: {new}" in path.read_text()
    runpy.run_path(str(path))


def test_error_message_keys_move_to_their_checks(tmp_path):
    path = _case(tmp_path, "error_keys.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert (
        'note: str = field(max_length=5, choices=["S", "M"], '
        'error_messages={"type": "Bad", "choices": "Pick one", '
        '"required": "Give one"})'
    ) in path.read_text()


def test_pickled_is_dropped(tmp_path):
    path = _case(tmp_path, "pickled.py")

    result = _upgrade(path)

    assert result.exit_code == 0
    text = path.read_text()
    assert "numbers: list[int]\n" in text
    assert "pickled" not in text


def test_enum_member_value_default_and_dropped_option(tmp_path):
    path = _case(tmp_path, "status_member.py")

    result = _upgrade(path)

    assert result.exit_code == 0
    assert "status: OrderStatus = OrderStatus.PENDING" in path.read_text()
    enum = next(
        line for line in result.stdout.splitlines() if "FIELD_HOLDS_ENUM_MEMBER" in line
    )
    for option in ("max_length", "min_length", "sanitize"):
        assert f"`{option}`" in enum
    assert "FIELD_LENGTH_LIMIT_DROPPED" not in result.stdout


def test_optional_enum_gets_none_and_builds(tmp_path):
    path = _case(tmp_path, "status_optional.py")

    result = _upgrade(path)

    assert result.exit_code == 0
    assert "status: OrderStatus | None = None\n" in path.read_text()
    enum = next(
        line for line in _lines_at(result, 12) if "FIELD_HOLDS_ENUM_MEMBER" in line
    )
    assert "`max_length`" in enum
    runpy.run_path(str(path))


def test_crlf_and_trailing_comments_survive(tmp_path):
    path = _case(tmp_path, "crlf.py")
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))

    result = _upgrade(path)

    assert result.exit_code == 0
    data = path.read_bytes()
    assert b"name: str = field(max_length=50)  # After.\r\n" in data
    assert data.replace(b"\r\n", b"").find(b"\n") == -1


@pytest.mark.parametrize("name", ["semicolon_import.py", "semicolon_import_last.py"])
def test_removed_import_keeps_a_statement_on_its_line(tmp_path, name):
    path = _case(tmp_path, name)

    result = _upgrade(path)

    assert result.exit_code == 0
    assert path.read_text().splitlines()[2] == "FLAG = 1"
    assert "count: int" in path.read_text()


def test_an_import_shadowed_by_an_application_class_is_not_a_field(tmp_path):
    path = _case(tmp_path, "shadowed_import.py", "probe.py")
    before = path.read_bytes()

    check = _upgrade("--check", path)
    result = _upgrade(path.parent)

    found, count = check.stdout.splitlines()
    assert f"{path.name}:1: OLD_FIELD_IMPORT" in found
    assert count == "1 old form(s) found"
    assert result.exit_code == 1
    assert path.read_bytes() == before
    assert "count: int" in (path.parent / "probe.py").read_text()


def test_a_function_local_shadow_is_not_a_protean_field(tmp_path):
    path = _case(tmp_path, "local_shadow.py", "probe.py")
    before = path.read_bytes()

    check = _upgrade("--check", path)
    result = _upgrade(path.parent)

    found, count = check.stdout.splitlines()
    assert f"{path.name}:1: OLD_FIELD_IMPORT" in found
    assert count == "1 old form(s) found"
    assert result.exit_code == 1
    assert path.read_bytes() == before
    assert "count: int" in (path.parent / "probe.py").read_text()


def test_standard_module_aliases_supply_annotation_names(tmp_path):
    path = _case(tmp_path, "module_aliases.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "born_on: dt.date" in text
    assert "price: money.Decimal" in text
    assert "values: list[t.Any]" in text
    assert "import datetime\n" not in text
    assert "import decimal\n" not in text
    assert "import typing\n" not in text


def test_explicit_factories_and_current_field_options_are_preserved(tmp_path):
    path = _case(tmp_path, "default_factory_and_options.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert (
        "count: int = field(greater_than=0, less_than=10, frozen=True, "
        "default_factory=make_count)"
    ) in text
    assert (
        'note: str = field(max_length=5, pattern="[a-z]+", init=False, default="x")'
    ) in text
    assert "optional: int | None = None" in text
    assert "defaulted: int = 0" in text


def test_annotated_literals_mutable_names_and_enum_members_are_sorted(tmp_path):
    path = _case(tmp_path, "literal_bindings.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "code: str = field(max_length=5, default=PREFIX)" in text
    assert "numbers: list[int] = field(default_factory=lambda: [1, 2])" in text
    assert "color: str = field(max_length=3, default=Color.RED)" in text
    assert "count: int | None = EMPTY" in text


def test_legacy_meta_indexes_leave_an_unbounded_string(tmp_path):
    path = _case(tmp_path, "meta_index.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert result.stdout.count("OLD_FIELD_FUNCTION") == 2
    assert "max_length" in result.stdout
    assert path.read_bytes() == before


def test_error_messages_require_an_enabled_check(tmp_path):
    path = _case(tmp_path, "error_check_values.py")

    result = _upgrade(path)

    assert result.exit_code == 1
    text = path.read_text()
    assert 'code = String(unique=False, error_messages={"unique": "Unique"})' in text
    assert (
        'note = String(description="Note", error_messages={"description": "Describe"})'
        in text
    )
    assert (
        'count: int = field(frozen=True, error_messages={"frozen": "Freeze"}, default=0)'
        in text
    )


def test_two_explicit_defaults_are_left(tmp_path):
    path = _case(tmp_path, "two_defaults.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert "default=" in result.stdout
    assert "default_factory=" in result.stdout
    assert path.read_bytes() == before


def test_a_member_of_another_enum_is_not_used_as_the_default(tmp_path):
    path = _case(tmp_path, "other_enum.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert path.read_bytes() == before


def test_parse_fallback_drops_behaviour_and_marks_old_forms_left(tmp_path):
    tree = _tree(tmp_path)
    result = next(item for item in scan(tree) if item.path.name == "models.py")
    assert any(form.behaviour for form in result.forms)

    result.rewritten = "def ("
    _check_compiles(result)

    assert not any(form.behaviour for form in result.forms)
    assert all(
        form.left for form in result.forms if form.finding.code == "OLD_FIELD_FUNCTION"
    )


def test_datetime_imports_and_constant_defaults_build(tmp_path):
    path = _case(tmp_path, "datetime_values.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "from datetime import date, datetime\n" in text
    assert "born: date\n" in text
    assert "earliest: datetime = datetime.min\n" in text
    assert "latest: datetime = datetime.max\n" in text
    runpy.run_path(str(path))


def test_standard_annotation_aliases_preserve_other_bindings(tmp_path, monkeypatch):
    path = _case(tmp_path, "annotation_collisions.py")

    result = _upgrade(path)

    assert result.exit_code == 1
    text = path.read_text()
    assert "from datetime import date, datetime as _protean_datetime\n" in text
    assert "from decimal import Decimal as _protean_decimal\n" in text
    assert "decimal: _protean_decimal\n" in text
    assert "datetime: _protean_datetime\n" in text
    assert "born: date\n" in text
    removed_fields.bind(monkeypatch)
    namespace = runpy.run_path(str(path))
    assert namespace["WINDOW"] == namespace["datetime"].timedelta(days=1)


def test_an_imported_date_shadowed_by_the_class_uses_the_module(tmp_path):
    path = _case(tmp_path, "date_class_collision.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "import datetime\n" in text
    assert "born: datetime.date\n" in text
    runpy.run_path(str(path))


@pytest.mark.parametrize(
    "statement",
    [
        "import field",
        "from fields import thing as field",
        "from fields import *",
        "for field in ():\n        pass",
        "with resource() as field:\n        pass",
        "(field := object())",
    ],
)
def test_class_binding_detection_covers_imports_loops_context_managers_and_walrus(
    statement,
):
    cls = ast.parse(f"class Order:\n    {statement}\n").body[0]

    assert isinstance(cls, ast.ClassDef)
    assert class_binds(cls, "field") is True


@pytest.mark.parametrize(
    "statement",
    [
        "def make():\n        field = object()",
        "class Nested:\n        field = object()",
    ],
)
def test_nested_scope_bindings_do_not_bind_the_class(statement):
    cls = ast.parse(f"class Order:\n    {statement}\n").body[0]

    assert isinstance(cls, ast.ClassDef)
    assert class_binds(cls, "field") is False


def test_a_class_field_named_field_blocks_only_calls_that_need_it(
    tmp_path, monkeypatch
):
    path = _case(tmp_path, "field_class_clash.py")

    result = _upgrade(path)

    assert result.exit_code == 1
    text = path.read_text()
    assert "field = String(max_length=5, required=True)" in text
    assert "name = String(max_length=6, required=True)" in text
    assert "active: bool\n" in text
    assert "from protean.fields import String\n" in text
    assert "from protean.fields import field\n" not in text
    removed_fields.bind(monkeypatch)
    runpy.run_path(str(path))


def test_an_existing_field_alias_is_reused(tmp_path):
    path = _case(tmp_path, "field_alias.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "from protean.fields import field as fld\n" in text
    assert "name: str = fld(max_length=5)\n" in text
    assert "field as fld, field" not in text


@pytest.mark.parametrize(
    "name", ["shadowed_field_name.py", "conditional_field_import.py"]
)
def test_shadowed_and_conditional_field_imports_are_not_reused(tmp_path, name):
    path = _case(tmp_path, name)
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert "OLD_FIELD_FUNCTION" in result.stdout
    assert path.read_bytes() == before


def test_the_field_function_imported_from_spec_is_not_a_clash(tmp_path):
    path = _case(tmp_path, "field_spec_import.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "from protean.fields.spec import field  # noqa: F401\n" in text
    assert "name: str = field(max_length=5)\n" in text
    assert "from protean.fields import field\n" not in text


def test_datetime_and_uuid_attributes_that_are_values_stay_values(tmp_path):
    path = _case(tmp_path, "constant_defaults.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "placed: dt.datetime = dt.datetime.min\n" in text
    assert "identifier: str = uuid.NAMESPACE_DNS\n" in text
    assert "direct_identifier: str = NAMESPACE_DNS\n" in text
    assert "default_factory=dt.datetime.min" not in text
    assert "default_factory=uuid.NAMESPACE_DNS" not in text
    assert "default_factory=NAMESPACE_DNS" not in text


@pytest.mark.parametrize(
    ("name", "line"),
    [
        ("mutable_default.py", 8),
        ("required_constant.py", 5),
        ("try_import.py", 8),
        ("if_import.py", 6),
    ],
)
def test_ambiguous_bindings_and_defaults_are_left(tmp_path, name, line):
    path = _case(tmp_path, name)
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert any("OLD_FIELD_FUNCTION" in text for text in _lines_at(result, line))
    assert path.read_bytes() == before


@pytest.mark.parametrize("mutation", ['TAGS[0] = "b"', "del TAGS[0]"])
def test_item_mutation_makes_a_named_mutable_default_ambiguous(tmp_path, mutation):
    path = _case(tmp_path, "mutable_default.py")
    path.write_text(path.read_text().replace('TAGS.append("b")', mutation))
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert any("OLD_FIELD_FUNCTION" in text for text in _lines_at(result, 8))
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    ("name", "line"),
    [
        ("unknown_rebound_import.py", 9),
        ("unknown_alias_mutation.py", 9),
        ("unknown_sort_mutation.py", 8),
        ("unknown_helper_mutation.py", 12),
        ("unknown_class_shadow.py", 9),
        ("unknown_rebound_literal.py", 12),
        ("unknown_conditional_literal.py", 8),
        ("unknown_redefined_function.py", 11),
        ("unknown_global_literal.py", 12),
        ("unknown_class_enum_shadow.py", 16),
        ("unknown_rebound_enum.py", 18),
        ("unknown_enum_base.py", 13),
        ("unknown_rebound_indexes.py", 8),
        ("unknown_mutated_indexes.py", 9),
    ],
)
def test_a_default_name_with_an_unknown_binding_is_left(tmp_path, name, line):
    """A rebound, conditional, shadowed or shared name has no known value."""
    path = _case(tmp_path, name)
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1, result.stdout
    assert any("OLD_FIELD_FUNCTION" in text for text in _lines_at(result, line))
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        (6, "repeats an argument"),
        (7, "does not declare `colour`"),
        (8, "too many positional arguments"),
        (9, "outside a class field statement"),
        (10, "outside a class field statement"),
        (12, "no form for a list of this field"),
    ],
)
def test_calls_the_pass_cannot_bind_are_left(tmp_path, line, reason):
    path = _case(tmp_path, "call_edges.py")
    before = path.read_bytes()

    result = _upgrade("--check", path)

    assert result.exit_code == 1
    assert any(reason in text for text in _lines_at(result, line)), result.stdout
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    ("line", "missing"),
    [(8, "scale"), (9, "precision"), (10, "scale"), (11, "scale"), (14, "scale")],
    ids=["precision-only", "scale-only", "positional", "scale-none", "named-none"],
)
def test_a_decimal_with_one_digit_count_is_left(tmp_path, line, missing):
    path = _case(tmp_path, "decimal_digits.py")
    before = path.read_text().splitlines()[line - 1]

    result = _upgrade(path)

    assert result.exit_code == 1
    (report,) = _lines_at(result, line)
    assert "OLD_FIELD_FUNCTION Left unchanged" in report
    assert f"this call has no `{missing}`. Add `{missing}=`" in report
    assert before in path.read_text().splitlines()


def test_a_decimal_with_both_digit_counts_or_neither_is_rewritten(tmp_path):
    path = _case(tmp_path, "decimal_digits.py")

    _upgrade(path)

    text = path.read_text()
    assert "    total: decimal.Decimal = field(precision=19, scale=0)\n" in text
    assert "    rate: decimal.Decimal\n" in text


def test_a_module_alias_of_protean_fields_is_rewritten(tmp_path):
    path = _case(tmp_path, "call_edges.py")

    result = _upgrade(path)

    assert result.exit_code == 1
    assert "    code: str = field(max_length=5)\n" in path.read_text()


def test_annotated_imported_and_meta_indexes_leave_unbounded_strings(tmp_path):
    path = _case(tmp_path, "index_edges.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    for line in (10, 14, 18):
        assert any("max_length" in text for text in _lines_at(result, line))
    assert path.read_bytes() == before


def test_an_unknown_path_in_a_factory_module_is_left(tmp_path):
    path = _case(tmp_path, "binding_kinds.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert any("default_factory=" in text for text in _lines_at(result, 20))
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    ("name", "annotation", "import_line"),
    [
        ("any_taken.py", "typing.Any", "import typing\n"),
        (
            "any_alias.py",
            "_protean_any_",
            "from typing import Any as _protean_any_\n",
        ),
    ],
)
def test_a_taken_any_name_gets_a_free_spelling(tmp_path, name, annotation, import_line):
    path = _case(tmp_path, name)

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert f"    meta: dict[str, {annotation}] | list[{annotation}]\n" in text
    assert import_line in text


def test_a_star_import_supplies_the_field_and_factory_names(tmp_path):
    path = _case(tmp_path, "star_import.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "from protean.fields import *\n" in text
    assert "name: str = field(max_length=5)\n" in text
    assert "from protean.fields import field\n" not in text


def test_named_and_dynamic_indexes_leave_unbounded_strings(tmp_path):
    path = _case(tmp_path, "named_indexes.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    assert result.stdout.count("OLD_FIELD_FUNCTION") == 2
    assert result.stdout.count("max_length") == 2
    assert path.read_bytes() == before


def test_an_enum_member_declared_with_auto_is_a_readable_default(tmp_path):
    path = _case(tmp_path, "enum_auto.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert "state: Local = Local.A\n" in path.read_text()


def test_a_relative_module_import_resolves_an_enum(tmp_path):
    root = tmp_path / "project"
    package = root / "shop"
    package.mkdir(parents=True)
    (root / "pyproject.toml").touch()
    (package / "__init__.py").touch()
    path = package / "models.py"
    shutil.copy(LEFT / "relative_enum.py", path)
    shutil.copy(LEFT / "relative_enums.py", package / "enums.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert "color: enums.Color = enums.Color.RED\n" in path.read_text()


def test_an_exported_field_function_import_is_kept(tmp_path):
    path = _case(tmp_path, "exported_field.py")

    result = _upgrade(path)

    assert result.exit_code == 1, result.stdout
    (listed,) = _lines_at(result, 1)
    assert "OLD_FIELD_IMPORT Left unchanged: this import raises `ImportError`" in listed
    text = path.read_text()
    assert '__all__ = ["String"]' in text
    assert "from protean.fields import String, field\n" in text


def test_import_retention_includes_rewritten_statement_references(
    tmp_path, monkeypatch
):
    path = _case(tmp_path, "field_name_in_options.py")

    result = _upgrade(path)

    assert result.exit_code == 1, result.stdout
    (listed,) = _lines_at(result, 1)
    assert "OLD_FIELD_IMPORT Left unchanged: this import raises `ImportError`" in listed
    text = path.read_text()
    assert "from protean.fields import String, field\n" in text
    assert "description=String.__name__" in text
    removed_fields.bind(monkeypatch)
    runpy.run_path(str(path))


def test_import_retention_considers_every_alias_of_a_field_name(tmp_path, monkeypatch):
    path = _case(tmp_path, "field_name_aliases.py")

    result = _upgrade(path)

    assert result.exit_code == 1
    text = path.read_text()
    assert "from protean.fields import String, String as S, field" in text
    assert "Email = S(max_length=254)" in text
    assert "name: str = field(max_length=5)" in text
    removed_fields.bind(monkeypatch)
    runpy.run_path(str(path))


def test_two_field_calls_in_one_statement_are_both_left(tmp_path):
    path = _case(tmp_path, "duplicate_calls.py")
    before = path.read_bytes()

    result = _upgrade(path)

    assert result.exit_code == 1
    lines = [line for line in _lines_at(result, 5) if "OLD_FIELD_FUNCTION" in line]
    assert len(lines) == 2
    assert all("more than one field call" in line for line in lines)
    assert path.read_bytes() == before


def test_dict_float_and_bool_items_and_a_left_status_item(tmp_path):
    path = _case(tmp_path, "item_types.py")

    result = _upgrade(path)

    assert result.exit_code == 1
    text = path.read_text()
    assert "objects: list[dict[str, Any]]\n" in text
    assert "ratios: list[float]\n" in text
    assert "flags: list[bool]\n" in text
    assert "states = List(content_type=Status(Color), required=True)" in text
    assert any("OLD_FIELD_FUNCTION" in line for line in _lines_at(result, 14))


def test_a_str_factory_gets_the_same_empty_floor_as_an_empty_default(tmp_path):
    path = _case(tmp_path, "default_str.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    assert "name: str = field(min_length=0, default_factory=str)\n" in path.read_text()
    assert "FIELD_REFUSES_EMPTY" not in result.stdout


def test_named_and_factory_empty_defaults_get_the_empty_floor(tmp_path):
    path = _case(tmp_path, "empty_default_names.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "note: str = field(max_length=50, min_length=0, default=EMPTY)" in text
    assert "memo: str = field(max_length=50, min_length=0, default_factory=str)" in text
    assert "FIELD_REFUSES_EMPTY" not in result.stdout
    runpy.run_path(str(path))


def test_a_class_shadow_is_not_a_protean_field(tmp_path):
    path = _case(tmp_path, "class_shadowed_field.py")
    before = path.read_bytes()

    check = _upgrade("--check", path)
    result = _upgrade(path)

    found, count = check.stdout.splitlines()
    assert f"{path.name}:2: OLD_FIELD_IMPORT" in found
    assert count == "1 old form(s) found"
    assert result.exit_code == 1
    assert path.read_bytes() == before


def test_conditional_and_shadowed_imports_are_not_reused(tmp_path):
    path = _case(tmp_path, "type_checking_date.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert text.startswith("import datetime\nimport decimal\n")
    assert "born: datetime.date\n" in text
    assert "salary: decimal.Decimal\n" in text
    runpy.run_path(str(path))


def test_statements_that_need_a_rebound_builtin_are_left(tmp_path):
    path = _case(tmp_path, "shadowed_builtin.py")

    result = _upgrade(path)

    assert result.exit_code == 1
    text = path.read_text()
    assert "    str: int = 1\n" in text
    assert "    name = String(max_length=10)\n" in text
    assert "    tags = List(content_type=Integer)\n" in text
    assert any("rebinds `str`" in line for line in _lines_at(result, 7))
    assert any("rebinds `list`" in line for line in _lines_at(result, 8))


def test_an_aliased_module_import_does_not_supply_the_module_name(tmp_path):
    path = _case(tmp_path, "aliased_module_shadowed.py")

    result = _upgrade(path)

    assert result.exit_code == 0, result.stdout
    text = path.read_text()
    assert "\nimport datetime\n" in text
    assert "born: datetime.date\n" in text
    runpy.run_path(str(path))
