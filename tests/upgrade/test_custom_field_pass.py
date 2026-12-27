"""``protean upgrade`` rewrites ``Custom`` fields as ``field(converter=..., serializer=...)``."""

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from textwrap import indent

import pytest

from protean.upgrade_rewrite.findings import TITLES
from tests.support.upgrade_roles import STRING, upgrade

TREES = Path(__file__).parents[1] / "support" / "upgrade_trees"
OLD = TREES / "custom_old"
EXPECTED = TREES / "custom_expected"
SCRIPTS = TREES / "scripts"
CASES = TREES / "custom_cases"

PARSE = "validators=[PlainValidator(parse_color)]"
DUMP = "serializers=[PlainSerializer(dump_color)]"
CUSTOM_CODES = {
    "CUSTOM_OPTION_MISSING",
    "SERIALIZER_RETURN_UNANNOTATED",
    "CONVERTER_ON_LEGAL_TYPE",
    "SERIALIZER_FORM_CHANGED",
    "CUSTOM_VALUE_OBJECT_EMBEDDED",
}


@dataclass
class Result:
    """The text of one module before and after the rewrite, and what the command printed."""

    path: Path
    before: str
    after: str
    checked: list[dict[str, str]]
    output: str
    exit_code: int

    def number(self, line: str) -> int:
        """Return the number of the one source line that starts with ``line``."""
        found = [
            number
            for number, text in enumerate(self.before.splitlines(), 1)
            if text.strip().startswith(line)
        ]
        assert len(found) == 1, (line, found)
        return found[0]

    def listed(self, line: str) -> dict[str, str]:
        """Return the fix by code that the write run printed for ``line``."""
        prefix = f"{self.path.name}:{self.number(line)}: "
        found = [
            tuple(text.split(prefix, 1)[1].split(" ", 1))
            for text in self.output.splitlines()
            if prefix in text
        ]
        codes = dict(found)
        assert len(codes) == len(found), found
        return codes

    def has(self, line: str) -> bool:
        """Return whether a line of the rewritten module reads ``line``."""
        return line in [text.strip() for text in self.after.splitlines()]

    def reason(self, line: str) -> str:
        """Return why the statement at ``line`` stays, which must be its only finding."""
        found = self.listed(line)
        assert set(found) == {"OLD_FIELD_FUNCTION"}
        assert self.exit_code == 1
        reason = found["OLD_FIELD_FUNCTION"]
        assert reason.startswith("Left unchanged: ")
        return reason


def _case(tmp_path: Path, name: str, **slots: str) -> Result:
    """Rewrite a case module whose ``slot = "<name>"`` lines hold ``slots``, or ``pass``."""

    def fill(match: re.Match[str]) -> str:
        return indent(slots.pop(match[2], "pass"), match[1]) + "\n"

    text = (CASES / name).read_text()
    text = re.sub(r'^( *)slot = "(\w+)"\n', fill, text, flags=re.MULTILINE)
    assert not slots
    path = tmp_path / "shop.py"
    path.write_text(text)
    (tmp_path / "pyproject.toml").touch()
    (tmp_path / "domain.toml").write_text(STRING)
    checked = json.loads(upgrade("--check", path, "--format", "json").stdout)
    assert path.read_text() == text
    done = upgrade(path)
    return Result(path, text, path.read_text(), checked, done.stdout, done.exit_code)


def _field(tmp_path: Path, statement: str, slot: str = "field") -> Result:
    return _case(tmp_path, "field.py", **{slot: statement})


def _run(*arguments: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *(str(each) for each in arguments)],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        check=False,
    )


def _modules(tree: Path) -> dict[str, str]:
    return {
        str(path.relative_to(tree)): path.read_text() for path in tree.rglob("*.py")
    }


class TestTree:
    @pytest.fixture
    def tree(self, tmp_path):
        root = tmp_path / "tree"
        shutil.copytree(OLD, root)
        (root / "pyproject.toml").touch()
        return root

    def test_the_rewrite_gives_the_expected_tree(self, tree):
        result = upgrade(tree)

        assert result.exit_code == 0, result.stdout
        assert "shop/products.py" in _modules(tree)
        assert _modules(tree) == _modules(EXPECTED)

    def test_the_run_prints_each_changed_behaviour_and_nothing_else(self, tree):
        before = (tree / "shop" / "products.py").read_text().splitlines()

        result = upgrade(tree)

        printed = re.findall(r"products\.py:(\d+): (\w+)", result.stdout)
        assert [(before[int(n) - 1].split()[0].strip(":"), c) for n, c in printed] == [
            ("brand", "SERIALIZER_FORM_CHANGED"),
            ("trim", "SERIALIZER_FORM_CHANGED"),
            ("lining", "SERIALIZER_FORM_CHANGED"),
            ("label", "FIELD_REFUSES_EMPTY"),
            ("origin", "CUSTOM_VALUE_OBJECT_EMBEDDED"),
        ]

    def test_a_second_run_finds_and_changes_nothing(self, tree):
        upgrade(tree)

        check = upgrade("--check", tree)
        again = upgrade(tree)

        assert check.exit_code == 0
        assert "No old forms found." in check.stdout
        assert again.exit_code == 0
        assert _modules(tree) == _modules(EXPECTED)

    def test_the_rewritten_aggregate_converts_and_serializes(self, tree):
        upgrade(tree)

        old, new = (_run(SCRIPTS / "build_product.py", each) for each in (OLD, tree))

        assert new.returncode == 0, new.stderr
        assert json.loads(new.stdout.splitlines()[-1]) == {
            "brand": "Color",
            "values": {
                "brand": "#ff0000",
                "origin": {"city": "Rome"},
                "status": "draft",
            },
        }
        assert old.returncode == 0, old.stderr
        assert json.loads(old.stdout.splitlines()[-1])["values"] == {
            "brand": {"hex": "#ff0000"},
            "origin": {"city": "Rome"},
            "status": "draft",
        }


class TestConverterAndSerializer:
    @pytest.mark.parametrize(
        "statement",
        [
            f"brand: Custom(Color, {PARSE}, {DUMP}, required=True)",
            f"brand = Custom(Color, {PARSE}, {DUMP}, required=True)",
            f"brand: Color = Custom(Color, {PARSE}, {DUMP}, required=True)",
            f"brand: Custom(python_type=Color, {PARSE}, {DUMP}, required=True)",
        ],
    )
    def test_each_declaration_form_gives_one_statement(self, tmp_path, statement):
        result = _field(tmp_path, statement)

        assert result.exit_code == 0
        assert result.has(
            "brand: Color = field(converter=parse_color, serializer=dump_color)"
        )
        found = result.listed("brand")
        assert set(found) == {"SERIALIZER_FORM_CHANGED"}
        assert "`serializer=`" in found["SERIALIZER_FORM_CHANGED"]
        assert "`to_dict()`" in found["SERIALIZER_FORM_CHANGED"]
        assert "keep the old form" in found["SERIALIZER_FORM_CHANGED"]

    def test_pydantic_names_can_be_read_from_the_module(self, tmp_path):
        result = _field(
            tmp_path,
            "x = Custom(Color, validators=[pydantic.PlainValidator(parse_color)], serializers=[pydantic.PlainSerializer(dump_color)], required=True)",
        )

        assert result.has(
            "x: Color = field(converter=parse_color, serializer=dump_color)"
        )

    def test_check_lists_the_old_form_and_the_behaviour(self, tmp_path):
        result = _field(tmp_path, f"brand = Custom(Color, {PARSE}, {DUMP})")

        at = f":{result.number('brand')}"
        listed = {
            entry["code"]: entry["title"]
            for entry in result.checked
            if entry["element"].endswith(at)
        }
        assert listed == {
            "OLD_FIELD_FUNCTION": "Field declared with a legacy field function",
            "SERIALIZER_FORM_CHANGED": "Stored value now comes from the serializer",
        }

    def test_the_codes_have_the_published_titles(self):
        assert {code: TITLES[code] for code in CUSTOM_CODES} == {
            "CUSTOM_OPTION_MISSING": "Custom type lacks a converter or a serializer",
            "SERIALIZER_RETURN_UNANNOTATED": "Serializer has no return annotation",
            "CONVERTER_ON_LEGAL_TYPE": (
                "Converter or serializer on a type that needs neither"
            ),
            "SERIALIZER_FORM_CHANGED": "Stored value now comes from the serializer",
            "CUSTOM_VALUE_OBJECT_EMBEDDED": "Value object field now stored embedded",
        }

    @pytest.mark.parametrize(
        ("statement", "new", "missing", "present"),
        [
            (
                f"at: Custom(Color, {PARSE})",
                "at: Color | None = field(converter=parse_color, default=None)",
                ["`serializer`", "`to_dict()`"],
                "`converter`",
            ),
            (
                f"at = Custom(Color, {DUMP}, validators=())",
                "at: Color | None = field(serializer=dump_color, default=None)",
                ["`converter`"],
                "`to_dict()`",
            ),
            (
                "at = Custom(Color, required=True)",
                "at: Color",
                ["`converter` and `serializer`", "`to_dict()`"],
                None,
            ),
        ],
    )
    def test_a_missing_function_is_named(
        self, tmp_path, statement, new, missing, present
    ):
        result = _field(tmp_path, statement)

        assert result.exit_code == 0
        assert result.has(new)
        fix = result.listed("at")["CUSTOM_OPTION_MISSING"]
        assert all(text in fix for text in missing), fix
        assert present is None or present not in fix
        assert "does not show the class" not in fix

    def test_a_class_that_the_source_does_not_resolve_is_a_custom_type(self, tmp_path):
        result = _field(tmp_path, "at = Custom(d.Nowhere)")

        assert result.has("at: d.Nowhere | None = None")
        found = result.listed("at")
        assert set(found) == {"CUSTOM_OPTION_MISSING"}
        fix = found["CUSTOM_OPTION_MISSING"]
        assert "The source does not show the class `d.Nowhere`" in fix
        assert "takes neither option, so remove any that this statement has" in fix

    @pytest.mark.parametrize(
        ("serializer", "named"),
        [
            (
                "PlainSerializer(lambda color: color.hex, return_type=str)",
                "the return annotation `str`",
            ),
            (
                "PlainSerializer(lambda color: color.hex)",
                "a return annotation that names the stored type",
            ),
        ],
    )
    def test_a_lambda_serializer_needs_an_annotation(self, tmp_path, serializer, named):
        result = _field(
            tmp_path, f"at = Custom(Color, {PARSE}, serializers=[{serializer}])"
        )

        assert result.has(
            "at: Color | None = field(converter=parse_color, serializer=lambda color: color.hex, default=None)"
        )
        found = result.listed("at")
        assert set(found) == {
            "SERIALIZER_FORM_CHANGED",
            "SERIALIZER_RETURN_UNANNOTATED",
        }
        assert named in found["SERIALIZER_RETURN_UNANNOTATED"]

    def test_a_lambda_over_two_lines_still_parses(self, tmp_path):
        lines = "at = Custom(\n    Color,\n    validators=[PlainValidator(lambda v:\n        parse_color(v))],\n)"

        result = _field(tmp_path, lines)

        assert result.exit_code == 0
        assert result.has("at: Color | None = field(converter=lambda v:")
        assert result.has("parse_color(v), default=None)")

    @pytest.mark.parametrize(
        ("statement", "message"),
        [
            (f"at: Custom(Color, {PARSE})", "serializer"),
            (
                "at: int = Custom(int, validators=[PlainValidator(lambda v: int(v))], min_value=1)",
                "validators=",
            ),
            (
                f"at = Custom(Color, {PARSE}, serializers=[PlainSerializer(lambda c: c.hex)])",
                "return annotation",
            ),
        ],
    )
    def test_a_reported_class_raises_at_creation(self, tmp_path, statement, message):
        result = _field(tmp_path, statement)

        done = _run(result.path)

        assert result.exit_code == 0
        assert done.returncode == 1
        error = done.stderr.strip().splitlines()[-1]
        assert "IncorrectUsageError" in error
        assert "Field `at` of `Order`" in error
        assert message in error


class TestTypesThatNeedNoFunction:
    @pytest.mark.parametrize(
        ("statement", "new"),
        [
            (
                "x: Custom(Decimal, precision=5, scale=2)",
                "x: Decimal | None = field(precision=5, scale=2, default=None)",
            ),
            (
                "x: Custom(decimal.Decimal, precision=5, scale=2)",
                "x: decimal.Decimal | None = field(precision=5, scale=2, default=None)",
            ),
            ("x = Custom(str)", "x: str | None = None"),
            ("x = Custom(bytes)", "x: bytes | None = None"),
            ("x = Custom(dt.time)", "x: dt.time | None = None"),
            ("x = Custom(Status)", "x: Status | None = None"),
            ("x = Custom(Status, default=None)", "x: Status | None = None"),
            ("x = Custom(Status, default='live')", "x: Status = Status.LIVE"),
            (
                "x = Custom(dt.datetime, auto_now_add=True)",
                'x: dt.datetime = timestamp(on="create")',
            ),
            (
                "class Tone(Enum):\n    WARM = 'warm'\nx = Custom(Tone, default='warm')",
                "x: Tone = Tone.WARM",
            ),
        ],
    )
    def test_a_plain_type_gives_no_finding(self, tmp_path, statement, new):
        result = _field(tmp_path, statement)

        assert result.exit_code == 0
        assert result.has(new), result.after
        assert result.listed("x") == {}

    def test_a_function_of_the_test_module_can_import_the_type(self, tmp_path):
        result = _case(tmp_path, "local_import.py")

        assert result.has("x: Decimal | None = None")
        assert result.listed("x") == {}

    def test_the_decimal_field_is_not_the_decimal_type(self, tmp_path):
        result = _case(tmp_path, "decimal_field.py")

        assert result.has("x: Decimal | None = None")
        assert set(result.listed("x")) == {"CUSTOM_OPTION_MISSING"}

    @pytest.mark.parametrize(
        ("statement", "new"),
        [
            (
                "x: int = Custom(int, validators=[PlainValidator(lambda v: int(v))], min_value=1)",
                "x: int | None = field(converter=lambda v: int(v), min_value=1, default=None)",
            ),
            (
                "x = Custom(Status, validators=[PlainValidator(parse_status)])",
                "x: Status | None = field(converter=parse_status, default=None)",
            ),
        ],
    )
    def test_a_converter_on_a_plain_type_is_listed(self, tmp_path, statement, new):
        result = _field(tmp_path, statement)

        assert result.exit_code == 0
        assert result.has(new)
        found = result.listed("x")
        assert set(found) == {"CONVERTER_ON_LEGAL_TYPE"}
        assert "`validators=[...]`" in found["CONVERTER_ON_LEGAL_TYPE"]

    def test_a_serializer_on_a_plain_type_was_never_called(self, tmp_path):
        result = _field(tmp_path, "x = Custom(int, serializers=[PlainSerializer(str)])")

        found = result.listed("x")
        assert set(found) == {"CONVERTER_ON_LEGAL_TYPE", "SERIALIZER_FORM_CHANGED"}
        assert "never called the serializer" in found["SERIALIZER_FORM_CHANGED"]


class TestValueObjects:
    STATEMENT = 'marked = Custom(Addr, deprecated={"since": "0.18"})'
    NEW = 'marked: Addr | None = field(deprecated={"since": "0.18"}, default=None)'

    def test_an_aggregate_reports_the_new_columns(self, tmp_path):
        result = _field(tmp_path, self.STATEMENT)

        assert result.exit_code == 0
        assert result.has(self.NEW)
        found = result.listed("marked")
        assert set(found) == {"CUSTOM_VALUE_OBJECT_EMBEDDED"}
        fix = found["CUSTOM_VALUE_OBJECT_EMBEDDED"]
        assert "stored shape changes" in fix
        assert (
            "Protean 0.18 stored `Addr` in one column, which holds a pickled dictionary"
            in fix
        )

    @pytest.mark.parametrize("slot", ["command", "event", "query"])
    def test_a_message_gives_no_finding(self, tmp_path, slot):
        result = _field(tmp_path, self.STATEMENT, slot)

        assert result.exit_code == 0
        assert result.has(self.NEW)
        assert result.listed("marked") == {}

    def test_a_converter_is_listed_too(self, tmp_path):
        result = _field(tmp_path, "x = Custom(Addr, validators=[PlainValidator(Addr)])")

        assert result.has("x: Addr | None = field(converter=Addr, default=None)")
        assert set(result.listed("x")) == {
            "CONVERTER_ON_LEGAL_TYPE",
            "CUSTOM_VALUE_OBJECT_EMBEDDED",
        }


class TestLeftUnchanged:
    @pytest.mark.parametrize(
        ("arguments", "named"),
        [
            (f"Color, {PARSE[:-1]}, AfterValidator(print)]", "`AfterValidator`"),
            ("Color, validators=[BeforeValidator(print)]", "`BeforeValidator`"),
            ("Color, validators=[WrapValidator(print)]", "`WrapValidator`"),
            ("Color, serializers=[WrapSerializer(print)]", "`WrapSerializer`"),
            (
                "Color, validators=[PlainSerializer(dump_color)]",
                "`PlainSerializer` in `validators`",
            ),
            (
                "Color, serializers=[PlainValidator(parse_color)]",
                "`PlainValidator` in `serializers`",
            ),
            (
                f"Color, {PARSE[:-1]}, PlainValidator(parse_color)]",
                "a second `PlainValidator`",
            ),
            (
                f"Color, {DUMP[:-1]}, PlainSerializer(dump_color)]",
                "a second `PlainSerializer`",
            ),
            (
                "Color, serializers=[PlainSerializer(dump_color, when_used='json')]",
                "`when_used`",
            ),
            ("Color, validators=[PlainValidator(func=parse_color)]", "`func`"),
            ("Color, validators=[PlainValidator(**{})]", "`**`"),
            ("Color, validators=[PlainValidator()]", "one function by position"),
            ("Color, validators=[parse_color]", "`parse_color` in `validators`"),
            ("Color, validators=[*VALIDATORS]", "with `*`"),
            ("Color, validators=VALIDATORS", "`validators` is not a list"),
            ("Color, **{}", "`**`"),
            ("*[Color]", "`*`"),
            ("", "names no type"),
            ("list", "`x: list[T]`"),
            ("dict, required=True", "`x: dict[str, T]`"),
            ("set", "`x: set[T]`"),
            ("list[str]", "`x: list[str]`"),
            ("dict[str, int], required=True", "`x: dict[str, int]`"),
            ("int | None", "`x: int | None`"),
            ("LineItem", "child entity stored in a table of its own"),
            ("Shop", "`Shop` is an aggregate"),
            ("Color, max_length=3", "no `max_length` on `Color`"),
            ("Color, transitions={}", "no `transitions` on `Color`"),
            ("Status, max_length=3", "no `max_length` on `Status`"),
            ("bool, min_value=1", "no `min_value` on `bool`"),
            ("Addr, frozen=True", "no `frozen` on `Addr`"),
            ("Color, choices=[1]", "takes no `choices`"),
            ("Status, default=make()", "cannot sort this default"),
            ("Color, identifier=True", "holds `Color`"),
            ("str, identifier=True", "max_length=..."),
            ("int, auto_now=True", "`int` holds no time"),
            (
                "dt.datetime, auto_now=True, validators=[PlainValidator(print)]",
                "`timestamp()` takes no converter",
            ),
        ],
    )
    def test_the_reason_names_what_stops_the_rewrite(self, tmp_path, arguments, named):
        statement = f"x = Custom({arguments})"

        result = _field(tmp_path, statement)

        assert named in result.reason("x = ")
        assert result.has(statement)

    def test_a_type_with_the_name_of_a_field_stays(self, tmp_path):
        result = _field(tmp_path, "x = Custom(Color)\nColor = String(max_length=5)")

        assert "also binds `Color`" in result.reason("x = ")
        assert result.has("x = Custom(Color)")

    def test_a_custom_list_item_is_listed_at_the_list(self, tmp_path):
        result = _field(tmp_path, "x = List(content_type=Custom(int))")

        assert "no form for a list of this field" in result.reason("x = ")
        assert result.has("x = List(content_type=Custom(int))")

    def test_a_comment_in_the_call_gives_the_statement_to_write(self, tmp_path):
        statement = f"x = Custom(\n    Color,  # the brand\n    {PARSE},\n)"

        result = _field(tmp_path, statement)

        reason = result.reason("x = ")
        assert (
            "`x: Color | None = field(converter=parse_color, default=None)`" in reason
        )
        assert "lose the comment" in reason
        assert indent(statement, "    ") in result.after

    def test_a_blocked_argument_comes_before_a_comment(self, tmp_path):
        statement = "x = Custom(\n    Color,  # the brand\n    validators=[AfterValidator(print)],\n)"

        result = _field(tmp_path, statement)

        assert "`AfterValidator`" in result.reason("x = ")

    def test_a_hash_in_a_string_is_no_comment(self, tmp_path):
        result = _field(tmp_path, 'x = Custom(str, default="#fff")  # after the call')

        assert result.has('x: str = "#fff"  # after the call')

    def test_each_call_outside_a_field_is_listed_at_its_own_line(self, tmp_path):
        result = _case(tmp_path, "outside.py")

        assert result.after == result.before
        assert result.exit_code == 1
        lines = (
            "return Custom(",
            "lambda: Custom(Decimal)",
            "lambda: Custom(Point)",
            "[lambda: Custom(int)]",
        )
        for line in lines:
            assert "outside a class field statement" in result.reason(line)
        details = [
            entry["detail"]
            for entry in result.checked
            if entry["element"].endswith(f":{result.number('[lambda')}")
        ]
        assert details == ["Custom(int)"]


class TestImports:
    def test_unused_names_are_removed(self, tmp_path):
        result = _case(tmp_path, "imports.py")

        assert result.exit_code == 0
        assert result.has("from pydantic import AfterValidator, WrapValidator")
        assert result.has("from protean.fields import field")

    def test_a_site_that_stays_keeps_its_imports(self, tmp_path):
        statement = f"other = Custom(Color, {PARSE[:-1]}, AfterValidator(print)])"

        result = _case(tmp_path, "imports.py", field=statement)

        assert "`AfterValidator`" in result.reason("other")
        assert result.has(
            "from pydantic import AfterValidator, PlainValidator, WrapValidator"
        )
        assert result.has("from protean.fields import Custom, field")

    def test_an_exported_name_stays(self, tmp_path):
        result = _case(tmp_path, "imports.py", module='__all__ = ["PlainSerializer"]')

        assert result.has(
            "from pydantic import AfterValidator, PlainSerializer, WrapValidator"
        )

    def test_an_import_that_no_rewritten_field_used_stays(self, tmp_path):
        result = _field(tmp_path, f"x = Custom(Color, {PARSE})")

        # The case module also uses ``PlainValidator`` in ``VALIDATORS``.
        assert result.has("PlainSerializer,")
        assert result.has("PlainValidator,")

    def test_a_module_that_raises_at_import_is_rewritten(self, tmp_path):
        result = _case(tmp_path, "import_error.py")

        assert result.exit_code == 0
        assert result.has("count: int")
        assert "RuntimeError" in _run(result.path).stderr


class TestLinksOfAChild:
    @pytest.mark.parametrize(
        ("statement", "lost"),
        [
            ("order_id: str = Custom(str)", ""),
            ("order_id = Custom(str, unique=True)", " The rewrite drops `unique`,"),
        ],
    )
    def test_a_plain_type_is_deleted_as_the_link(self, tmp_path, statement, lost):
        result = _case(tmp_path, "link.py", link=statement)

        assert result.exit_code == 0
        assert "order_id" not in result.after
        assert result.has('items: list["Item"] = field(default_factory=list)')
        at = f":{result.number('order_id')}"
        fixes = [e["remediation"] for e in result.checked if e["element"].endswith(at)]
        assert len(fixes) == 1
        assert fixes[0].startswith("Delete this line.")
        assert "python_type" not in fixes[0]
        assert ("The rewrite drops" in fixes[0]) == bool(lost)
        assert lost in fixes[0]

    def test_a_project_class_is_no_link(self, tmp_path):
        result = _case(tmp_path, "link.py", link="order_id = Custom(Color)")

        assert "declares a field of that name" in result.reason("order_id")
        assert result.has("order_id = Custom(Color)")
        assert result.has('items = HasMany("Item")')
