"""``protean upgrade`` writes the value object classes that an entity generated."""

import ast
import json
import re
import shutil
from pathlib import Path

import pytest

from protean import fields
from tests.support.project_tests import passed_count, run_tests_in
from tests.support.upgrade_cases import Result, case, modules, python, run
from tests.support.upgrade_roles import INTEGER, STRING, UUID, upgrade

CASES = (
    Path(__file__).parents[1] / "support" / "upgrade_trees" / "value_object_from_entity"
)
FIXTURES = CASES.parent / "fixture_tests" / "conftest.py"
LIMITS = (
    "The written class checks the entity's limits, which the generated class did not."
)
CODE = "OLD_VALUE_OBJECT_FROM_ENTITY"
FIELD = "items = List(content_type=ValueObjectFromEntity(OrderItem))"
REWRITTEN = "items: list[OrderItemValueObject] = field(default_factory=list)"


def _text(entity: str = "", command: str = "") -> str:
    return case(CASES / "shop.py", entity=entity, command=command)


def _shop(
    tmp_path: Path,
    entity: str = "",
    command: str = "",
    *,
    config: str = STRING,
    end: str = "",
) -> Result:
    """Rewrite ``shop.py`` with ``end`` after its last line."""
    return run(tmp_path, {"shop.py": f"{_text(entity, command)}{end}"}, config)


SHARED_EXTRA = (
    "from typing import Annotated\n"
    "from protean.fields import field\n\n"
    "type Extra = Annotated[str, field(max_length=9)]\n"
    "type Bare = str\n"
    "type Low = Annotated[str, field(min_length=0, max_length=9)]\n"
)
DECORATED = (
    "class PlaceOrder(Command, domain=d, part_of=Order)",
    "@d.command(part_of=Order)\nclass PlaceOrder",
)
# The command cannot tell which folder this `root_path` names.
UNSETTLED = ('Domain(name="shop")', 'Domain(name="shop", root_path="elsewhere")')


def _swapped(tmp_path: Path, *swaps: tuple[str, str]) -> Result:
    """Rewrite ``shop.py`` with the first text of each swap replaced by the second."""
    text = _text()
    for old, new in swaps:
        assert old in text, old
        text = text.replace(old, new, 1)
    return run(tmp_path, {"shop.py": text}, STRING)


def _outside(tmp_path: Path, *swaps: tuple[str, str], end: str = "") -> Result:
    """Rewrite ``shop.py`` beside a package that declares its domain, after the swaps."""
    text = _text()
    for old, new in (('d = Domain(name="shop")', "from app.domain import d"), *swaps):
        assert old in text, old
        text = text.replace(old, new, 1)
    domain = 'from protean import Domain\n\nd = Domain(name="shop")\n'
    files = {"app/__init__.py": "", "app/domain.py": domain, "shop.py": f"{text}{end}"}
    return run(tmp_path, files, STRING)


def _catalog(tmp_path: Path, config: str = STRING, **changed: str) -> Result:
    found = {
        name: (CASES / name).read_text()
        for name in ("catalog.py", "commands.py", "kinds.py")
    }
    return run(tmp_path, {**found, **changed}, config)


def _class(result: Result, name: str, module: str = "shop.py") -> list[str]:
    """Return the lines of a class in a rewritten module, without its indent."""
    text = result.after[module]
    (cls,) = [
        node
        for node in ast.parse(text).body
        if isinstance(node, ast.ClassDef) and node.name == name
    ]
    segment = ast.get_source_segment(text, cls)
    assert segment is not None
    return [line.strip() for line in segment.splitlines()]


def _left(result: Result, line: str, module: str = "shop.py") -> str:
    """Return the reason at ``line``, which is unchanged and listed under the new code."""
    found = result.at(line, module)
    assert set(found) == {CODE}
    assert result.has(line, module), result.after[module]
    assert found[CODE].startswith("Left unchanged: ")
    assert result.exit_code == 1
    return found[CODE]


def _written(tmp_path: Path) -> dict[str, list[str]]:
    """Return what ``written_classes.py`` prints for the rewritten ``shop.py``."""
    return json.loads(python("written_classes.py", tmp_path / "project"))


class TestOneModule:
    def test_the_command_field_takes_a_written_class(self, tmp_path):
        result = _shop(tmp_path)

        assert _class(result, "OrderItemValueObject") == [
            "class OrderItemValueObject(ValueObject, domain=d):",
            "id: str | None = None",
            "sku: str = field(max_length=20)",
            "quantity: int = field(min_value=1, default=1)",
        ]
        assert result.has(REWRITTEN)
        assert result.exit_code == 0
        text = result.after["shop.py"]
        assert "from protean.fields import field\n" in text
        old = {name for name in vars(fields) if name[:1].isupper()}
        assert {"ValueObjectFromEntity", "HasMany", "Identifier"} <= old
        assert not old & set(re.findall(r"(\w+)\(", text))

    def test_the_class_goes_above_the_comment_of_the_class_that_uses_it(self, tmp_path):
        text = _shop(tmp_path).after["shop.py"]

        assert (
            "    quantity: int = field(min_value=1, default=1)\n"
            "\n\n"
            "class OrderItemValueObject(ValueObject, domain=d):\n"
        ) in text
        assert (
            "    quantity: int = field(min_value=1, default=1)\n"
            "\n\n"
            "# The command that carries the items.\n"
            "class PlaceOrder(Command, domain=d, part_of=Order):\n"
        ) in text

    def test_the_finding_names_the_class_and_states_the_limits(self, tmp_path):
        found = _shop(tmp_path).at(FIELD)

        assert found == {
            CODE: f"{REWRITTEN}\nThe rewrite adds the class `OrderItemValueObject` to this module. {LIMITS}"
        }

    def test_the_class_leaves_out_the_field_that_replaces_a_reference(self, tmp_path):
        result = _swapped(
            tmp_path,
            ("    HasMany,\n", "    HasMany,\n    Reference,\n"),
            (
                "    sku = String(",
                "    product = Reference(Product)\n    sku = String(",
            ),
            (
                "class Order(Aggregate, domain=d):",
                "class Product(Aggregate, domain=d):\n    pass\n\n\nclass Order(Aggregate, domain=d):",
            ),
        )

        assert result.has("product_id: str | None = None")
        written = _class(result, "OrderItemValueObject")
        assert not any(line.startswith("product") for line in written)
        fix = result.at("product = ")["REFERENCE_ATTRIBUTE_REMOVED"]
        assert (
            "A value object class that this command writes in the same run leaves it out."
            in fix
        )

    def test_check_finds_no_field_that_differs_from_the_entity(self, tmp_path):
        result = _shop(tmp_path)
        assert _written(tmp_path)["codes"] == []

        path = tmp_path / "project" / "shop.py"
        looser = "class OrderItemValueObject(ValueObject, domain=d):\n    id: str | None = None\n    sku: str = field(max_length="
        assert f"{looser}20)" in result.after["shop.py"]
        path.write_text(result.after["shop.py"].replace(f"{looser}20)", f"{looser}21)"))
        assert _written(tmp_path)["codes"] == ["VALUE_OBJECT_ENTITY_MISMATCH"]

    def test_check_reports_each_child_field_of_the_entity(self, tmp_path):
        run(tmp_path, {"shop.py": (CASES / "held_parts.py").read_text()}, STRING)

        assert _written(tmp_path)["codes"] == ["VALUE_OBJECT_ENTITY_MISMATCH"]

    @pytest.mark.parametrize(
        ("line", "new"),
        [
            (
                "one = ValueObjectFromEntity(OrderItem)",
                "one: OrderItemValueObject | None = None",
            ),
            (
                'one = ValueObjectFromEntity(OrderItem, required=True, description="x")',
                'one: OrderItemValueObject = field(description="x")',
            ),
            (
                "one = ValueObjectFromEntity(entity_cls=OrderItem)",
                "one: OrderItemValueObject | None = None",
            ),
            (
                "by_sku = Dict(value_type=ValueObjectFromEntity(OrderItem))",
                "by_sku: dict[str, OrderItemValueObject] = field(default_factory=dict)",
            ),
        ],
    )
    def test_two_sites_share_one_class(self, tmp_path, line, new):
        text = _text(command=line).replace("    List,\n", "    Dict,\n    List,\n")
        result = run(tmp_path, {"shop.py": text}, STRING)

        assert result.has(new), result.after["shop.py"]
        assert result.has(REWRITTEN)
        assert result.after["shop.py"].count("class OrderItemValueObject(") == 1
        assert result.at(line) == {CODE: f"{new}\n{LIMITS}"}

    def test_a_second_run_changes_no_file(self, tmp_path):
        first = _shop(tmp_path)

        again = upgrade(tmp_path / "project")

        assert again.stdout.splitlines() == [
            "0 file(s) rewritten, 0 form(s) left unchanged"
        ]
        assert (tmp_path / "project" / "shop.py").read_text() == first.after["shop.py"]


NUMBER = "number: str = field(identifier=True, max_length=9)\n    "


class TestFields:
    def test_each_kind_of_field_from_another_module(self, tmp_path):
        result = _catalog(tmp_path)

        assert (
            result.after["commands.py"] == (CASES / "commands_expected.txt").read_text()
        )
        assert result.exit_code == 0

    @pytest.mark.parametrize(
        ("config", "written"),
        [(STRING, "str"), (INTEGER, "int"), (UUID, "uuid.UUID")],
    )
    def test_an_identity_takes_the_type_of_the_domain(self, tmp_path, config, written):
        result = _shop(tmp_path, config=config)

        assert f"id: {written} | None = None" in _class(result, "OrderItemValueObject")
        assert ("import uuid\n" in result.after["shop.py"]) == (config == UUID)

    @pytest.mark.parametrize(
        ("config", "written"), [(INTEGER, "int"), (UUID, "uuid.UUID")]
    )
    def test_an_identity_refuses_an_option_that_its_type_does_not_take(
        self, tmp_path, config, written
    ):
        entity = "extra = Identifier(identifier=True, max_length=5)"
        result = _shop(tmp_path, entity=entity, config=config)

        assert (
            f"field `extra` of `OrderItem`: `field()` takes no `max_length` on `{written}`."
            in result.at(FIELD)[CODE]
        )
        assert result.has(FIELD)

    def test_the_fields_of_a_base_class_come_first(self, tmp_path):
        base = "class Base(Entity, domain=d, abstract=True):\n    label = String(max_length=5)\n    sku = String(max_length=9)\n\n\n"
        result = _swapped(
            tmp_path,
            ("class OrderItem(Entity,", f"{base}class OrderItem(Base,"),
        )

        assert _class(result, "OrderItemValueObject")[1:] == [
            "id: str | None = None",
            "label: str | None = field(max_length=5, default=None)",
            "sku: str = field(max_length=20)",
            "quantity: int = field(min_value=1, default=1)",
        ]

    @pytest.mark.parametrize(
        ("entity", "written"),
        [
            (
                "extra = Float(greater_than=0, less_than=9, required=True)",
                "extra: float = field(greater_than=0, less_than=9)",
            ),
            (
                "extra = String(min_length=2, max_length=9, required=True)",
                "extra: str = field(min_length=2, max_length=9)",
            ),
            (
                "extra = String(max_length=9, required=True, sanitize=True, validators=[print])",
                "extra: str = field(max_length=9)",
            ),
            (
                "extra = DateTime(auto_now=True)",
                "extra: datetime.datetime | None = None",
            ),
            (
                "extra = DateTime(auto_now_add=True, required=True)",
                "extra: datetime.datetime | None = None",
            ),
            (
                "extra = DateTime(auto_now=True, required=True)",
                "extra: datetime.datetime | None = None",
            ),
            (
                "extra = String(identifier=True, max_length=9)",
                "extra: str | None = field(max_length=9, default=None)",
            ),
            (
                'extra = String(unique=True, max_length=9, default="A")',
                "extra: str | None = field(max_length=9, default=None)",
            ),
            ("extra = ValueObject(Price, required=True)", "extra: Price"),
            ("extra = ValueObject(Price)", "extra: Price | None = None"),
        ],
    )
    def test_each_option_of_a_field_is_kept_or_dropped(self, tmp_path, entity, written):
        price = "class Price(BaseValueObject, domain=d):\n    amount = Float()\n\n\n"
        text = _text(entity=entity)
        for old, new in (
            (
                "from protean.fields import (\n",
                "from protean.core.value_object import BaseValueObject\nfrom protean.fields import (\n    DateTime,\n    Float,\n    ValueObject,\n",
            ),
            ("class Order(Aggregate", f"{price}class Order(Aggregate"),
        ):
            assert old in text
            text = text.replace(old, new, 1)

        result = run(tmp_path, {"shop.py": text}, STRING)

        assert written in _class(result, "OrderItemValueObject"), result.after[
            "shop.py"
        ]

    @pytest.mark.parametrize(
        ("entity", "refused"),
        [
            ('extra = String(max_length=9, default="USD")', '`""`'),
            ("extra = List(content_type=str)", 'an item `""`'),
            ("extra = List(content_type=int, required=True)", "`[]`"),
        ],
    )
    def test_an_empty_value_that_the_class_refuses_is_reported(
        self, tmp_path, entity, refused
    ):
        found = _shop(tmp_path, entity=entity).at(FIELD)

        assert set(found) == {CODE, "FIELD_REFUSES_EMPTY"}
        assert found["FIELD_REFUSES_EMPTY"].startswith(
            f"`OrderItemValueObject.extra` refuses {refused}. The generated class accepted that."
        )

    def test_a_second_site_reports_the_nested_class_too(self, tmp_path):
        text = (CASES / "held_parts.py").read_text()
        text = text.replace(
            "    count = Integer()\n",
            '    count = Integer()\n    code = String(default="A")\n    mark = Auto()\n',
        ).replace("    HasMany,\n", "    Auto,\n    HasMany,\n", 1)
        line = "item = ValueObjectFromEntity(OrderItem)"
        end = f"\n\nclass AddItem(Command, domain=d, part_of=Order):\n    {line}\n"
        result = run(tmp_path, {"shop.py": text + end}, STRING)

        for site in (FIELD, line):
            found = result.at(site)
            assert "`PartValueObject.code` refuses" in found["FIELD_REFUSES_EMPTY"]
            assert "`PartValueObject.mark` no longer generates" in found[CODE]
        assert result.after["shop.py"].count("class PartValueObject(") == 1

    def test_an_assignment_reports_the_empty_values_its_class_refuses(self, tmp_path):
        line = "ItemVO = value_object_from_entity(OrderItem)"
        text = _text(entity='extra = String(max_length=9, default="USD")').replace(
            "import Aggregate, Command, CommandHandler, Domain, Entity, handle",
            "import Aggregate, Command, CommandHandler, Domain, Entity, handle, value_object_from_entity",
        )
        result = run(tmp_path, {"shop.py": f"{text}\n\n{line}\n"}, STRING)

        fix = result.at(line)["FIELD_REFUSES_EMPTY"]

        assert fix.startswith('`ItemVO.extra` refuses `""`.')

    def test_a_field_that_now_holds_an_enum_member_is_reported(self, tmp_path):
        line = "ItemVO = value_object_from_entity(OrderItem)"
        kinds = "class Kind(Enum):\n    A = 'a'\n\n\n"
        text = _text(entity="extra = String(choices=Kind)")
        for old, new in (
            ("from protean import", "from enum import Enum\n\nfrom protean import"),
            ("Entity, handle", "Entity, handle, value_object_from_entity"),
            ("class Order(Aggregate", f"{kinds}class Order(Aggregate"),
        ):
            assert old in text
            text = text.replace(old, new, 1)
        result = run(tmp_path, {"shop.py": f"{text}\n\n{line}\n"}, STRING)

        for site, name in ((FIELD, "OrderItemValueObject"), (line, "ItemVO")):
            assert "extra: Kind | None = None" in _class(result, name)
            assert result.at(site)["FIELD_HOLDS_ENUM_MEMBER"] == (
                f"`{name}.extra` now holds an Enum member instead of its value. "
                "Compare with the member, or read its `value`."
            )

    @pytest.mark.parametrize(
        ("old", "new"),
        [
            (
                "part_of=Order):\n    sku",
                "part_of=Order, auto_add_id_field=False):\n    sku",
            ),
            ("part_of=Order):\n    sku", "abstract=True):\n    sku"),
        ],
    )
    def test_an_entity_with_no_generated_identifier_gives_no_id(
        self, tmp_path, old, new
    ):
        result = _swapped(tmp_path, (old, new))

        assert _class(result, "OrderItemValueObject")[1:] == [
            "sku: str = field(max_length=20)",
            "quantity: int = field(min_value=1, default=1)",
        ]

    def test_a_field_in_the_annotation_form_keeps_its_functions(self, tmp_path):
        text = (CASES / "annotated.py").read_text()
        text = text.replace(
            "    size: int = 1\n",
            "    size: int = 1\n    code: Code = field(converter=Code, serializer=str)\n",
        ).replace("d = Domain(", "class Code(str):\n    pass\n\n\nd = Domain(")
        result = run(tmp_path, {"shop.py": text}, STRING)

        assert "code: Code = field(converter=Code, serializer=str)" in _class(
            result, "BoxValueObject"
        )

    def test_an_empty_value_that_the_entity_refused_is_covered_by_the_limits(
        self, tmp_path
    ):
        found = _shop(tmp_path, entity="extra = String(required=True)").at(FIELD)

        assert set(found) == {CODE}
        assert found[CODE].endswith(LIMITS)

    def test_a_value_that_the_choices_refused_already_is_not_reported(self, tmp_path):
        entity = 'extra = String(max_length=9, choices=["a", "b"], default="a")'

        assert set(_shop(tmp_path, entity=entity).at(FIELD)) == {CODE}

    def test_the_class_refuses_the_reported_value_and_the_generated_one_did_not(
        self, tmp_path
    ):
        entity = 'extra = String(max_length=9, default="USD")'
        result = _shop(tmp_path, entity=entity)
        assert "class OrderItemValueObject(" in result.after["shop.py"]
        before = tmp_path / "before"
        before.mkdir()
        (before / "shop.py").write_text(_text(entity=entity))

        values = [
            json.loads(python("accepts_empty_text.py", tree))
            for tree in (before, tmp_path / "project")
        ]

        assert values == [True, False]

    @pytest.mark.parametrize(
        "field",
        [
            "extra = String(max_length=9, required=True, unique=True)",
            "extra = String(max_length=9, unique=True)",
            "extra: Extra = field(unique=True)",
        ],
        ids=["required", "optional", "annotated"],
    )
    def test_a_field_made_optional_treats_an_empty_value_as_before(
        self, tmp_path, field
    ):
        text = _text(entity=field).replace(
            "\nd = Domain(", f"\n{SHARED_EXTRA}\nd = Domain("
        )
        assert SHARED_EXTRA in text
        run(tmp_path, {"shop.py": text}, STRING)
        before = tmp_path / "before"
        before.mkdir()
        (before / "shop.py").write_text(text)

        old, new = (
            json.loads(python("accepts_empty_text.py", tree))
            for tree in (before, tmp_path / "project")
        )

        assert old is new is ("required" not in field and "Extra" not in field)

    @pytest.mark.parametrize(
        ("field", "written"),
        [
            (
                "extra = Text(required=True, unique=True)",
                "extra: str | None = field(min_length=1, default=None)",
            ),
            (
                'extra = String(max_length=9, required=True, unique=True, default="a")',
                "extra: str | None = field(max_length=9, min_length=1, default=None)",
            ),
            (
                "extra = String(max_length=9, required=True, unique=True, min_length=0)",
                "extra: str | None = field(max_length=9, min_length=0, default=None)",
            ),
            (
                'extra = String(max_length=9, required=True, unique=True, choices=["a"])',
                'extra: str | None = field(max_length=9, choices=["a"], default=None)',
            ),
            (
                "extra = String(max_length=9, required=None, unique=True)",
                "extra: str | None = field(max_length=9, default=None)",
            ),
        ],
    )
    def test_required_text_made_optional_keeps_its_lowest_length(
        self, tmp_path, field, written
    ):
        text = _text(entity=field).replace(
            "    HasMany,\n", "    HasMany,\n    Text,\n"
        )
        result = run(tmp_path, {"shop.py": text}, STRING)

        assert written in _class(result, "OrderItemValueObject")

    def test_a_unique_text_field_whose_required_is_open_is_left(self, tmp_path):
        entity = "extra = String(max_length=9, required=bool(d), unique=True)"
        result = _shop(tmp_path, entity=entity)

        assert "the source does not settle `required`" in _left(result, FIELD)

    @pytest.mark.parametrize(
        ("field", "written"),
        [
            (
                "extra: Low = field(unique=True)",
                "extra: Low | None = None",
            ),
            (
                "extra: Bare = field(unique=True)",
                "extra: Bare | None = field(min_length=1, default=None)",
            ),
            (
                "extra: str = field(unique=True, max_length=9, min_length=0)",
                "extra: str | None = field(max_length=9, min_length=0, default=None)",
            ),
            (
                'extra: str = field(unique=True, max_length=9, choices=["a"])',
                'extra: str | None = field(max_length=9, choices=["a"], default=None)',
            ),
            (
                "extra: list[str] = field(unique=True)",
                "extra: list[str] | None = field(min_length=1, default=None)",
            ),
            (
                "extra: list[str] = field(unique=True, default_factory=list)",
                "extra: list[str] | None = None",
            ),
            (
                "extra: int = field(unique=True)",
                "extra: int | None = None",
            ),
        ],
    )
    def test_an_annotated_field_made_optional_keeps_its_lowest_length(
        self, tmp_path, field, written
    ):
        text = _text(entity=field).replace(
            "\nd = Domain(", f"\n{SHARED_EXTRA}\nd = Domain("
        )
        result = run(tmp_path, {"shop.py": text}, STRING)

        assert written in _class(result, "OrderItemValueObject")

    def test_a_shared_type_and_no_identifier_is_reported(self, tmp_path):
        text = (CASES / "annotated.py").read_text()
        text = text.replace("size: int = 1\n", "size: Size = 1\n").replace(
            "d = Domain(", "type Size = int\n\nd = Domain("
        )
        result = run(tmp_path, {"shop.py": text}, STRING)

        reason = _left(result, "item = ValueObjectFromEntity(OrderItem)")

        assert "does not settle the identifier of `Box`" in reason

    @pytest.mark.parametrize("call", ["Auto()", "Auto(required=True)"])
    def test_a_generated_field_becomes_optional_and_is_named(self, tmp_path, call):
        text = _text(entity=f"code = {call}").replace(
            "    HasMany,\n", "    Auto,\n    HasMany,\n"
        )
        result = run(tmp_path, {"shop.py": text}, STRING)

        assert "code: str | None = None" in _class(result, "OrderItemValueObject")
        assert result.at(FIELD)[CODE].endswith(
            f"{LIMITS} `code` no longer generates a value when none is given."
        )

    def test_a_unique_field_that_generated_no_value_is_not_named(self, tmp_path):
        text = _text(entity="code = Auto(unique=True)").replace(
            "    HasMany,\n", "    Auto,\n    HasMany,\n"
        )
        result = run(tmp_path, {"shop.py": text}, STRING)

        assert "code: str | None = None" in _class(result, "OrderItemValueObject")
        assert result.at(FIELD)[CODE].endswith(LIMITS)

    def test_a_unique_field_in_the_annotation_form_is_not_named(self, tmp_path):
        text = (CASES / "annotated.py").read_text()
        old = "code: str = auto()"
        assert old in text
        text = text.replace(old, "code: str = auto(unique=True, max_length=40)")
        result = run(tmp_path, {"shop.py": text}, STRING)

        written = _class(result, "OrderItemValueObject")
        assert (
            "code: str | None = field(max_length=40, min_length=1, default=None)"
            in written
        )
        found = result.at("item = ValueObjectFromEntity(OrderItem)")
        assert found[CODE].endswith(LIMITS)

    def test_from_value_object_needs_a_value_for_a_field_that_was_generated(
        self, tmp_path
    ):
        text = _text(entity="code = Auto()").replace(
            "    HasMany,\n", "    Auto,\n    HasMany,\n"
        )
        run(tmp_path, {"shop.py": text}, STRING)
        before = tmp_path / "before"
        before.mkdir()
        (before / "shop.py").write_text(text)

        old, new = (
            json.loads(python("convert_generated_code.py", tree))
            for tree in (before, tmp_path / "project")
        )

        assert old == {"absent": "converted", "given": "converted"}
        assert new == {"absent": ["code"], "given": "converted"}

    def test_a_generated_field_of_a_nested_class_is_named_with_it(self, tmp_path):
        found = _catalog(tmp_path).at("lines = List(", "commands.py")

        assert found[CODE].endswith(
            f"{LIMITS} `ScrewValueObject.code` and `code` no longer generate a value when none is given."
        )

    def test_an_entity_keeps_each_value_of_its_written_class(self, tmp_path):
        _catalog(tmp_path)

        printed = python("line_item_values.py", tmp_path / "project")
        assert json.loads(printed) == ["p", 2, "w", "z", 5, "l", "T"]

    def test_an_entity_in_the_annotation_form(self, tmp_path):
        result = run(
            tmp_path, {"shop.py": (CASES / "annotated.py").read_text()}, STRING
        )

        assert _class(result, "OrderItemValueObject") == [
            "class OrderItemValueObject(ValueObject, domain=d):",
            "number: str | None = field(min_length=1, default=None)",
            "code: str | None = field(min_length=1, default=None)",
            "sku: str | None = field(max_length=20, min_length=1, default=None)",
            "quantity: int = field(default=1, min_value=1)",
            'note: "str | None" = None',
            "made: datetime.datetime | None = None",
            "boxes: list[BoxValueObject] = field(default_factory=list)",
            "lid: LidValueObject | None = None",
            "total: int",
        ]
        assert _class(result, "BoxValueObject")[1:] == [
            "id: str | None = None",
            "size: int = 1",
        ]
        fix = result.at("item = ValueObjectFromEntity(")[CODE]
        assert fix.endswith("`code` no longer generates a value when none is given.")
        assert _written(tmp_path)["names"] == [
            "BoxValueObject",
            "LidValueObject",
            "OrderItemValueObject",
        ]

    @pytest.mark.parametrize(
        ("entity", "reason"),
        [
            (
                "code = Auto(increment=True)",
                "field `code` of `OrderItem`: the new form has no `increment`.",
            ),
            (
                "code = String(max_length=5, required=unknown)",
                "field `code` of `OrderItem`: the pass cannot settle `required`.",
            ),
            (
                "code = String(unique=unknown)",
                "field `code` of `OrderItem`: the source does not settle `unique`.",
            ),
            (
                "number = String(identifier=True, max_length=9)\ncode = String(**unknown)",
                "field `code` of `OrderItem`: the field statement holds no field call",
            ),
            (
                "code = ValueObjectFromEntity(OrderItem)",
                "field `code` of `OrderItem`: it is a value object made from an entity",
            ),
            (
                "code = HasMany('Unknown')",
                "field `code` of `OrderItem`: ",
            ),
            (
                "code = Auto(identity_type=unknown)",
                "the source does not settle the identity type of `code`",
            ),
            (
                "if True:\n    code = String(max_length=5)",
                "field `code` of `OrderItem`: a block inside the class body declares it.",
            ),
        ],
    )
    def test_a_field_with_no_copy_is_reported(self, tmp_path, entity, reason):
        text = _text(entity=entity).replace(
            "    HasMany,\n", "    Auto,\n    HasMany,\n"
        )
        result = run(tmp_path, {"shop.py": text}, STRING)

        assert reason in _left(result, FIELD)

    @pytest.mark.parametrize(
        ("old", "new", "reason"),
        [
            (
                "size: int = 1\n",
                "size: int = 1\n\n    @computed\n    def area(self):\n        return 4\n",
                "field `area` of `Box`: the `@computed` method states no return type",
            ),
            (
                "size: int = 1\n",
                f"{NUMBER}size: int = field(**options)\n",
                "field `size` of `Box`: the field statement holds no field call",
            ),
            (
                "size: int = 1\n",
                f"{NUMBER}size: Code\n",
                "field `size` of `Box`: its shared type sets a role",
            ),
            (
                "size: int = 1\n",
                f"{NUMBER}size: Key\n",
                "field `size` of `Box`: its shared type sets a role",
            ),
            (
                "size: int = 1\n",
                f"{NUMBER}size: Moment\n",
                "field `size` of `Box`: its shared type sets a role",
            ),
            (
                "size: int = 1\n",
                "size: Number\n",
                "does not settle the identifier of `Box`",
            ),
            (
                "size: int = 1\n",
                "size: int = field(unique=options)\n",
                "field `size` of `Box`: the source does not settle `unique`",
            ),
            (
                "class Box(Entity,",
                "class Box(Unknown, Entity,",
                "the source does not show each base class of `Box`",
            ),
        ],
    )
    def test_an_annotation_with_no_copy_is_reported(self, tmp_path, old, new, reason):
        text = (CASES / "annotated.py").read_text()
        assert old in text
        types = (
            "from typing import Annotated\n\nfrom elsewhere import Unknown, options\n\n"
            "type Code = Annotated[str, auto()]\n"
            "type Key = Annotated[str, field(unique=True)]\n"
            "type Moment = Annotated[datetime, timestamp()]\n"
            "type Number = Annotated[str, field(identifier=True)]\n\n"
            "d = Domain("
        )
        text = text.replace(old, new).replace("d = Domain(", types)

        result = run(tmp_path, {"shop.py": text}, STRING)

        assert reason in _left(result, "item = ValueObjectFromEntity(OrderItem)")

    def test_a_unique_field_that_accepts_none_keeps_its_annotation(self, tmp_path):
        text = (CASES / "annotated.py").read_text()
        old = "    size: int = 1\n"
        assert old in text
        new = (
            "    size: int | None = field(unique=True, default=None)\n"
            '    code: "str" = field(unique=True, max_length=5)\n'
        )

        result = run(tmp_path, {"shop.py": text.replace(old, new)}, STRING)

        assert _class(result, "BoxValueObject")[1:] == [
            "id: str | None = None",
            "size: int | None = None",
            'code: "str | None" = field(max_length=5, min_length=1, default=None)',
        ]

    def test_methods_and_plain_names_of_the_entity_are_left_out(self, tmp_path):
        result = _shop(tmp_path, entity="def total(self) -> int:\n    return 1")

        assert "total" not in " ".join(_class(result, "OrderItemValueObject"))
        assert result.exit_code == 0

    def test_a_custom_field_keeps_its_functions(self, tmp_path):
        text = _text(
            entity="code = Custom(Code, validators=[PlainValidator(Code)], serializers=[PlainSerializer(as_text)], required=True)"
        ).replace("    HasMany,\n", "    Custom,\n    HasMany,\n")
        types = (
            "from pydantic import PlainSerializer, PlainValidator\n\n\n"
            "class Code:\n"
            "    def __init__(self, text):\n"
            "        self.text = text\n\n\n"
            "def as_text(value: Code) -> str:\n"
            "    return value.text\n\n\n"
        )
        text = text.replace("class Order(", f"{types}class Order(", 1)

        result = run(tmp_path, {"shop.py": text}, STRING)

        assert "code: Code = field(converter=Code, serializer=as_text)" in _class(
            result, "OrderItemValueObject"
        ), result.after["shop.py"]

    def test_entities_that_hold_each_other_are_reported(self, tmp_path):
        end = "\n\nclass Box(Entity, domain=d, part_of=OrderItem):\n    items = HasMany(OrderItem)\n"
        result = _shop(tmp_path, entity="boxes = HasMany('Box')", end=end)

        assert "holds itself through its child entities" in _left(result, FIELD)


class TestNames:
    def test_a_name_joins_the_import_that_loses_the_domain(self, tmp_path):
        result = run(tmp_path, modules(CASES / "constant"), STRING)

        assert result.exit_code == 0
        assert result.has("from shop import LIMIT, Item, Order", "use.py")
        assert "size: int = LIMIT" in _class(result, "ItemValueObject", "use.py")

    def test_a_constant_that_the_module_rebinds_is_reported(self, tmp_path):
        text = (CASES / "commands.py").read_text()
        result = _catalog(tmp_path, **{"commands.py": f"{text}\n\nLIMIT = 3\n"})

        found = result.at("lines = List(", "commands.py")
        assert "needs `LIMIT`, and this module" in found[CODE]
        assert "ScrewValueObject" not in result.after["commands.py"]

    @staticmethod
    def _same_names(tmp_path: Path, *swaps: tuple[str, str, str]) -> Result:
        """Rewrite the ``same_names`` case after each ``(module, old, new)`` swap."""
        files = modules(CASES / "same_names")
        for module, old, new in swaps:
            assert old in files[module], old
            files[module] = files[module].replace(old, new)
        return run(tmp_path, files, STRING)

    def test_a_name_that_an_earlier_class_imports_from_another_module_is_reported(
        self, tmp_path
    ):
        result = self._same_names(tmp_path)

        reason = _left(result, "box = ValueObjectFromEntity(Box)", "use.py")
        assert "two different things called `LIMIT`" in reason
        assert "size: int = LIMIT" in _class(result, "LidValueObject", "use.py")
        assert "from lids import LIMIT, Lid\n" in result.after["use.py"]
        assert "class BoxValueObject" not in result.after["use.py"]

    def test_a_name_that_a_nested_class_imports_from_another_module_is_reported(
        self, tmp_path
    ):
        result = self._same_names(
            tmp_path, ("use.py", "lid = ValueObjectFromEntity(Lid)", "lid: str")
        )

        line = "crate = ValueObjectFromEntity(Crate)"
        assert "two different things called `LIMIT`" in _left(result, line, "use.py")
        assert "size: int = LIMIT" in _class(result, "BoxValueObject", "use.py")

    def test_a_site_left_unchanged_takes_no_name(self, tmp_path):
        held = "held = ValueObjectFromEntity(Crate)"
        result = self._same_names(
            tmp_path, ("use.py", "lid = ValueObjectFromEntity(Lid)", held)
        )

        assert "two different things called `LIMIT`" in _left(result, held, "use.py")
        assert "size: int = LIMIT" in _class(result, "BoxValueObject", "use.py")

    def test_two_classes_share_one_imported_name(self, tmp_path):
        result = self._same_names(tmp_path, ("boxes.py", "default=LIMIT", "default=3"))

        assert result.has("box: BoxValueObject | None = None", "use.py")
        assert "from stock import SHARED, Stock\n" in result.after["use.py"]
        for name in ("LidValueObject", "BoxValueObject", "CrateValueObject"):
            assert _class(result, name, "use.py")
        for name in ("LidValueObject", "BoxValueObject"):
            assert "max_length=SHARED" in "".join(_class(result, name, "use.py"))

    def test_an_import_that_takes_the_name_of_a_written_class_is_reported(
        self, tmp_path
    ):
        result = self._same_names(
            tmp_path,
            ("boxes.py", "LIMIT", "LidValueObject"),
        )

        reason = _left(result, "box = ValueObjectFromEntity(Box)", "use.py")
        assert "two different things called `LidValueObject`" in reason

    def test_a_module_that_imports_the_command_back_is_reported(self, tmp_path):
        kinds = (CASES / "kinds.py").read_text()
        result = _catalog(tmp_path, **{"kinds.py": f"{kinds}\n\nimport commands\n"})

        found = result.at("lines = List(", "commands.py")

        assert "The new import would make a cycle." in found[CODE]

    @pytest.mark.parametrize(
        "block",
        [
            "try:\n    {}\nexcept ImportError:\n    pass\n",
            "if LIMIT:\n    {}\n",
            "if TYPE_CHECKING:\n    pass\nelse:\n    {}\n",
            "class Holder:\n    {}\n",
        ],
    )
    def test_an_import_back_in_a_block_that_runs_on_load_is_reported(
        self, tmp_path, block
    ):
        kinds = (CASES / "kinds.py").read_text()
        back = block.format("import commands")
        result = _catalog(tmp_path, **{"kinds.py": f"{kinds}\n\n{back}"})

        found = result.at("lines = List(", "commands.py")

        assert "The new import would make a cycle." in found[CODE]

    @pytest.mark.parametrize(
        "block", ["if TYPE_CHECKING:\n    {}\n", "def late():\n    {}\n"]
    )
    def test_an_import_back_that_does_not_run_on_load_makes_no_cycle(
        self, tmp_path, block
    ):
        kinds = (CASES / "kinds.py").read_text()
        back = block.format("import commands")
        result = _catalog(tmp_path, **{"kinds.py": f"{kinds}\n\n{back}"})

        assert "class LineItemValueObject(ValueObject" in result.after["commands.py"]

    def test_a_local_name_of_the_entity_module_is_imported(self, tmp_path):
        text = (CASES / "commands.py").read_text()
        aliased = text.replace("import LineItem,", "import Price as Cost, LineItem,")

        result = _catalog(tmp_path, **{"commands.py": aliased})

        assert result.has("price: Cost | None = None", "commands.py")

    def test_an_existing_class_of_that_name_is_reported(self, tmp_path):
        result = _shop(tmp_path, end="\n\nclass OrderItemValueObject:\n    pass\n")

        assert "the module already binds `OrderItemValueObject`" in _left(result, FIELD)

    def test_a_class_body_that_binds_the_name_is_reported(self, tmp_path):
        result = _shop(tmp_path, command="OrderItemValueObject = None")

        assert "`PlaceOrder`, or a function around it, binds" in _left(result, FIELD)

    def test_a_field_that_hides_a_name_the_class_needs_is_reported(self, tmp_path):
        result = _shop(tmp_path, entity="field = String(max_length=2)")

        assert "takes the name `field`" in _left(result, FIELD)

    def test_an_imported_class_of_that_name_is_reported(self, tmp_path):
        result = _swapped(
            tmp_path,
            (
                "from protean import",
                "from other import OrderItemValueObject\nfrom protean import",
            ),
        )

        assert "the module already binds `OrderItemValueObject`" in _left(result, FIELD)

    def test_two_entities_of_one_name_share_no_class(self, tmp_path):
        other = (CASES / "other.py").read_text()
        line = "extra = ValueObjectFromEntity(other.OrderItem)"
        text = _text(command=line).replace(
            "from protean import", "import other\nfrom protean import", 1
        )
        result = run(tmp_path, {"shop.py": text, "other.py": other}, STRING)

        assert "the module already binds `OrderItemValueObject`" in _left(result, line)
        assert result.has(REWRITTEN)
        assert "sku: str = field(max_length=20)" in _class(
            result, "OrderItemValueObject"
        )

    def test_a_quoted_entity_gives_the_same_class(self, tmp_path):
        result = _swapped(tmp_path, ("Entity(OrderItem)", 'Entity("OrderItem")'))

        assert result.has(REWRITTEN)
        assert "sku: str = field(max_length=20)" in _class(
            result, "OrderItemValueObject"
        )

    def test_an_unknown_entity_is_reported(self, tmp_path):
        result = _swapped(tmp_path, ("Entity(OrderItem)", "Entity(Unknown)"))

        reason = _left(
            result, "items = List(content_type=ValueObjectFromEntity(Unknown))"
        )
        assert "cannot find one class for `Unknown`" in reason

    def test_a_class_that_is_no_entity_is_reported(self, tmp_path):
        result = _swapped(tmp_path, ("Entity(OrderItem)", "Entity(Orders)"))

        reason = _left(
            result, "items = List(content_type=ValueObjectFromEntity(Orders))"
        )
        assert "does not show that `Orders` is an entity" in reason

    @pytest.mark.parametrize(
        ("swap", "reason"),
        [
            (
                ("d = Domain(", "ValueObject = None\nd = Domain("),
                "binds `ValueObject` to a class other than Protean's",
            ),
            (
                (
                    "d = Domain(",
                    "if d:\n    from protean import ValueObject\nd = Domain(",
                ),
                "a conditional import binds `ValueObject`",
            ),
            (
                ("d = Domain(", "from protean.fields import *\nd = Domain("),
                "a `*` import binds `ValueObject` to the old field",
            ),
        ],
    )
    def test_a_module_with_no_base_to_extend_is_reported(self, tmp_path, swap, reason):
        assert reason in _left(_swapped(tmp_path, swap), FIELD)

    def test_the_value_object_field_gives_way_to_the_base(self, tmp_path):
        text = _text(
            command="cost = ValueObject(Cost)\nkept = List(ValueObject(Cost, required=True))"
        )
        text = text.replace("    String,\n", "    String,\n    ValueObject,\n").replace(
            "class Order(",
            "@d.value_object\nclass Cost:\n    pass\n\n\nclass Order(",
            1,
        )
        result = run(tmp_path, {"shop.py": text}, STRING)

        assert result.has("class OrderItemValueObject(ValueObject, domain=d):")
        assert result.has("cost: Cost | None = None")
        assert result.has("kept = List(ValueObjectField(Cost, required=True))")


class TestMovedNames:
    """The written class reads the names of the entity's module in the command's module."""

    SITE = "line = ValueObjectFromEntity(Line, required=True)"

    @staticmethod
    def _run(
        tmp_path: Path,
        *swaps: tuple[str, str, str],
        folder: str = "",
        tree: str = "moved",
    ) -> Result:
        """Rewrite the case in ``tree`` after each ``(module, old, new)`` swap."""
        files = {
            f"{folder}{name}.py": (CASES / tree / f"{name}.py").read_text()
            for name in ("names", "kinds", "use")
        }
        for module, old, new in swaps:
            name = f"{folder}{module}.py"
            assert old in files[name], old
            files[name] = files[name].replace(old, new)
        if folder:
            files[f"{folder}__init__.py"] = ""
        return run(tmp_path, files, STRING)

    def test_types_defaults_and_constants_keep_their_meaning(self, tmp_path):
        result = self._run(tmp_path)

        assert _class(result, "LineValueObject", "use.py")[1:] == [
            "number: str | None = field(max_length=9, min_length=1, default=None)",
            "day: datetime.date | None = None",
            'amount: decimal.Decimal = decimal.Decimal("1.5")',
            "owner: uuid.UUID | None = None",
            "extra: dict[str, Any] = field(default_factory=dict)",
            'mode: str = field(choices=["a", "b"], default="a")',
            "size: Size = Size.SMALL",
            'label: "Label | None" = None',
            "order_name: str = field(default=FIRST, max_length=20)",
            "version: str = pydantic.VERSION",
            "release: str = VERSION",
            "root: str = os.path.sep",
            "made: str = field(default_factory=lambda: str(len(FIRST)))",
        ]
        printed = python("line_defaults.py", tmp_path / "project")
        assert json.loads(printed) == [12, []]

    @pytest.mark.parametrize(
        ("field", "written"),
        [
            (
                """state: 'Literal["new", "old"]' = "new\"""",
                r'state: "Literal[\"new\", \"old\"]" = "new"',
            ),
            (
                """state: 'Literal["new", "old"]' = field(unique=True, max_length=3)""",
                r"""state: "Literal[\"new\", \"old\"] | None" = field(max_length=3, default=None)""",
            ),
            (
                """state: "Literal['new', 'old']" = field(unique=True, max_length=3)""",
                """state: "Literal['new', 'old'] | None" = field(max_length=3, default=None)""",
            ),
        ],
    )
    def test_a_quoted_type_keeps_the_quotes_inside_it(self, tmp_path, field, written):
        result = self._run(
            tmp_path,
            ("names", "from typing import Any", "from typing import Any, Literal"),
            ("names", 'mode: str = field(choices=["a", "b"], default="a")', field),
        )

        assert written in _class(result, "LineValueObject", "use.py")

    def test_a_copied_statement_keeps_its_meaning(self, tmp_path):
        result = self._run(tmp_path, tree="moved_spellings")

        assert _class(result, "LineValueObject", "use.py")[1:] == [
            "number: str | None = field(max_length=9, min_length=1, default=None)",
            r'sizes: "dict[str, \"Size\"] | None" = None',
            "label: (str |",
            "None) = None",
            "limit: int = (LIMIT",
            "+ 1)",
            "total: int = field(default_factory=lambda TOP=TOP, FIRST=FIRST: TOP + len(FIRST))",
            "letters: list[str] = field(default_factory=lambda: [SECOND.upper() for SECOND in SECOND])",
            "nested: list[str] = field(default_factory=lambda: [y for x in [THIRD] for y in x if (n := y)])",
            "text: str = str(1)",
            "code: str = str(1)",
            'raw: bytes = b"1"',
        ]
        printed = python("line_defaults.py", tmp_path / "project")
        assert json.loads(printed) == [9, []]

    def test_a_copied_annotation_made_optional_stays_valid(self, tmp_path):
        result = self._run(tmp_path, tree="moved_spellings")

        assert _class(result, "TagValueObject", "use.py")[1:] == [
            "name: str | None = field(max_length=9, min_length=1, default=None)",
            r'sizes: "list[\"Size\"] | None" = field(min_length=1, default=None)',
            "size: (Size) | None = None",
        ]

    def test_the_strings_of_a_quoted_literal_stay_quoted(self, tmp_path):
        result = self._run(
            tmp_path,
            ("names", "import kinds", "from typing import Literal; import kinds"),
            ("names", 'list["kinds.Size"]\' =', 'Literal["new", "old"]\' ='),
            tree="moved_spellings",
        )

        written = _class(result, "TagValueObject", "use.py")
        assert r'sizes: "Literal[\"new\", \"old\"] | None" = None' in written

    def test_a_renamed_builtin_that_the_module_rebinds_is_reported(self, tmp_path):
        result = self._run(
            tmp_path,
            ("use", "class AddLine", "bytes = None\n\n\nclass AddLine"),
            tree="moved_spellings",
        )

        reason = _left(result, self.SITE, "use.py")
        assert "rebinds `bytes`, which a copied field needs as the builtin" in reason

    def test_a_relative_import_brings_a_name_from_a_package(self, tmp_path):
        result = self._run(
            tmp_path,
            ("names", "import kinds", "from . import kinds"),
            ("use", "from names import", "from .names import"),
            folder="shop/",
        )

        text = result.after["shop/use.py"]
        assert "from .kinds import Size\n" in text
        assert "from .names import FIRST, Label, Line, Order, d\n" in text

    def test_a_relative_import_reaches_the_folder_above(self, tmp_path):
        files = {
            f"shop/{name}.py": (CASES / "moved" / f"{name}.py").read_text()
            for name in ("names", "kinds")
        }
        files["shop/names.py"] = files["shop/names.py"].replace(
            "import kinds", "from . import kinds"
        )
        use = (CASES / "moved" / "use.py").read_text()
        files["shop/app/use.py"] = use.replace("from names", "from ..names")
        files["shop/app/__init__.py"] = files["shop/__init__.py"] = ""

        result = run(tmp_path, files, STRING)

        assert "from ..kinds import Size\n" in result.after["shop/app/use.py"]

    def test_an_absolute_import_starts_at_the_source_folder(self, tmp_path):
        result = self._run(
            tmp_path,
            ("names", "import kinds", "from shop import kinds"),
            ("use", "from names import", "from shop.names import"),
            folder="src/shop/",
        )

        assert "from shop.kinds import Size\n" in result.after["src/shop/use.py"]

    @pytest.mark.parametrize(
        ("field", "written"),
        [
            (
                "mode: (str |\n        None) = None",
                ["mode: (str |", "None) = None"],
            ),
            (
                "mode: (str |\n        int) = field(unique=True, max_length=3)",
                ["mode: (str |", "int) | None = field(max_length=3, default=None)"],
            ),
            (
                'mode: str = ("a"\n        "b")',
                ['mode: str = ("a"', '"b")'],
            ),
        ],
    )
    def test_an_expression_on_several_lines_keeps_its_parentheses(
        self, tmp_path, field, written
    ):
        old = 'mode: str = field(choices=["a", "b"], default="a")'
        result = self._run(tmp_path, ("names", old, field))

        lines = _class(result, "LineValueObject", "use.py")
        start = lines.index(written[0])
        assert lines[start : start + 2] == written

    @pytest.mark.parametrize(
        "factory",
        [
            "lambda FIRST=FIRST: FIRST",
            "lambda *, FIRST=FIRST: (lambda: FIRST)()",
            'lambda: "".join(FIRST for FIRST in FIRST)',
            'lambda: "".join(each for each in FIRST for FIRST in each)',
            "lambda: (lambda FIRST: FIRST)(FIRST)",
            'lambda: (FIRST, (lambda: (FIRST := "inner"))())[0]',
        ],
    )
    def test_a_constant_is_imported_when_a_lambda_binds_its_name_too(
        self, tmp_path, factory
    ):
        result = self._run(
            tmp_path,
            (
                "names",
                "    order_name: str = field(default=FIRST, max_length=20)\n",
                "",
            ),
            ("names", "lambda: str(len(FIRST))", factory),
        )

        written = f"made: str = field(default_factory={factory})"
        assert written in _class(result, "LineValueObject", "use.py")
        assert (
            "from names import FIRST, Label, Line, Order, d\n" in result.after["use.py"]
        )

    @pytest.mark.parametrize(
        "factory",
        [
            "lambda FIRST=1: str(FIRST)",
            "lambda *FIRST, **LAST: str((FIRST, LAST))",
            "lambda: str([FIRST for FIRST in range(2) if FIRST])",
            "lambda: str((FIRST := 1) + FIRST)",
            "lambda: str((lambda each=(FIRST := 1): each)() + FIRST)",
        ],
    )
    def test_a_name_that_only_the_lambda_binds_is_not_imported(self, tmp_path, factory):
        result = self._run(
            tmp_path,
            (
                "names",
                "    order_name: str = field(default=FIRST, max_length=20)\n",
                "",
            ),
            ("names", "lambda: str(len(FIRST))", factory),
        )

        written = f"made: str = field(default_factory={factory})"
        assert written in _class(result, "LineValueObject", "use.py")
        assert "from names import Label, Line, Order, d\n" in result.after["use.py"]

    @pytest.mark.parametrize(
        ("line", "name"),
        [
            ("from builtins import str as Text", "Text"),
            ("import builtins as b", "b.str"),
        ],
    )
    def test_a_builtin_with_another_name_is_written_as_the_builtin(
        self, tmp_path, line, name
    ):
        result = self._run(
            tmp_path,
            ("names", "from decimal import", f"{line}\nfrom decimal import"),
            ("names", "mode: str", f"mode: {name}"),
        )

        written = 'mode: str = field(choices=["a", "b"], default="a")'
        assert written in _class(result, "LineValueObject", "use.py")

    @pytest.mark.parametrize(
        ("line", "field"),
        [
            (
                "from pydantic import VERSION as RELEASE",
                "release: str = RELEASE",
            ),
            (
                "import pydantic as models",
                "version: str = models.VERSION",
            ),
            ("from kinds import Size as Sizes", "size: Sizes = Sizes.SMALL"),
        ],
    )
    def test_an_import_of_the_module_is_used_again(self, tmp_path, line, field):
        result = self._run(tmp_path, ("use", "from names", f"{line}\nfrom names"))

        assert field in _class(result, "LineValueObject", "use.py")

    @pytest.mark.parametrize(
        ("module", "old", "new", "reason"),
        [
            (
                "use",
                "class AddLine",
                "str = None\n\n\nclass AddLine",
                "rebinds `str`, which a copied field needs as the builtin",
            ),
            (
                "use",
                "class AddLine",
                "VERSION = None\n\n\nclass AddLine",
                "a copied field needs `VERSION`, and this module",
            ),
            (
                "use",
                "class AddLine",
                "pydantic = None\n\n\nclass AddLine",
                "a copied field needs `pydantic`, and this module",
            ),
            (
                "use",
                "required=True)\n",
                "required=True)\n\n\nfrom kinds import LIMIT\n",
                "imports that file after the place of the written class",
            ),
            (
                "use",
                "required=True)\n",
                "required=True)\n\n\nimport datetime as dt\n",
                "needs an import that the command would add below it",
            ),
            (
                "use",
                "required=True)\n",
                "required=True)\n\n\nfrom typing import Any\n",
                "needs an import that the command would add below it",
            ),
            (
                "use",
                "required=True)\n",
                "required=True)\n\n\nimport pydantic\n",
                "the module binds `pydantic` after the place of the written class",
            ),
            (
                "names",
                'FIRST = "first"',
                'FIRST, LAST = "first", "last"',
                "cannot read the statement that binds `FIRST`",
            ),
            (
                "names",
                'FIRST = "first"',
                'if d:\n    FIRST = "first"',
                "`FIRST` is not declared at module level",
            ),
            (
                "names",
                'FIRST = "first"',
                'FIRST = "first"\nif d:\n    FIRST = "other"',
                "does not show one meaning for `FIRST`",
            ),
        ],
    )
    def test_a_name_the_class_cannot_read_is_reported(
        self, tmp_path, module, old, new, reason
    ):
        result = self._run(tmp_path, (module, old, new))

        assert reason in _left(result, self.SITE, "use.py")
        assert "LineValueObject" not in result.after["use.py"]

    def test_two_classes_that_need_two_constants_of_one_name_are_told_apart(
        self, tmp_path
    ):
        files = {
            f"{name}.py": (CASES / "one_name" / f"{name}.py").read_text()
            for name in ("boxes", "crates", "use", "nested")
        }
        result = run(tmp_path, files, STRING)

        # The first class takes the name, and the second site keeps its old form.
        assert "size: int = LIMIT" in _class(result, "BoxValueObject", "use.py")
        assert "from boxes import LIMIT, Box, Shelf, d\n" in result.after["use.py"]
        reason = _left(result, "crate = ValueObjectFromEntity(Crate)", "use.py")
        assert "two different things called `LIMIT`" in reason
        assert "CrateValueObject" not in result.after["use.py"]

        # A class and the class nested in it.
        reason = _left(result, "pallet = ValueObjectFromEntity(Pallet)", "nested.py")
        assert "two different things called `LIMIT`" in reason
        assert "PalletValueObject" not in result.after["nested.py"]

    @pytest.mark.parametrize("name", ["datetime", "ValueObject"])
    def test_a_constant_that_takes_the_name_of_another_import_is_reported(
        self, tmp_path, name
    ):
        """A copied constant and the rest of the rewrite never share one name."""
        result = self._run(
            tmp_path,
            ("names", "FIRST", name),
            ("names", "    day: dt.date | None = None\n", ""),
            ("use", "import Command\n", "import Command, Event\n"),
            ("use", "import ValueObject", "import Date, ValueObject"),
            (
                "use",
                "class AddLine",
                "class LineAdded(Event, domain=d, part_of=Order):\n    day = Date()\n\n\nclass AddLine",
            ),
        )

        assert f"two different things called `{name}`" in _left(
            result, self.SITE, "use.py"
        )
        text = result.after["use.py"]
        assert "day: datetime.date | None = None" in text
        assert "import datetime\n" in text
        assert f"import {name}, " not in text

    def test_a_constant_with_the_name_of_a_builtin_is_reported(self, tmp_path):
        result = self._run(tmp_path, ("names", "FIRST", "max"))

        reason = _left(result, self.SITE, "use.py")
        assert "that import would hide Python's `max`" in reason

    def test_a_domain_that_a_copied_default_reads_stays_imported(self, tmp_path):
        """The class form drops ``d`` only when the written class does not read it."""
        result = self._run(
            tmp_path,
            ("names", "lambda: str(len(FIRST))", 'lambda: str(d.config["debug"])'),
            (
                "use",
                "class AddLine(Command, domain=d, part_of=Order)",
                "@d.command(part_of=Order)\nclass AddLine",
            ),
            ("use", "from protean import Command\n", ""),
        )

        assert "class AddLine(Command, part_of=Order):\n" in result.after["use.py"]
        printed = python("line_defaults.py", tmp_path / "project")
        assert json.loads(printed) == [12, []]

    def test_a_constant_bound_below_the_class_is_reported(self, tmp_path):
        result = _shop(
            tmp_path,
            entity="late = Integer(default=lambda: LATER)",
            end="\n\nLATER = 3\n",
        )

        assert "binds `LATER` after the place" in _left(result, FIELD)

    def test_a_field_that_hides_a_constant_of_its_base_is_reported(self, tmp_path):
        result = _swapped(
            tmp_path,
            (
                "class OrderItem(Entity, domain=d, part_of=Order):\n",
                (
                    "LIMIT = 9\n\n\n"
                    "class Item(Entity, domain=d, abstract=True):\n"
                    "    name = String(max_length=LIMIT)\n\n\n"
                    "class OrderItem(Item, domain=d, part_of=Order):\n"
                    "    LIMIT = Integer()\n"
                ),
            ),
        )

        assert "has a field called `LIMIT`" in _left(result, FIELD)


class TestSitesLeft:
    @pytest.mark.parametrize(
        ("line", "reason"),
        [
            (
                "one = List(ValueObjectFromEntity(OrderItem, required=True))",
                "an item type with options needs a shared field type",
            ),
            (
                "one = List(ValueObjectFromEntity)",
                "the pass cannot map this item type",
            ),
            (
                'one: "ValueObjectFromEntity(OrderItem)"',
                "a quoted annotation holds this field call",
            ),
            (
                "one = [ValueObjectFromEntity(OrderItem)]",
                "neither the value of a class field nor the item of a `List` or `Dict` field",
            ),
            (
                "one = ValueObjectFromEntity(OrderItem, pattern='x')",
                "takes no `pattern`",
            ),
        ],
    )
    def test_a_site_with_no_new_form_is_reported(self, tmp_path, line, reason):
        result = _shop(tmp_path, command=line)
        found = result.at(line)

        assert result.has(line)
        code = CODE if "ValueObjectFromEntity(" in line else "OLD_FIELD_FUNCTION"
        assert set(found) == {code}
        assert found[code].startswith("Left unchanged: ")
        assert reason in found[code]
        assert re.search(
            r"^    ValueObjectFromEntity,$|import .*\bValueObjectFromEntity\b",
            result.after["shop.py"],
            re.MULTILINE,
        )

    def test_an_item_of_a_value_object_list_is_reported(self, tmp_path):
        line = "one = ValueObjectList(content_type=ValueObjectFromEntity(OrderItem))"
        text = _text(command=line).replace(
            "    ValueObjectFromEntity,\n",
            "    ValueObjectFromEntity,\n    ValueObjectList,\n",
        )

        assert "nor the item of a `List` or `Dict` field" in _left(
            run(tmp_path, {"shop.py": text}, STRING), line
        )


class TestAssignments:
    IMPORT = (
        "from protean import Aggregate",
        "from protean import value_object_from_entity, Aggregate",
    )

    def _assigned(self, tmp_path: Path, statements: str) -> Result:
        """Rewrite ``shop.py`` with ``statements`` between the entity and the command."""
        return _swapped(
            tmp_path,
            self.IMPORT,
            ("# The command that", f"{statements}\n\n\n# The command that"),
        )

    @pytest.mark.parametrize(
        "call",
        [
            'value_object_from_entity(OrderItem, exclude={"sku"})',
            'value_object_from_entity(OrderItem, "ItemVO", ["sku"])',
            'value_object_from_entity(entity_cls=OrderItem, name="ItemVO", exclude=("sku",))',
        ],
    )
    def test_a_class_takes_the_place_of_the_assignment(self, tmp_path, call):
        result = self._assigned(tmp_path, f"ItemVO = {call}")

        text = result.after["shop.py"]
        assert _class(result, "ItemVO") == [
            "class ItemVO(ValueObject):",
            "id: str | None = None",
            "quantity: int = field(min_value=1, default=1)",
        ]
        assert "value_object_from_entity" not in text
        assert result.exit_code == 0
        assert result.at("ItemVO = ")[CODE] == (
            "class ItemVO(ValueObject):\n"
            "    id: str | None = None\n"
            "    quantity: int = field(min_value=1, default=1)\n"
            f"{LIMITS}"
        )

    def test_two_assignments_keep_two_blank_lines_between_classes(self, tmp_path):
        result = self._assigned(
            tmp_path,
            'A = value_object_from_entity(OrderItem, exclude={"sku", "quantity"})  # first\n'
            'B = value_object_from_entity(OrderItem, exclude={"id", "sku", "quantity"})\n'
            "C = 1",
        )

        assert (
            "\n\n\n"
            "class A(ValueObject):  # first\n"
            "    id: str | None = None\n"
            "\n\n"
            "class B(ValueObject):\n"
            "    pass\n"
            "\n\n"
            "C = 1\n"
        ) in result.after["shop.py"]

    @pytest.mark.parametrize(
        ("statement", "reason"),
        [
            (
                'ItemVO = value_object_from_entity(OrderItem, name="Other")',
                "`name=` gives the class another name than `ItemVO`",
            ),
            (
                "ItemVO = value_object_from_entity(OrderItem, exclude=NAMES)",
                "does not show the names in `exclude=`",
            ),
            (
                "ItemVO = Other = value_object_from_entity(OrderItem)",
                "covers only `<name> = value_object_from_entity(...)`",
            ),
            (
                "ItemVO = value_object_from_entity(*[OrderItem])",
                "cannot read the arguments of this call",
            ),
        ],
    )
    def test_a_call_the_source_does_not_settle_is_reported(
        self, tmp_path, statement, reason
    ):
        result = self._assigned(tmp_path, statement)

        assert reason in _left(result, statement)
        assert result.has("value_object_from_entity,")

    def test_a_name_that_is_bound_twice_is_reported(self, tmp_path):
        line = "ItemVO = value_object_from_entity(OrderItem)"
        result = self._assigned(tmp_path, f"{line}\nItemVO: type = ItemVO")

        assert "another statement binds `ItemVO` too" in _left(result, line)

    def test_a_comment_inside_the_call_is_kept(self, tmp_path):
        result = self._assigned(
            tmp_path, "ItemVO = value_object_from_entity(\n    OrderItem  # each\n)"
        )

        (reason,) = result.at("ItemVO = ").values()
        assert "would lose the comment" in reason
        assert result.has("OrderItem  # each")

    def test_a_call_inside_a_function_is_reported(self, tmp_path):
        line = "return value_object_from_entity(OrderItem)"
        result = self._assigned(tmp_path, f"def build():\n    {line}")

        assert "on lines of its own at module level" in _left(result, line)

    def test_an_assignment_in_a_block_is_reported(self, tmp_path):
        line = "ItemVO = value_object_from_entity(OrderItem)"
        result = self._assigned(tmp_path, f"if True:\n    {line}")

        assert "on lines of its own at module level" in _left(result, line)

    def test_a_comment_below_an_assignment_keeps_two_blank_lines(self, tmp_path):
        result = self._assigned(
            tmp_path,
            'ItemVO = value_object_from_entity(OrderItem, exclude={"sku", "quantity"})\n'
            "# Items end here.",
        )

        assert (
            "class ItemVO(ValueObject):\n"
            "    id: str | None = None\n"
            "\n\n"
            "# Items end here.\n"
        ) in result.after["shop.py"]

    def test_a_field_shares_an_assigned_class_of_the_default_name(self, tmp_path):
        result = self._assigned(
            tmp_path, "OrderItemValueObject = value_object_from_entity(OrderItem)"
        )

        assert result.has(REWRITTEN)
        assert result.after["shop.py"].count("class OrderItemValueObject(") == 1

    def test_a_field_does_not_share_a_class_that_leaves_out_a_field(self, tmp_path):
        result = self._assigned(
            tmp_path,
            'OrderItemValueObject = value_object_from_entity(OrderItem, exclude={"sku"})',
        )

        assert "already binds `OrderItemValueObject`" in _left(result, FIELD)

    def test_the_old_base_name_and_the_function_leave_one_import(self, tmp_path):
        result = _swapped(
            tmp_path,
            (
                "d = Domain(",
                "from protean.core.value_object import BaseValueObject, value_object_from_entity\n\nd = Domain(",
            ),
            (
                "# The command that",
                "class Plain(BaseValueObject, domain=d):\n    pass\n\n\nItemVO = value_object_from_entity(OrderItem)\n\n\n# The command that",
            ),
        )

        assert "protean.core.value_object" not in result.after["shop.py"]
        assert "class ItemVO(ValueObject):\n" in result.after["shop.py"]
        assert result.has("class Plain(ValueObject, domain=d):")

    def test_an_exported_function_keeps_its_import(self, tmp_path):
        result = self._assigned(
            tmp_path,
            '__all__ = ["value_object_from_entity"]\nItemVO = value_object_from_entity(OrderItem)',
        )

        assert "value_object_from_entity," in result.after["shop.py"].split("d = ")[0]
        assert result.has("class ItemVO(ValueObject):")


class TestClassForms:
    def test_a_class_in_the_folder_of_a_domain_is_plain(self, tmp_path):
        result = run(tmp_path, modules(CASES / "folder"), STRING)

        assert result.exit_code == 0, result.output
        module = "shop/commands.py"
        assert result.after[module] == (
            "from protean import Command, ValueObject\n"
            "from shop.items import Order, OrderItem\n"
            "\n\n"
            "class ItemVO(ValueObject):\n"
            "    id: str | None = None\n"
            "    quantity: int | None = None\n"
            "\n\n"
            "class OrderItemValueObject(ValueObject):\n"
            "    id: str | None = None\n"
            "    quantity: int | None = None\n"
            "    price: int | None = None\n"
            "\n\n"
            "class PlaceOrder(Command, part_of=Order):\n"
            "    item: OrderItemValueObject | None = None\n"
        )
        assert result.at("shop.register(ItemVO)", module) == {
            "OLD_REGISTER_IN_FOLDER": "Delete this call. ItemVO gets its domain from its folder."
        }
        loaded = python("load_tree.py", tmp_path / "project", "shop.domain:shop")
        names = {
            name.rpartition(".")[2]
            for _, name in json.loads(loaded.splitlines()[-1])["elements"]
        }
        assert {"ItemVO", "OrderItemValueObject", "PlaceOrder"} <= names

    def test_a_registration_with_options_waits_for_the_next_run(self, tmp_path):
        tree = modules(CASES / "folder")
        module = "shop/commands.py"
        call = "shop.register(ItemVO, abstract=False)"
        tree[module] = tree[module].replace("shop.register(ItemVO)", call)

        result = run(tmp_path, tree, STRING)

        (reason,) = result.at(call, module).values()
        assert "Run the command again to move the options there." in reason
        assert result.has(call, module)
        upgrade(tmp_path / "project")
        again = (tmp_path / "project" / module).read_text()
        assert "class ItemVO(ValueObject, abstract=False):\n" in again

    def test_a_registration_outside_a_folder_stays(self, tmp_path):
        result = _outside(
            tmp_path,
            TestAssignments.IMPORT,
            (
                "# The command that",
                "ItemVO = value_object_from_entity(OrderItem)\nd.register(ItemVO)\n\n\n# The command that",
            ),
        )

        assert result.has("class ItemVO(ValueObject):")
        assert result.has("d.register(ItemVO)")
        assert result.at("d.register(ItemVO)") == {}
        assert "ItemVO" in _written(tmp_path)["names"]

    def test_a_decorated_class_outside_a_folder_gives_its_domain(self, tmp_path):
        result = _outside(tmp_path, DECORATED)

        assert result.has("class OrderItemValueObject(ValueObject, domain=d):")
        assert result.has("class PlaceOrder(Command, domain=d, part_of=Order):")

    def test_a_site_in_a_class_with_an_unsettled_domain_is_reported(self, tmp_path):
        result = _swapped(tmp_path, UNSETTLED, DECORATED)

        found = result.at(FIELD)
        assert result.has(FIELD)
        assert "leaves the declaration of `PlaceOrder`" in found[CODE]
        assert "class OrderItemValueObject" not in result.after["shop.py"]

    def test_a_fixture_registers_the_written_class_once(self, tmp_path):
        result = run(
            tmp_path, {"test_shop.py": (CASES / "fixture_test.py").read_text()}, STRING
        )

        text = result.after["test_shop.py"]
        assert text.count("test_domain.register(OrderItemValueObject)") == 1
        assert (
            "    test_domain.register(PlaceOrder)\n"
            "    test_domain.register(OrderItemValueObject)\n"
        ) in text
        assert "\n\nclass OrderItemValueObject(ValueObject):\n" in text
        project = tmp_path / "project"
        checks = project / "checks"
        checks.mkdir()
        shutil.copyfile(FIXTURES, checks / "conftest.py")
        done = run_tests_in(project, [project / "test_shop.py"], into="checks")
        assert done.returncode == 0, done.stdout + done.stderr
        assert passed_count(done) == 1

    def test_a_site_in_a_class_the_command_leaves_is_reported(self, tmp_path):
        result = _swapped(
            tmp_path,
            (
                "class PlaceOrder(Command, domain=d, part_of=Order)",
                "@d.command(**options)\nclass PlaceOrder",
            ),
        )

        assert "leaves the declaration of `PlaceOrder`" in _left(result, FIELD)

    def test_a_domain_that_a_function_binds_is_reported(self, tmp_path):
        line = "item = ValueObjectFromEntity(OrderItem, description='local')"
        end = f"\n\ndef build(local):\n    class Local(Command, domain=local, part_of=Order):\n        {line}\n"

        assert "binds the domain `local` of `Local`" in _left(
            _shop(tmp_path, end=end), line
        )

    def test_a_class_of_another_domain_is_reported(self, tmp_path):
        line = "item = ValueObjectFromEntity(OrderItem)"
        end = f"\n\ne = Domain(name='e')\n\n\nclass Other(Command, domain=e, part_of=Order):\n    {line}\n"

        assert "joins another domain" in _left(_shop(tmp_path, end=end), line)

    def test_two_spellings_of_one_domain_share_the_class(self, tmp_path):
        line = "item = ValueObjectFromEntity(OrderItem)"
        end = f"\n\n@d.command(part_of=Order)\nclass Other:\n    {line}\n"
        result = _shop(tmp_path, end=end)

        assert result.has("class Other(Command, part_of=Order):")
        assert result.has("item: OrderItemValueObject | None = None")
        assert result.after["shop.py"].count("class OrderItemValueObject(") == 1
        assert result.exit_code == 0

    def test_a_fixture_that_may_give_another_domain_is_reported(self, tmp_path):
        line = "item = ValueObjectFromEntity(OrderItem)"
        end = f"\n\ndef build(other):\n    class Local(Command, part_of=Order):\n        {line}\n\n    other.register(Local)\n"

        assert "joins another domain" in _left(_outside(tmp_path, end=end), line)

    def test_an_aggregate_with_fact_events_keeps_one_class_of_the_name(self, tmp_path):
        result = _swapped(
            tmp_path,
            (
                "class Order(Aggregate, domain=d)",
                "class Order(Aggregate, domain=d, fact_events=True)",
            ),
        )

        assert result.exit_code == 0
        found = _written(tmp_path)
        assert found["names"] == ["OrderItemValueObject"]
        assert found["items"] == ["OrderItemValueObject"]
