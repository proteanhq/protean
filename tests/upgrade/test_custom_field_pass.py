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

from protean import Aggregate, Domain
from protean.exceptions import ValidationError
from protean.fields import field
from protean.upgrade_rewrite.findings import TITLES
from tests.support.upgrade_roles import STRING, upgrade

TREES = Path(__file__).parents[1] / "support" / "upgrade_trees"
OLD = TREES / "custom_old"
EXPECTED = TREES / "custom_expected"
SCRIPTS = TREES / "scripts"
CASES = TREES / "custom_cases"

PARSE = "validators=[PlainValidator(parse_color)]"
DUMP = "serializers=[PlainSerializer(dump_color)]"
# The statement that the pass writes for ``at`` with a serializer named ``dump``.
NAMED = "at: Color | None = field(converter=parse_color, serializer=dump, default=None)"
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


def _named(tmp_path: Path, declared: str, passed: str = "dump") -> Result:
    """Rewrite a field whose ``PlainSerializer`` takes ``passed``, in a module that holds ``declared``."""
    statement = f"at = Custom(Color, {PARSE}, serializers=[PlainSerializer({passed})])"
    return _case(tmp_path, "field.py", module=declared, field=statement)


def _aggregate(annotation: str, value: str) -> type[Aggregate]:
    """Return an aggregate whose field ``at`` has the advised annotation and value."""
    namespace = {
        "__module__": __name__,
        "__annotations__": {"at": eval(annotation)},
        "at": eval(value, {"field": field}),
    }
    return type(f"Shop{len(annotation)}", (Aggregate,), namespace)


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

        new = _run(SCRIPTS / "build_product.py", tree)

        assert new.returncode == 0, new.stderr
        assert json.loads(new.stdout.splitlines()[-1]) == {
            "brand": "Color",
            "values": {
                "brand": "#ff0000",
                "origin": {"city": "Rome"},
                "status": "draft",
            },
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

    @pytest.mark.parametrize(
        ("type_", "advice"),
        [
            (
                "list[str]",
                "`list[str]` is not the name of a class. Write `at: list[str]` by hand",
            ),
            (
                'typing.Literal["a", 1]',
                "Its values are not all `str` or all `int`, so `choices` cannot",
            ),
            (
                "typing.Literal[None]",
                "Its values are not all `str` or all `int`, so `choices` cannot",
            ),
            (
                "typing.Literal[Status.LIVE]",
                "Its values are not all `str` or all `int`, so `choices` cannot",
            ),
            (
                'list[typing.Literal["a"]]',
                "with the type of the values in place of the `Literal`",
            ),
            (
                'typing.Annotated[typing.Literal["a"], "note"]',
                "with the type of the values in place of the `Literal`",
            ),
        ],
    )
    def test_a_type_that_is_no_class_name_says_what_to_write(
        self, tmp_path, type_, advice
    ):
        result = _field(tmp_path, f"at = Custom({type_})")

        assert result.has(f"at = Custom({type_})")
        assert advice in result.reason("at")

    @pytest.mark.parametrize(
        ("type_", "good", "bad"),
        [
            ('typing.Literal["a", "b"]', "b", "c"),
            ('typing_extensions.Literal["a"]', "a", "b"),
            ("typing.Literal[-1, 2]", -1, 3),
            ('typing.Literal["a", None]', "a", "b"),
            ('typing.Literal["a"] | None', "a", "b"),
            ('None | typing.Literal["a"]', "a", "b"),
            ('typing.Optional[typing.Literal["a"]]', "a", "b"),
            ("Channel", "web", "shop"),
            ("ChannelAgain", "web", "shop"),
            ("Region", "east", "north"),
        ],
    )
    def test_the_advice_for_a_literal_gives_a_field_that_works(
        self, tmp_path, type_, good, bad
    ):
        result = _field(tmp_path, f"at = Custom({type_})")

        assert result.has(f"at = Custom({type_})")
        reason = result.reason("at")
        assert f"no field takes the type `{type_}`" in reason
        advised = re.findall(r"`at: ([^`]+) = ([^`]+)`", reason)
        optional, required = (
            _aggregate(annotation, value) for annotation, value in advised
        )
        domain = Domain(name="shop")
        domain.register(optional)
        domain.register(required)
        domain.init(traverse=False)
        with domain.domain_context():
            assert optional().at is None
            for cls in (optional, required):
                assert cls(at=good).at == good
                with pytest.raises(ValidationError, match="Input should be"):
                    cls(at=bad)
            with pytest.raises(ValidationError, match="is required"):
                required()

    @pytest.mark.parametrize(
        ("type_", "options", "good", "bad"),
        [
            ('typing.Literal["a", "b"]', "identifier=True, max_length=1", "a", "c"),
            ("typing.Literal[1, 2]", "identifier=True", 1, 3),
        ],
    )
    def test_the_advice_for_a_literal_identifier_gives_a_field_that_works(
        self, tmp_path, type_, options, good, bad
    ):
        statement = f"at = Custom({type_}, identifier=True)"
        result = _field(tmp_path, statement)

        assert result.has(statement)
        reason = result.reason("at")
        assert "When the call passes `required=True`, `identifier=True` or" in reason
        assert ("also need `max_length`" in reason) is ("max_length" in options)
        annotation, value = re.findall(r"`at: ([^`]+) = ([^`]+)`", reason)[-1]
        order = _aggregate(annotation, value.replace(")", f", {options})"))
        domain = Domain(name="shop")
        domain.register(order)
        domain.init(traverse=False)
        with domain.domain_context():
            assert order(at=good).at == good
            with pytest.raises(ValidationError, match="Input should be"):
                order(at=bad)

    def test_a_class_that_the_source_does_not_resolve_is_a_custom_type(self, tmp_path):
        result = _field(tmp_path, "at = Custom(d.Nowhere)")

        assert result.has("at: d.Nowhere | None = None")
        found = result.listed("at")
        assert set(found) == {"CUSTOM_OPTION_MISSING"}
        fix = found["CUSTOM_OPTION_MISSING"]
        assert "The source does not show the class `d.Nowhere`" in fix
        assert "it takes neither option" in fix

    @pytest.mark.parametrize("name", ["d.Nowhere", "Outside", "Count"])
    def test_both_functions_on_an_unresolved_class_say_when_to_remove_them(
        self, tmp_path, name
    ):
        result = _field(tmp_path, f"at = Custom({name}, {PARSE}, {DUMP})")

        found = result.listed("at")
        assert set(found) == {"SERIALIZER_FORM_CHANGED"}
        fix = found["SERIALIZER_FORM_CHANGED"]
        assert f"does not show the class `{name}`, or one of its base classes" in fix
        assert "The class raises until you remove any" in fix

    @pytest.mark.parametrize(
        ("functions", "code"),
        [
            (f"{PARSE}, {DUMP}", "SERIALIZER_FORM_CHANGED"),
            (PARSE, "CUSTOM_OPTION_MISSING"),
        ],
    )
    def test_the_converter_skips_none_and_instances(self, tmp_path, functions, code):
        result = _field(tmp_path, f"at = Custom(Color, {functions})")

        found = result.listed("at")
        assert set(found) == {code}
        assert "neither `None` nor an instance of `Color`" in found[code]
        assert "does not show the class" not in found[code]

    def test_no_converter_gives_no_note_about_one(self, tmp_path):
        result = _field(tmp_path, f"at = Custom(Color, {DUMP})")

        fixes = result.listed("at")
        assert set(fixes) == {"CUSTOM_OPTION_MISSING", "SERIALIZER_FORM_CHANGED"}
        assert not any("an instance of `Color`" in fix for fix in fixes.values())

    @pytest.mark.parametrize("option", ["min_value=1", "greater_than=0"])
    def test_a_bound_on_a_custom_type_is_kept(self, tmp_path, option):
        result = _field(
            tmp_path,
            f"at = Custom(Color, {PARSE}, serializers=[PlainSerializer(count_color)], {option})",
        )

        assert result.has(
            f"at: Color | None = field(converter=parse_color, serializer=count_color, {option}, default=None)"
        )
        assert _run(result.path).returncode == 0

    def test_a_unique_field_with_a_number_as_its_stored_value(self, tmp_path):
        result = _field(
            tmp_path,
            f"at = Custom(Color, {PARSE}, serializers=[PlainSerializer(count_color)], unique=True)",
        )

        assert result.exit_code == 0
        assert result.has(
            "at: Color | None = field(converter=parse_color, serializer=count_color, unique=True, default=None)"
        )

    def test_a_unique_field_reads_the_return_type_of_a_lambda(self, tmp_path):
        result = _field(
            tmp_path,
            f"at = Custom(Color, {PARSE}, serializers=[PlainSerializer(lambda c: 1, return_type=int)], unique=True)",
        )

        assert result.exit_code == 0
        assert result.has(
            "at: Color | None = field(converter=parse_color, serializer=lambda c: 1, unique=True, default=None)"
        )
        assert "SERIALIZER_RETURN_UNANNOTATED" in result.listed("at = ")

    def test_the_type_of_the_call_wins_over_the_annotation(self, tmp_path):
        result = _field(tmp_path, f"at: object = Custom(Color, {PARSE}, {DUMP})")

        assert result.has(
            "at: Color | None = field(converter=parse_color, serializer=dump_color, default=None)"
        )

    def test_a_walrus_function_keeps_its_parentheses(self, tmp_path):
        result = _field(
            tmp_path,
            "at = Custom(Color, validators=[PlainValidator((q := parse_color))])",
        )

        assert result.has(
            "at: Color | None = field(converter=(q := parse_color), default=None)"
        )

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
            (
                "PlainSerializer(lambda color: color.hex, return_type=dict)",
                "the return annotation `dict[str, Any]`",
            ),
            (
                "PlainSerializer(lambda color: color.hex, return_type=Color)",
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

    def test_the_fix_for_an_inline_lambda(self, tmp_path):
        result = _field(
            tmp_path,
            f"at = Custom(Color, {PARSE}, serializers=[PlainSerializer(lambda color: color.hex, return_type=str)])",
        )

        assert result.listed("at")["SERIALIZER_RETURN_UNANNOTATED"] == (
            "The class raises, because a lambda cannot state its return type. "
            "Replace it with a function that has the return annotation `str`."
        )

    @pytest.mark.parametrize(
        ("passed", "annotation"),
        [
            (
                "dump",
                "a return annotation that names the stored type, such as `str` or `dict[str, Any]`",
            ),
            ("dump, return_type=str", "the return annotation `str`"),
        ],
    )
    @pytest.mark.parametrize(
        ("declared", "fix"),
        [
            (
                "dump = lambda color: color.hex",
                "`dump` is a lambda, which cannot state its return type. Replace it with a function that has {}.",
            ),
            (
                "dump: typing.Callable[..., str] = lambda color: color.hex",
                "`dump` is a lambda, which cannot state its return type. Replace it with a function that has {}.",
            ),
            (
                "def dump(color):\n    return color.hex",
                "the function `dump` has no return annotation. Declare `dump` with {}.",
            ),
        ],
    )
    def test_a_named_serializer_needs_an_annotation(
        self, tmp_path, declared, fix, passed, annotation
    ):
        result = _named(tmp_path, declared, passed)

        assert result.exit_code == 0
        assert result.has(NAMED)
        found = result.listed("at = ")
        assert set(found) == {
            "SERIALIZER_FORM_CHANGED",
            "SERIALIZER_RETURN_UNANNOTATED",
        }
        assert found["SERIALIZER_RETURN_UNANNOTATED"] == (
            f"The class raises, because {fix.format(annotation)}"
        )

    @pytest.mark.parametrize(
        "declared",
        [
            "def dump(color) -> str:\n    return color.hex",
            "@typing.no_type_check\ndef dump(color):\n    return color.hex",
            "from colors import dump",
            "dump = lambda color: color.hex\ndump = dump_color",
            "dump = lambda color: color.hex\nif d.debug:\n    dump = dump_color",
            "dump = dump_color",
            "def plain(color):\n    return color.hex\n\ndump = plain",
            "def dump(color):\n    return color.hex\n\ndump = dump_color",
            "def dump(color):\n    return color.hex\n\ndef dump(color) -> str:\n    return color.hex",
            "async def dump(color):\n    return color.hex",
            "def dump(color):\n    yield color.hex",
            "def dump(color):\n    yield from color.hex",
            "dump = lambda color: (yield color.hex)",
            "def dump(color):\n    return [value for value in (yield color.hex)]",
            "dump = lambda color: [value for value in (yield color.hex)]",
            "def dump(color):\n    def inner(value=(yield color.hex)):\n        return value\n\n    return inner",
            "def dump(color):\n    @(yield color.hex)\n    def inner():\n        return 1\n\n    return inner",
            "def dump(color):\n    return lambda value=(yield color.hex): value",
            "def dump(color):\n    class Inner((yield color.hex)):\n        pass\n\n    return Inner",
            "dump = lambda color: color.hex\nfrom colors import *",
            "def dump(color):\n    return color.hex\n\nfrom colors import *",
            "if True:\n    def dump(color):\n        return color.hex",
            "if True:\n    dump = lambda color: color.hex",
            "dump: typing.Any\ndump = lambda color: color.hex",
            "dump = lambda color: color.hex\n\ndef swap():\n    global dump\n    dump = dump_color",
            "def dump(color):\n    return color.hex\n\nclass Other:\n    dump = 1",
        ],
    )
    def test_a_named_serializer_with_no_finding(self, tmp_path, declared):
        shutil.copy(CASES / "colors.py", tmp_path)

        result = _named(tmp_path, declared)

        assert result.has(NAMED)
        assert set(result.listed("at = ")) == {"SERIALIZER_FORM_CHANGED"}

    def test_a_serializer_read_from_a_module_gives_no_finding(self, tmp_path):
        shutil.copy(CASES / "colors.py", tmp_path)

        result = _named(tmp_path, "import colors", "colors.dump")

        assert result.has(NAMED.replace("dump", "colors.dump"))
        assert set(result.listed("at = ")) == {"SERIALIZER_FORM_CHANGED"}

    @pytest.mark.parametrize(
        "declared",
        [
            "def dump(color):\n    def parts():\n        yield color.hex\n\n    return next(parts())",
            "def dump(color):\n    parts = lambda: (yield color.hex)\n    return next(parts())",
            "def dump(color):\n    class Parts:\n        def all(self):\n            yield color.hex\n\n    return next(Parts().all())",
            "from colors import *\n\ndef dump(color):\n    return color.hex",
            "def dump(color):\n    return color.hex\n\ndef other():\n    class Other:\n        dump = 1",
        ],
    )
    def test_a_statement_that_leaves_the_serializer_as_it_is_keeps_the_finding(
        self, tmp_path, declared
    ):
        shutil.copy(CASES / "colors.py", tmp_path)

        result = _named(tmp_path, declared)

        assert "SERIALIZER_RETURN_UNANNOTATED" in result.listed("at = ")
        assert "has no return annotation" in _run(result.path).stderr

    @pytest.mark.parametrize(
        "declared",
        ["dump = lambda value: 1", "def dump(value):\n    return 1"],
    )
    @pytest.mark.parametrize("kind", ["int", "Status", "Addr"])
    def test_a_named_serializer_on_a_type_that_takes_none(
        self, tmp_path, declared, kind
    ):
        result = _case(
            tmp_path,
            "field.py",
            module=declared,
            field=f"at = Custom({kind}, serializers=[PlainSerializer(dump)])",
        )

        found = set(result.listed("at = "))
        assert "CONVERTER_ON_LEGAL_TYPE" in found
        assert "SERIALIZER_RETURN_UNANNOTATED" not in found

    @pytest.mark.parametrize(
        "declared",
        ["dump = lambda color: 1", "def dump(color):\n    return 1"],
    )
    def test_the_fix_leaves_out_a_type_that_only_a_function_around_the_class_imports(
        self, tmp_path, declared
    ):
        around = f"""{declared}

def build():
    from decimal import Decimal as Dec

    @d.aggregate
    class Built:
        at = Custom(Color, {PARSE}, serializers=[PlainSerializer(dump, return_type=Dec)])
"""

        result = _case(tmp_path, "field.py", module=around)

        fix = result.listed("at = ")["SERIALIZER_RETURN_UNANNOTATED"]
        assert "a return annotation that names the stored type" in fix
        assert "`Dec`" not in fix

    def test_a_named_lambda_with_two_arguments_as_the_converter_is_still_rewritten(
        self, tmp_path
    ):
        result = _case(
            tmp_path,
            "field.py",
            module="conv = lambda v, info: v",
            field=f"at = Custom(Color, validators=[PlainValidator(conv)], {DUMP})",
        )

        assert result.exit_code == 0
        assert result.has(
            "at: Color | None = field(converter=conv, serializer=dump_color, default=None)"
        )

    @pytest.mark.parametrize(
        "declared",
        ["dump = lambda color: color.hex", "def dump(color):\n    return color.hex"],
    )
    def test_a_name_that_the_class_body_binds_gives_no_finding(
        self, tmp_path, declared
    ):
        result = _case(
            tmp_path,
            "field.py",
            module=declared,
            field=f"def dump(color) -> str:\n    return color.hex\n\nat = Custom(Color, {PARSE}, serializers=[PlainSerializer(dump)])",
        )

        assert result.has(NAMED)
        assert set(result.listed("at = ")) == {"SERIALIZER_FORM_CHANGED"}

    @pytest.mark.parametrize(
        "declared",
        ["dump = lambda color: color.hex", "def dump(color):\n    return color.hex"],
    )
    def test_a_name_that_a_function_around_the_class_binds_gives_no_finding(
        self, tmp_path, declared
    ):
        around = f"""{declared}

def build():
    def dump(color) -> str:
        return color.hex

    @d.aggregate
    class Built:
        at = Custom(Color, {PARSE}, serializers=[PlainSerializer(dump)])
"""

        result = _case(tmp_path, "field.py", module=around)

        assert result.has(NAMED)
        assert set(result.listed("at = ")) == {"SERIALIZER_FORM_CHANGED"}

    @pytest.mark.parametrize(
        "declared",
        ["dump = lambda color: color.hex", "def dump(color):\n    return color.hex"],
    )
    @pytest.mark.parametrize(
        "bound",
        [
            "if True:\n    def dump(color) -> str:\n        return color.hex",
            "try:\n    dump = dump_color\nfinally:\n    pass",
        ],
    )
    def test_a_name_that_a_block_of_a_class_in_a_function_binds_gives_no_finding(
        self, tmp_path, declared, bound
    ):
        around = f"""{declared}

def build():
    @d.aggregate
    class Built:
{indent(bound, " " * 8)}

        at = Custom(Color, {PARSE}, serializers=[PlainSerializer(dump)])

build()
"""

        result = _case(tmp_path, "field.py", module=around)

        assert result.has(NAMED)
        assert set(result.listed("at = ")) == {"SERIALIZER_FORM_CHANGED"}
        assert "has no return annotation" not in _run(result.path).stderr

    def test_a_named_lambda_with_two_arguments_is_still_rewritten(self, tmp_path):
        result = _named(tmp_path, "dump = lambda color, info: color.hex")

        assert result.exit_code == 0
        assert result.has(NAMED)
        assert "SERIALIZER_RETURN_UNANNOTATED" in result.listed("at = ")

    def test_a_unique_field_with_a_named_lambda(self, tmp_path):
        result = _case(
            tmp_path,
            "field.py",
            module="dump = lambda color: 1",
            field=f"at = Custom(Color, {PARSE}, serializers=[PlainSerializer(dump, return_type=int)], unique=True)",
        )

        assert result.has(
            "at: Color | None = field(converter=parse_color, serializer=dump, unique=True, default=None)"
        )
        fix = result.listed("at = ")["SERIALIZER_RETURN_UNANNOTATED"]
        assert "the return annotation `int`" in fix

    @pytest.mark.parametrize(
        "declared",
        ["dump = lambda color: color.hex", "def dump(color):\n    return color.hex"],
    )
    def test_a_class_with_a_reported_named_serializer_raises(self, tmp_path, declared):
        result = _named(tmp_path, declared)

        done = _run(result.path)

        assert "SERIALIZER_RETURN_UNANNOTATED" in result.listed("at = ")
        assert done.returncode == 1
        error = done.stderr.strip().splitlines()[-1]
        assert "IncorrectUsageError" in error
        assert "Field `at` of `Order`" in error
        assert "has no return annotation" in error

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
            ("x = Custom(str)", "x: str | None = field(sanitize=False, default=None)"),
            (
                "x = Custom(str, max_length=5, sanitize=None)",
                "x: str | None = field(sanitize=False, max_length=5, default=None)",
            ),
            (
                "x = Custom(str, sanitize=True)",
                "x: str | None = field(sanitize=True, default=None)",
            ),
            ("x = Custom(bytes)", "x: bytes | None = None"),
            ("x = Custom(dt.time)", "x: dt.time | None = None"),
            ("x = Custom(date)", "x: date | None = None"),
            ("x = Custom(datetime)", "x: datetime | None = None"),
            ("x = Custom(uuid.UUID)", "x: uuid.UUID | None = None"),
            ("x = Custom(dt\n    .time)", "x: dt.time | None = None"),
            ("x = Custom(Tone)", "x: Tone | None = None"),
            ("x = Custom(Size)", "x: Size | None = None"),
            ("x = Custom(Grade)", "x: Grade | None = None"),
            ("x = Custom(Access)", "x: Access | None = None"),
            ("x = Custom(Mode)", "x: Mode | None = None"),
            ("x = Custom(Deep, default='one')", "x: Deep = Deep.ONE"),
            (
                "x = Custom(Status, transitions={Status.DRAFT: [Status.LIVE]})",
                "x: Status | None = field(transitions={Status.DRAFT: [Status.LIVE]}, default=None)",
            ),
            ("x = Custom(Status)", "x: Status | None = None"),
            ("x = Custom(Status, default=None)", "x: Status | None = None"),
            ("x = Custom(Status, default='live')", "x: Status = Status.LIVE"),
            (
                "x = Custom(dt.datetime, auto_now_add=True)",
                'x: dt.datetime = timestamp(on="create")',
            ),
            (
                "class Local(Enum):\n    WARM = 'warm'\nx = Custom(Local, default='warm')",
                "x: Local = Local.WARM",
            ),
        ],
    )
    def test_a_plain_type_gives_no_finding(self, tmp_path, statement, new):
        result = _field(tmp_path, statement)

        assert result.exit_code == 0
        assert result.has(new), result.after
        assert result.listed("x") == {}

    def test_text_stays_raw_on_a_domain_that_sanitizes(self, tmp_path):
        result = _field(tmp_path, "x = Custom(str)")
        root = tmp_path / "new"
        root.mkdir()
        (root / "shop.py").write_text(result.after)
        (root / "domain.toml").write_text("[field_defaults]\nsanitize = true\n")

        done = _run(SCRIPTS / "raw_text.py", root)

        assert done.returncode == 0, done.stderr
        assert json.loads(done.stdout.splitlines()[-1]) == "<b>a</b> & <script>"

    def test_the_rewritten_enum_fields_load(self, tmp_path):
        names = ["Tone", "Size", "Grade", "Access", "Mode", "Deep"]
        fields = [f"x{n} = Custom({name})" for n, name in enumerate(names)]

        result = _field(tmp_path, "\n".join(fields))

        done = _run(result.path)
        assert result.has("x0: Tone | None = None")
        assert done.returncode == 0, done.stderr

    @pytest.mark.parametrize(
        ("setup", "base"),
        [
            ("from enum import Enum as Base\nBase = object", "Base"),
            ("from enum import Enum\nEnum = object", "Enum"),
            ("import enum\nenum = object()", "enum.Enum"),
            ("import vendor", "vendor.Enum"),
            ("from vendor import Enum", "Enum"),
            ("from .vendor import Enum", "Enum"),
            ("def later():\n    from enum import Enum as Base", "Base"),
            ("from enum import EnumMeta", "EnumMeta"),
        ],
    )
    def test_a_base_that_only_has_the_name_of_an_enum_is_a_custom_type(
        self, tmp_path, setup, base
    ):
        result = _case(
            tmp_path,
            "aliases.py",
            module=f"{setup}\nclass Point({base}):\n    ONE = 'one'",
            field="x = Custom(Point)",
        )

        assert result.listed("x").keys() == {"CUSTOM_OPTION_MISSING"}

    @pytest.mark.parametrize(
        ("setup", "base"),
        [
            ("import enum as en", "en.Enum"),
            ("from enum import *", "Enum"),
            ("from enum import Enum\nfrom enum import Enum", "Enum"),
        ],
    )
    def test_a_base_that_an_import_of_enum_binds_is_an_enum(
        self, tmp_path, setup, base
    ):
        result = _case(
            tmp_path,
            "aliases.py",
            module=f"{setup}\nclass Point({base}):\n    ONE = 'one'",
            field="x = Custom(Point, default='one')",
        )

        assert result.has("x: Point = Point.ONE")
        assert result.listed("x") == {}

    def test_a_nested_enum_reads_the_names_of_its_class_first(self, tmp_path):
        result = _field(
            tmp_path,
            "Enum = object\nclass Local(Enum):\n    WARM = 'warm'\nx = Custom(Local)",
        )

        assert result.listed("x").keys() == {"CUSTOM_OPTION_MISSING"}

    def test_an_enum_of_a_function_reads_the_imports_of_the_function(self, tmp_path):
        result = _case(tmp_path, "local_enum.py")

        assert result.listed("x") == {}
        assert result.listed("y").keys() == {"CUSTOM_OPTION_MISSING"}

    @pytest.mark.parametrize("name", ["colors.palette.Color", "unbound.palette.Color"])
    def test_a_dotted_type_with_no_absolute_module_is_a_custom_type(
        self, tmp_path, name
    ):
        result = _case(
            tmp_path,
            "aliases.py",
            module="from . import colors",
            field=f"x = Custom({name})",
        )

        assert result.listed("x").keys() == {"CUSTOM_OPTION_MISSING"}
        assert result.has(f"x: {name} | None = None")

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

    @pytest.mark.parametrize(
        ("option", "new"),
        [
            ("frozen=True", "field(frozen=True, default=None)"),
            ("init=False", "field(init=False, default=None)"),
            ("default_factory=make_addr", "field(default_factory=make_addr)"),
        ],
    )
    def test_an_option_of_the_embedded_form_is_kept(self, tmp_path, option, new):
        result = _field(tmp_path, f"x = Custom(Addr, {option})")

        assert result.exit_code == 0
        assert result.after.count(f" = {new}\n") == 1
        assert _run(result.path).returncode == 0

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
                "`PlainSerializer` in `validators`. Move it to `serializers=`",
            ),
            (
                "Color, serializers=[PlainValidator(parse_color)]",
                "`PlainValidator` in `serializers`. Move it to `validators=`",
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
            (
                "Color, validators=[PlainValidator(parse_color, print)]",
                "one function by position",
            ),
            ("Color, validators=[make(parse_color)]", "`make` in `validators`"),
            ("Color, validators={PlainValidator(print)}", "`validators` is not a list"),
            ("Color, serializers=VALIDATORS", "`serializers` is not a list"),
            (
                "Color, validators=[PlainValidator(lambda v, info: v)]",
                "with the value alone",
            ),
            (
                "Color, validators=[PlainValidator(parse_with_info)]",
                "`parse_with_info` needs other arguments",
            ),
            (
                "Color, serializers=[PlainSerializer(lambda v, *, info: v)]",
                "with the value alone",
            ),
            (f"Color, {PARSE}, {DUMP}, unique=True", "takes no `max_length`"),
            ("Color, python_type=int", "repeats an argument"),
            ("Shape", "`Shape` is a `TypedDict`"),
            ("Square", "`Square` is a `TypedDict`"),
            ("Drawable", "`Drawable` is a `Protocol`"),
            ("Sku", "`Sku` comes from `typing`"),
            ("typing.Any", "`typing.Any` comes from `typing`"),
            ("HttpUrl", "`HttpUrl` comes from `pydantic`"),
            (f"HttpUrl, {PARSE}, {DUMP}", "with or without a converter"),
            ("pydantic.SecretStr", "`pydantic.SecretStr` comes from `pydantic`"),
            ("tuple", "`x: list[T]`"),
            ("frozenset", "`x: set[T]`"),
            ("Mixed", "`Mixed` has other values"),
            ("Pairs", "`Pairs` has other values"),
            ("Annotated", "`Annotated` has other values"),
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
            ("Addr, max_length=3", "no `max_length` on `Addr`"),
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

    def test_an_indexed_field_that_can_store_text_stays(self, tmp_path):
        result = _case(tmp_path, "indexed.py")

        assert "takes no `max_length`" in result.reason("brand = ")
        assert result.after == result.before

    def test_a_runtime_checkable_protocol_is_a_custom_type(self, tmp_path):
        result = _field(tmp_path, f"x = Custom(Checkable, {PARSE}, {DUMP})")

        assert result.exit_code == 0
        assert _run(result.path).returncode == 0

    def test_a_member_split_over_lines_stays(self, tmp_path):
        statement = "x = Custom(Status, default=Status\n    .LIVE)"

        result = _field(tmp_path, statement)

        assert "into one valid statement" in result.reason("x = ")
        assert indent(statement, "    ") in result.after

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

    def test_a_comment_outside_the_call_is_inside_the_statement(self, tmp_path):
        statement = "x = (  # why\n    Custom(str)\n)"

        result = _field(tmp_path, statement)

        assert "lose the comment" in result.reason("x = ")
        assert indent(statement, "    ") in result.after

    def test_a_blocked_argument_comes_before_a_comment(self, tmp_path):
        statement = "x = Custom(\n    Color,  # the brand\n    validators=[AfterValidator(print)],\n)"

        result = _field(tmp_path, statement)

        assert "`AfterValidator`" in result.reason("x = ")

    def test_a_hash_in_a_string_is_no_comment(self, tmp_path):
        result = _field(tmp_path, 'x = Custom(str, default="#fff")  # after the call')

        assert result.has(
            'x: str = field(sanitize=False, default="#fff")  # after the call'
        )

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

    @pytest.mark.parametrize(
        "statement",
        [
            "Z = PV(parse_color)",
            "def read(value: 'PV') -> None: ...",
            "def read(value: int) -> 'PV | None': ...",
            "del PV",
            "__all__ = []\n__all__ += ['PV']",
            "__all__ = []\n__all__.append('PV')",
        ],
    )
    def test_a_name_used_under_another_alias_stays(self, tmp_path, statement):
        result = _case(tmp_path, "aliases.py", module=statement)

        done = _run(result.path)
        assert result.exit_code == 0
        assert result.has("from pydantic import PlainValidator")
        assert result.has("from pydantic import PlainValidator as PV")
        assert done.returncode == 0, done.stderr

    def test_the_only_alias_is_removed(self, tmp_path):
        result = _case(tmp_path, "one_alias.py")

        assert result.has(
            "x: Color | None = field(converter=parse_color, serializer=dump_color, default=None)"
        )
        assert "pydantic" not in result.after

    @pytest.mark.parametrize(
        "call",
        ["Custom(Color)", "Custom(int, required=True)", "Custom(python_type=str)"],
    )
    def test_a_quoted_call_is_listed_and_keeps_its_import(self, tmp_path, call):
        result = _case(tmp_path, "aliases.py", field=f'q: "{call}"')

        assert "Remove the quotes" in result.reason("q: ")
        assert result.has(f'q: "{call}"')
        assert result.has("from protean.fields import Custom, field")

    @pytest.mark.parametrize(
        ("slot", "statement"),
        [
            ("field", 'q: "Custom(Color)" = None'),
            ("field", 'if True:\n    q: "Custom(Color)"'),
            ("module", 'q: "Custom(Color)"'),
        ],
    )
    def test_a_quoted_call_is_listed_in_each_statement(self, tmp_path, slot, statement):
        result = _case(tmp_path, "aliases.py", **{slot: statement})

        assert "Remove the quotes" in result.reason("q: ")
        assert result.has(statement.splitlines()[-1].strip())

    def test_a_quoted_call_beside_an_assigned_call_is_rewritten(self, tmp_path):
        result = _case(tmp_path, "aliases.py", field='q: "Custom(int)" = Custom(int)')

        assert result.exit_code == 0, result.output
        assert result.listed("q: ") == {}
        assert result.has("q: int | None = None")

    def test_a_quoted_class_name_is_no_call(self, tmp_path):
        result = _case(tmp_path, "aliases.py", field='q: "Color | None" = None')

        assert result.exit_code == 0
        assert result.listed("q: ") == {}
        assert result.has("from protean.fields import field")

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


class TestReferences:
    @pytest.mark.parametrize(
        ("identifier", "link"),
        [
            ("code = Custom(int, identifier=True)", "customer_code: int | None = None"),
            (
                "code = Custom(UUID, identifier=True)",
                "customer_code: uuid.UUID | None = None",
            ),
            (
                "code = Custom(ID, identifier=True)",
                "customer_code: uuid.UUID | None = None",
            ),
            (
                "code: ID = field(identifier=True)",
                "customer_code: uuid.UUID | None = None",
            ),
        ],
    )
    def test_one_run_rewrites_a_reference_to_the_class(
        self, tmp_path, identifier, link
    ):
        result = _case(tmp_path, "reference.py", identifier=identifier)

        again = upgrade(result.path)

        assert result.exit_code == 0, result.output
        assert result.has(link) or result.has(link.replace("uuid.", "")), result.after
        assert again.exit_code == 0
        assert result.path.read_text() == result.after

    def test_a_type_that_only_has_the_name_of_an_identity_type_is_not_one(
        self, tmp_path
    ):
        result = _case(
            tmp_path,
            "reference.py",
            identifier="code: tokens.UUID = field(identifier=True)",
        )

        assert "identifier type of `Customer`" in result.reason("customer = ")
        assert result.has("customer = Reference(Customer)")


class TestLinksOfAChild:
    @pytest.mark.parametrize(
        ("statement", "lost"),
        [
            ("order_id: str = Custom(str)", ""),
            ("order_id = Custom(str, unique=True)", " The rewrite drops `unique`,"),
            ("order_id = Custom(ID)", ""),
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

    @pytest.mark.parametrize(
        "type_", ["Color", "list", "list[str]", "ExternalToken", "tokens.UUID", "float"]
    )
    def test_a_type_that_no_identifier_takes_is_no_link(self, tmp_path, type_):
        result = _case(tmp_path, "link.py", link=f"order_id = Custom({type_})")

        assert "declares a field of that name" in result.reason("order_id")
        assert result.has(f"order_id = Custom({type_})")
        assert result.has('items = HasMany("Item")')
