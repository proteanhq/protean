"""``protean upgrade`` rewrites embedded value objects, associations and references."""

import json
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from tests.support import removed_fields
from tests.support.upgrade_cases import Result, case
from tests.support.upgrade_cases import modules as _modules
from tests.support.upgrade_cases import python as _python
from tests.support.upgrade_cases import run as _run
from tests.support.upgrade_roles import INTEGER, STRING, UUID, upgrade

TREES = Path(__file__).parents[1] / "support" / "upgrade_trees"
OLD = TREES / "associations_old"
EXPECTED = TREES / "associations_expected"
# The registry of ``OLD`` and the rows it stored, recorded on a release that still
# accepts ``referenced_as``.
OLD_ELEMENTS = TREES / "associations_elements.json"
OLD_ROWS = TREES / "associations_rows.sql"
CASES = TREES / "association_cases"


def _case(name: str, **slots: str) -> str:
    return case(CASES / name, **slots)


def _shop(
    tmp_path: Path, name: str, config: str | None = STRING, **slots: str
) -> Result:
    return _run(tmp_path, {"shop.py": _case(name, **slots)}, config)


def _followed(tmp_path: Path, imported: str, code: str) -> Result:
    """Rewrite a project whose parent class takes its identifier from other names."""
    modules = _modules(CASES / "followed")
    modules["shop.py"] = _case("followed/shop.py", imported=imported, code=code)
    return _run(tmp_path, modules, STRING)


def _imports(tmp_path: Path, text: str, *launcher: str) -> None:
    """Import a rewritten module in a fresh process and initialize its domain.

    ``launcher`` is a script that runs the module in place of Python.
    """
    path = tmp_path / "rewritten.py"
    path.write_text(f"{text}\n\nd.init(traverse=False)\n")
    done = subprocess.run(
        [sys.executable, *launcher, str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr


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
        assert len(_modules(tree)) == 8
        assert _modules(tree) == _modules(EXPECTED)

    def test_a_second_run_changes_no_file(self, tree):
        upgrade(tree)
        once = _modules(tree)

        again = upgrade(tree)

        assert again.stdout.splitlines() == [
            "0 file(s) rewritten, 0 form(s) left unchanged"
        ]
        assert _modules(tree) == once

    def test_check_lists_each_form_and_changes_no_file(self, tree):
        result = upgrade("--check", tree, "--format", "json")

        listed = {
            tuple(entry["element"].split("/shop/")[1].split(":"))
            for entry in json.loads(result.stdout)
            if entry["code"] == "OLD_FIELD_FUNCTION"
        }
        forms = (
            "ValueObject(",
            "ValueObjectField(",
            "HasMany(",
            "HasOne(",
            "Reference(",
        )
        expected = {
            (path.name, str(number))
            for path in (OLD / "shop").glob("*.py")
            for number, line in enumerate(path.read_text().splitlines(), 1)
            if any(form in line for form in forms)
        }
        assert result.exit_code == 1
        assert len(expected) == 26
        assert expected <= listed
        assert _modules(tree) == _modules(OLD)

    def test_the_rewritten_domain_registers_the_same_elements(self, tree):
        upgrade(tree)

        old = json.loads(OLD_ELEMENTS.read_text())
        printed = _python("load_tree.py", tree, "shop.domain:shop")
        new = json.loads(printed.splitlines()[-1])

        assert "HasMany(" not in (tree / "shop" / "books.py").read_text()
        assert ["ENTITY", "shop.comments.Comment"] in old
        assert new["elements"] == old

    @pytest.mark.parametrize(
        "order", [("books.py", "comments.py"), ("comments.py", "books.py")]
    )
    def test_the_files_of_a_pair_can_run_one_at_a_time(self, tree, order):
        for name in order:
            result = upgrade(tree / "shop" / name)
            assert result.exit_code == 0, result.stdout

        for name in order:
            expected = (EXPECTED / "shop" / name).read_text()
            assert (tree / "shop" / name).read_text() == expected

    @pytest.mark.sqlite
    def test_stored_children_load_through_the_rewritten_classes(self, tree, tmp_path):
        database = tmp_path / "shop.db"
        with closing(sqlite3.connect(database)) as connection:
            connection.executescript(OLD_ROWS.read_text())
        upgrade(tree)

        assert 'via="book_isbn"' in (tree / "shop" / "books.py").read_text()
        output = _python("child_rows.py", tree, database)

        assert json.loads(output.splitlines()[-1]) == {
            "111.comments": ["Good", "Long"],
            "111.reviews": ["Review of 111"],
            "222.comments": ["Short"],
            "222.reviews": ["Review of 222"],
            "items": ["ink", "pen"],
            "parcels": ["2kg"],
            "billing": ["Main"],
            "payer": ["c-1"],
            "posts": ["Out"],
            "drafts": ["Waiting"],
        }


class TestValueObjects:
    @pytest.mark.parametrize(
        ("old", "new"),
        [
            ("a = ValueObject(Address)", "a: Address | None = None"),
            ("a = ValueObject(Address, required=True)", "a: Address"),
            ("a: ValueObject(Address)", "a: Address | None = None"),
            ("a: Address = ValueObject(Address)", "a: Address | None = None"),
            ('a = ValueObject("Address")', 'a: "Address | None" = None'),
            ('a = ValueObject("Address", required=True)', 'a: "Address"'),
            (
                "a = ValueObject(value_object_cls=Address, description='Home')",
                "a: Address | None = field(description='Home', default=None)",
            ),
            (
                "a = ValueObject(Address, default=lambda: Address(street='x'))",
                "a: Address = field(default_factory=lambda: Address(street='x'))",
            ),
            (
                "a = List(content_type=ValueObject(Address))",
                "a: list[Address] = field(default_factory=list)",
            ),
            (
                "a = List(ValueObject(Address))",
                "a: list[Address] = field(default_factory=list)",
            ),
            (
                'a = List(ValueObject("Address"))',
                'a: list["Address"] = field(default_factory=list)',
            ),
            (
                "a = Dict(value_type=ValueObject(Address))",
                "a: dict[str, Address] = field(default_factory=dict)",
            ),
            (
                "a = Dict(ValueObject(Address))",
                "a: dict[str, Address] = field(default_factory=dict)",
            ),
        ],
    )
    def test_the_value_object_is_named_in_the_annotation(self, tmp_path, old, new):
        result = _shop(tmp_path, "value_object.py", field=old)

        assert result.exit_code == 0, result.output
        assert result.has(new), result.after["shop.py"]
        assert set(result.at(old)) == {"OLD_FIELD_FUNCTION"}
        assert "class Address(ValueObject):" in result.after["shop.py"]
        assert "EmbeddedValueObject" not in result.after["shop.py"]
        _imports(tmp_path, result.after["shop.py"])

    @pytest.mark.parametrize(
        ("old", "new", "refused"),
        [
            (
                "a = List(content_type=ValueObject(Address), required=True)",
                "a: list[Address]",
                "`[]`",
            ),
            (
                "a = Dict(value_type=ValueObject(Address), required=True)",
                "a: dict[str, Address]",
                "`{}`",
            ),
        ],
    )
    def test_a_required_collection_refuses_an_empty_value(
        self, tmp_path, old, new, refused
    ):
        result = _shop(tmp_path, "value_object.py", field=old)

        assert result.has(new)
        found = result.at(old)
        assert set(found) == {"OLD_FIELD_FUNCTION", "FIELD_REFUSES_EMPTY"}
        assert found["FIELD_REFUSES_EMPTY"].startswith(
            f"The new form refuses {refused}. "
        )

    @pytest.mark.parametrize(
        ("old", "reason"),
        [
            ("a = ValueObject(Missing)", "cannot find one class for `Missing`"),
            ('a = ValueObject("shop.Address")', "holds a class name with no path"),
            ("a = ValueObject(Customer)", "`Customer` is an aggregate"),
            ("a = ValueObject(Plain)", "does not state the element kind of `Plain`"),
            ("a = ValueObject(Line)", "needs a class of kind `ValueObject`"),
            ("a = ValueObject()", "cannot read the class"),
            ("a = ValueObject(*[Address])", "unpacks arguments with `*`"),
            ("a = ValueObject(Address, choices=[1])", "takes no `choices`"),
            ("a = ValueObject(Address, identifier=True)", "cannot be an identifier"),
            ("a = List(ValueObject)", "cannot map this item type"),
            ("a = List(ValueObject(Address, required=True))", "with options"),
            ("a = List(ValueObject(Address), choices=[1])", "takes no `choices`"),
            ("a = List(ValueObject(Customer))", "`Customer` is an aggregate"),
            ("a = List(HasMany(Line))", "no form for a list of this field"),
            ("a = Dict(value_type=String())", "takes a value object as its value"),
            ("a = Dict(ValueObject(Missing))", "cannot find one class"),
            ("a = Dict(ValueObject)", "cannot map this item type"),
        ],
    )
    def test_a_field_with_no_new_form_is_left(self, tmp_path, old, reason):
        result = _shop(tmp_path, "value_object_left.py", field=old)

        assert result.exit_code == 1
        assert reason in result.left(old)

    def test_the_alias_covers_only_the_call_that_stays(self, tmp_path):
        result = _shop(
            tmp_path,
            "value_object.py",
            field="kept = ValueObject(Missing)\nhome = ValueObject(Address)",
        )

        text = result.after["shop.py"]
        assert result.has("kept = EmbeddedValueObject(Missing)")
        assert result.has("home: Address | None = None")
        assert "ValueObject as EmbeddedValueObject" in text

    def test_an_import_with_no_use_goes_when_the_base_takes_its_name(self, tmp_path):
        result = _shop(tmp_path, "value_object_unused.py", use="")

        text = result.after["shop.py"]
        assert "class Address(ValueObject):" in text
        assert "protean.fields" not in text
        _imports(tmp_path, text)

    def test_a_use_that_is_no_call_takes_the_alias(self, tmp_path):
        result = _shop(tmp_path, "value_object_unused.py", use="KIND = ValueObject")

        reason = result.left("KIND = ValueObject")
        assert "still reads the removed `ValueObject` field" in reason
        assert result.exit_code == 1
        assert result.has("KIND = EmbeddedValueObject")
        assert result.has(
            "from protean.fields import ValueObject as EmbeddedValueObject"
        )

    @pytest.mark.parametrize(
        ("imported", "use"),
        [
            ("from protean import fields", "KIND = fields.ValueObject"),
            ("from protean.fields import ValueObject as VO", "KIND = {'a': VO}"),
        ],
    )
    def test_a_use_that_is_no_call_is_listed_with_no_value_object_class(
        self, tmp_path, imported, use
    ):
        text = f"{imported}\n\n{use}\n"

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert set(result.at(use)) == {"OLD_FIELD_FUNCTION"}
        assert result.exit_code == 1
        assert result.after["shop.py"] == text

    @pytest.mark.parametrize(
        ("imported", "base"),
        [
            ("from protean.fields import ValueObject as VO", "VO"),
            ("from protean.fields import ValueObject", "ValueObject"),
            ("from protean.fields import *", "ValueObject"),
            ("from protean import fields", "fields.ValueObject"),
        ],
    )
    def test_a_class_that_extends_the_field_is_listed(self, tmp_path, imported, base):
        line = f"class CustomField({base}):"
        text = f"{imported}\n\n\n{line}\n    pass\n"

        result = _run(tmp_path, {"shop.py": text}, STRING)

        reason = result.at(line)["OLD_FIELD_FUNCTION"]
        assert "this class extends the removed `ValueObject` field" in reason
        assert result.exit_code == 1

    @pytest.mark.parametrize(
        "call",
        [
            "String(required=True, error_messages={'required': VO.__name__})",
            "String(required=True, error_messages={'required': str(VO(Address))})",
            "List(content_type=VO(Address), description=VO.__name__)",
            "VO(Address, description=VO.__name__)",
        ],
    )
    def test_a_read_that_the_rewrite_of_a_field_copies_is_listed(self, tmp_path, call):
        text = _case("value_object_import.py", imported="", home=f"a = {call}")
        imports = "from protean.fields import List, String, ValueObject as VO\n"

        result = _run(tmp_path, {"shop.py": imports + text}, STRING)

        assert not result.has(f"a = {call}")
        assert "ValueObject as VO" in result.after["shop.py"]
        listed = [entry for entry in result.findings if entry["detail"] == "VO"]
        assert [entry["code"] for entry in listed] == ["OLD_FIELD_FUNCTION"]
        assert "still reads the removed" in listed[0]["remediation"]
        assert result.exit_code == 1

    def test_the_base_named_without_a_call_is_not_listed(self, tmp_path):
        text = "from protean import ValueObject\n\nKIND = ValueObject\n"

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.findings == []
        assert result.exit_code == 0

    @pytest.mark.parametrize(
        "text",
        [
            "from protean import *\nfrom protean.fields import *\n\nKIND = ValueObject\n",
            "from protean.fields import *\nfrom protean import *\n\nKIND = ValueObject\n",
            "from protean import *\nfrom protean.fields import *\n\n\nclass Money(ValueObject):\n    pass\n",
            "from protean.fields import *\nfrom shop.base import *\n\n\nclass Money(ValueObject):\n    pass\n",
            "from protean.fields import *\nfrom .fields import *\n\nKIND = ValueObject\n",
        ],
    )
    def test_a_name_that_can_be_the_base_is_not_listed(self, tmp_path, text):
        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.findings == []
        assert result.exit_code == 0

    def test_a_field_star_import_alone_is_listed(self, tmp_path):
        text = "from protean.fields import *\n\nKIND = ValueObject\n"

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert "OLD_FIELD_FUNCTION" in result.at("KIND = ValueObject")
        assert result.exit_code == 1

    @pytest.mark.parametrize(
        "call",
        [
            "ValueObjectList(content_type=ValueObject(Address))",
            "ValueObjectList(ValueObject(value_object_cls=Address), required=True)",
        ],
    )
    def test_a_value_object_list_is_listed_as_left(self, tmp_path, call):
        text = _case("value_object_import.py", imported="", home=f"a = {call}")
        imports = "from protean.fields import ValueObject, ValueObjectList\n"

        result = _run(tmp_path, {"shop.py": imports + text}, STRING)

        reason = result.at(f"a = {call}")["OLD_FIELD_FUNCTION"]
        assert reason.startswith("Left unchanged: `ValueObjectList` no longer holds")
        assert "`list[Address] = field(default_factory=list)`" in reason
        assert result.exit_code == 1

    def test_a_value_object_list_of_plain_values_is_not_listed(self, tmp_path):
        text = _case(
            "value_object_import.py",
            imported="from protean.fields import ValueObjectList",
            home="a = ValueObjectList(content_type=str)",
        )

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.exit_code == 0
        assert result.has("a = ValueObjectList(content_type=str)")

    @pytest.mark.parametrize(
        ("imported", "call"),
        [
            ("from protean.fields import ValueObject", "ValueObject"),
            ("from protean.fields.basic import ValueObject", "ValueObject"),
            ("from protean.fields.embedded import ValueObject", "ValueObject"),
            ("from protean.fields import ValueObject as VO", "VO"),
            ("from protean import fields", "fields.ValueObject"),
            ("import protean.fields.embedded as emb", "emb.ValueObject"),
        ],
    )
    def test_each_import_style_is_read(self, tmp_path, imported, call):
        result = _shop(
            tmp_path,
            "value_object_import.py",
            None,
            imported=imported,
            home=f"home = {call}(Address)",
        )

        assert result.exit_code == 0, result.output
        assert result.has("home: Address | None = None")
        if imported.startswith("from protean.fields"):
            assert imported not in result.after["shop.py"]
        _imports(tmp_path, result.after["shop.py"])


ITEMS = 'items = HasMany("Item")'


class TestAssociations:
    @pytest.mark.parametrize(
        ("old", "new"),
        [
            ("a = HasMany(Item)", "a: list[Item] = field(default_factory=list)"),
            ("a: HasMany(Item)", "a: list[Item] = field(default_factory=list)"),
            (
                "a: list[Item] = HasMany(Item)",
                "a: list[Item] = field(default_factory=list)",
            ),
            ("a = HasOne(Item)", "a: Item | None = None"),
            ('a = HasOne("Item")', 'a: "Item | None" = None'),
            ("a = HasOne(Item, required=True)", "a: Item | None = None"),
            ("a = HasOne(Item, via=None)", "a: Item | None = None"),
            ("a = HasOne(Item, referenced_as='ref')", "a: Item | None = None"),
            ("a = HasOne(Item, referenced_as=d)", "a: Item | None = None"),
            (
                "a = HasMany(Item, referenced_as='ref')",
                "a: list[Item] = field(default_factory=list)",
            ),
            ('a = HasOne(Item, via="order_id")', "a: Item | None = None"),
            (
                'a = HasOne("Item", via="project_ref")',
                'a: "Item | None" = field(via="project_ref", default=None)',
            ),
            (
                'a = HasMany(to_cls="Item", via="ref", description="Lines")',
                'a: list["Item"] = field(description="Lines", via="ref", default_factory=list)',
            ),
        ],
    )
    def test_the_child_is_named_in_the_annotation(self, tmp_path, old, new):
        result = _shop(tmp_path, "child_first.py", field=old)

        assert result.exit_code == 0, result.output
        assert result.has(new), result.after["shop.py"]
        assert set(result.at(old)) == {"OLD_FIELD_FUNCTION"}
        _imports(tmp_path, result.after["shop.py"])

    def test_a_link_name_that_the_file_cannot_encode_is_escaped(self, tmp_path):
        text = _case("child_first.py", field='a = HasOne("Item", via="\\u6f22")')

        result = _run(tmp_path, {"shop.py": f"# coding: latin-1\n{text}"}, STRING)

        assert result.has('a: "Item | None" = field(via="\\u6f22", default=None)')

    @pytest.mark.parametrize(
        ("old", "reason"),
        [
            ('a = HasMany("Missing")', 'cannot find one class for `"Missing"`'),
            ('a = HasMany("shop.Item")', "holds a class name with no path"),
            ("a = HasOne(Customer)", "`Customer` is an aggregate"),
            ("a = HasMany(Address)", "needs a class of kind `Entity`"),
            ("a = HasMany(Item, default=[])", "takes no `default`"),
            ("a = HasMany(Item, colour=1)", "takes no `colour`"),
            ("a = HasMany(Item, identifier=True)", "takes no `identifier`"),
            ("a = HasOne(Item, max_length=2)", "takes no `max_length`"),
            ("a = HasMany(Item, error_messages={'invalid': 'x'})", "`invalid`"),
            ("a = HasMany(Item, error_messages={'required': 'x'})", "`required`"),
            ("a = HasMany(Item, via=NAME)", "`via` is not a string literal"),
            ('a = HasMany(Item, via="a__b")', "refuses `a__b` as `via`"),
            ('a = HasMany(Item, via="order")', "refuses `order` as `via`"),
            ('a = HasMany(Item, via="state_")', "refuses `state_` as `via`"),
            ('a = HasMany(Item, via="to_dict")', "refuses `to_dict` as `via`"),
            ('a = HasMany(Item, via="id")', "`Item` already has that name"),
            ("a = HasMany(Item, **{})", "unpacks arguments with `**`"),
            ("a = b = HasMany(Item)", "outside a class field statement"),
            ("a = HasMany(Item), HasOne(Item)", ""),
        ],
    )
    def test_an_association_with_no_new_form_is_left(self, tmp_path, old, reason):
        result = _shop(tmp_path, "association_left.py", field=old)

        assert result.exit_code == 1
        if reason:
            assert reason in result.left(old)
        assert result.has(old)

    def test_a_count_limit_on_a_list_is_kept(self, tmp_path):
        result = _shop(
            tmp_path,
            "pair.py",
            items='items = HasMany("Item", max_length=3)',
            link="",
        )

        assert result.has(
            'items: list["Item"] = field(max_length=3, default_factory=list)'
        )

    def test_referenced_as_on_the_identifier_names_the_link(self, tmp_path):
        result = _shop(tmp_path, "identifier_renamed.py")

        assert result.has(
            'hops: list["Hop"] = field(via="http_route_code", default_factory=list)'
        )
        assert "Reference(" not in result.after["shop.py"]
        assert (
            "class Hop(Entity, part_of=HTTPRoute):\n    pass" in result.after["shop.py"]
        )

    def test_an_inherited_identifier_names_the_link(self, tmp_path):
        result = _shop(tmp_path, "identifier_inherited.py")

        assert result.has(
            'notes: list["Note"] = field(via="book_code", default_factory=list)'
        )

    def test_two_links_with_other_names_are_left_on_both_sides(self, tmp_path):
        result = _shop(tmp_path, "links_mismatched.py")

        lines = result.before["shop.py"].splitlines()
        number = next(n for n, text in enumerate(lines, 1) if "book = " in text)
        assert f"shop.py:{number}, which the command" in result.left("comments = ")
        reason = result.left("book = ")
        assert "stores the link under `isbn`, and `Book` reads `book_isbn`" in reason
        assert "changes together with `OrderItem.owner`" in result.left("items = ")
        assert "names the parent object `order`" in result.left("owner = ")

    def test_a_link_field_is_deleted_and_reported(self, tmp_path):
        result = _shop(tmp_path, "link_field.py")

        found = result.at("author_uuid = ")
        assert set(found) == {"OLD_FIELD_FUNCTION"}
        assert found["OLD_FIELD_FUNCTION"].startswith("Delete this line. ")
        assert "author_uuid" not in result.after["shop.py"].split("class BlogPost")[1]
        assert result.has(
            'posts: list["BlogPost"] = field(via="author_uuid", default_factory=list)'
        )
        _imports(tmp_path, result.after["shop.py"])

    def test_a_plain_annotated_link_is_deleted_too(self, tmp_path):
        result = _shop(
            tmp_path, "pair.py", items=ITEMS, link="order_id: str | None = None"
        )

        assert set(result.at("order_id: ")) == {"OLD_FIELD_FUNCTION"}
        assert "order_id" not in result.after["shop.py"]
        _imports(tmp_path, result.after["shop.py"])

    @pytest.mark.parametrize(
        ("link", "reason"),
        [
            ("order = Reference(Order, **{})", "unpacks arguments"),
            ("order = Reference(Order, referenced_as=NAME)", "not a string literal"),
            (
                "order = Reference(Order, identifier=True)",
                "is the identifier of `Item`",
            ),
            ("order_id = String(identifier=True, max_length=5)", "is the identifier"),
            ("order_id: str = field(identifier=True, max_length=5)", ""),
            ("order_id = other = String(max_length=5)", ""),
            ("order, order_id = Reference(Order), String()", ""),
            ("order = Reference(Order)\nother = order", ""),
            ("order_id = String(max_length=5)\ndef name(self, x=order_id): ...", ""),
        ],
    )
    def test_a_link_that_must_stay_keeps_the_parent_field(self, tmp_path, link, reason):
        result = _shop(tmp_path, "pair.py", items=ITEMS, link=link)

        assert result.exit_code == 1
        assert result.left("items = ")
        assert all(result.has(line) for line in link.splitlines())
        if reason:
            assert reason in result.left(link)

    @pytest.mark.parametrize(
        "clash",
        [
            "order = String(max_length=5)",
            "def order(self): ...",
            "order_id = 4",
            "from os import path as order_id",
            "order_id: ClassVar[str] = 'x'",
            "order_id: 'ClassVar[str]' = 'x'",
        ],
    )
    def test_a_child_that_uses_a_link_name_keeps_the_parent_field(
        self, tmp_path, clash
    ):
        result = _shop(tmp_path, "pair.py", items=ITEMS, link=clash)

        assert "already has that name" in result.left("items = ")

    @pytest.mark.parametrize(
        "many", ['HasMany("Item", colour=1)', 'HasMany("Item", via="a__b")']
    )
    def test_a_parent_field_that_stays_keeps_the_link(self, tmp_path, many):
        result = _shop(
            tmp_path,
            "pair.py",
            items=f"items = {many}",
            link='order = Reference(Order, referenced_as="a__b")',
        )

        result.left("items = ")
        result.left("order = ")

    @pytest.mark.parametrize(
        ("name", "reason"),
        [
            ("order", "`Linked` declares a `Reference` to `Order`"),
            ("owner", "`Linked` declares a `Reference` to `Order`"),
        ],
    )
    def test_a_link_in_a_base_of_the_child_is_left_on_both_sides(
        self, tmp_path, name, reason
    ):
        result = _shop(tmp_path, "link_in_base.py", link=f"{name} = Reference(Order)")

        assert reason in result.left("items = ")
        assert "`Item` is a child of `Order`" in result.left(f"{name} = ")

    @pytest.mark.parametrize(
        ("via", "statement", "name"),
        [
            ("oref", "def oref(self): ...", "oref"),
            ("oref", "def order(self): ...", "order"),
            ("oref", "def order_id(self): ...", "order_id"),
            ("oref", "oref = String(max_length=5)", "oref"),
        ],
    )
    def test_a_name_in_a_base_of_the_child_keeps_the_parent_field(
        self, tmp_path, via, statement, name
    ):
        text = _case("link_in_base.py", link=statement).replace(
            'HasMany("Item")', f'HasMany("Item", via="{via}")'
        )

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert f"Rename `Linked.{name}`" in result.left("items = ")
        again = upgrade(tmp_path / "project")
        assert again.exit_code == 1
        assert (tmp_path / "project/shop.py").read_text() == result.after["shop.py"]

    def test_an_index_of_a_class_that_extends_the_child_keeps_the_link(self, tmp_path):
        text = _case("special_item.py").replace(
            "specials = HasMany",
            'items_too = HasMany("Item", via="oref")\n    specials = HasMany',
        )
        text = text.replace(
            "sku = String", "oref = String(max_length=5)\n    sku = String", 1
        )
        text = text.replace(
            "@d.entity(part_of=Order)\nclass Special",
            '@d.entity(part_of=Order, indexes=[Index("oref")])\nclass Special',
        ).replace("import Domain", "import Domain, Index")

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert "Name `order_id` in the index" in result.left("oref = ")
        assert "changes together with `Item.oref`" in result.left("items_too = ")

    @pytest.mark.parametrize(("index", "left"), [("oref", True), ("label", False)])
    def test_an_index_of_an_extending_class_with_no_field_of_the_parent(
        self, tmp_path, index, left
    ):
        text = _case("special_item.py").replace(
            'specials = HasMany("Special")', 'items_too = HasMany("Item", via="oref")'
        )
        text = text.replace(
            "sku = String", "oref = String(max_length=5)\n    sku = String", 1
        )
        text = text.replace(
            "@d.entity(part_of=Order)\nclass Special",
            f'@d.entity(part_of=Order, indexes=[Index("{index}")])\nclass Special',
        ).replace("import Domain", "import Domain, Index")

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.has("oref = String(max_length=5)") == left
        if left:
            assert "an index names `oref`" in result.left("oref = ")
        else:
            assert result.has(
                'items_too: list["Item"] = field(via="oref", default_factory=list)'
            )

    @pytest.mark.parametrize(
        ("via", "specials", "index", "named"),
        [
            ("order_id", 'HasMany("Special", via="oref")', "order_id", "order_code"),
            ("order_id", 'HasMany("Special", via="oref")', "order_code", None),
            ("order_id", None, "order_id", "order_code"),
            ("order_id", None, "order_code", None),
            (
                "order_code",
                'HasMany("Special", via="order_id")',
                "order_code",
                "order_id",
            ),
            ("order_code", 'HasMany("Special", via="oref")', "order_code", None),
            ("order_code", None, "order_code", None),
        ],
    )
    def test_an_index_of_an_extending_class_names_the_link_that_the_class_gets(
        self, tmp_path, via, specials, index, named
    ):
        """``Order`` holds ``Item`` once, and ``Special`` through another link or not at all."""
        link = f"{via} = String(max_length=5)"
        text = _case("special_item.py").replace(
            'items = HasMany("Item")',
            f'code = String(identifier=True, max_length=5)\n    items = HasMany("Item", via="{via}")',
        )
        held = f"    specials = {specials}\n" if specials else ""
        text = text.replace('    specials = HasMany("Special")\n', held)
        text = text.replace("order = Reference(Order)", link)
        text = text.replace(
            "@d.entity(part_of=Order)\nclass Special",
            f'@d.entity(part_of=Order, indexes=[Index("{index}")])\nclass Special',
        ).replace("import Domain", "import Domain, Index")

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.has(link) == (named is not None)
        if named is None:
            _imports(tmp_path, result.after["shop.py"])
        else:
            assert f"Name `{named}` in the index" in result.left(f"{via} = ")

    @pytest.mark.parametrize("index", ["lead_ref", "backup_ref"])
    def test_an_index_of_an_extending_class_with_two_links_names_either(
        self, tmp_path, index
    ):
        text = _case("special_item.py").replace(
            'items = HasMany("Item")',
            'items = HasMany("Item", via="lead_ref")\n    items_too = HasMany("Item", via="backup_ref")',
        )
        text = text.replace(
            'specials = HasMany("Special")',
            'specials = HasMany("Special", via="lead_ref")\n    specials_too = HasMany("Special", via="backup_ref")',
        )
        text = text.replace(
            "order = Reference(Order)",
            "lead_ref = String(max_length=5)\n    backup_ref = String(max_length=5)",
        )
        text = text.replace(
            "@d.entity(part_of=Order)\nclass Special",
            f'@d.entity(part_of=Order, indexes=[Index("{index}")])\nclass Special',
        ).replace("import Domain", "import Domain, Index")

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert not result.has(f"{index} = String(max_length=5)")
        _imports(tmp_path, result.after["shop.py"])

    @pytest.mark.parametrize(
        ("second", "left"),
        [
            ('extras = HasMany("Item")', False),
            ('if True:\n        extras = HasMany("Item")', True),
        ],
    )
    def test_a_second_field_in_an_if_block_does_not_free_an_indexed_link(
        self, tmp_path, second, left
    ):
        text = _case("special_item.py").replace(
            'specials = HasMany("Special")',
            f'items_too = HasMany("Item", via="oref")\n    {second}',
        )
        text = text.replace('    items = HasMany("Item")\n', "")
        text = text.replace(
            "sku = String", "oref = String(max_length=5)\n    sku = String", 1
        )
        text = text.replace(
            "@d.entity(part_of=Order)\nclass Item",
            '@d.entity(part_of=Order, indexes=[Index("oref")])\nclass Item',
        ).replace("import Domain", "import Domain, Index")

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.has("oref = String(max_length=5)") == left
        if left:
            assert "Name `order_id` in the index" in result.left("oref = ")

    def test_a_link_to_an_unsettled_identifier_is_left(self, tmp_path):
        result = _shop(tmp_path, "identifier_unsettled.py")

        unsettled = "does not settle the identifier of `Order`"
        assert "changes together with `Item.order`" in result.left("items = ")
        assert unsettled in result.left("order = ")
        assert unsettled in result.left("about = ")

    def test_a_child_named_outside_an_element_adds_no_link(self, tmp_path):
        result = _shop(tmp_path, "printer.py")

        assert result.exit_code == 0, result.output
        assert result.has("printer_id: str | None = field(max_length=5, default=None)")

    def test_two_fields_that_read_one_link_are_left(self, tmp_path):
        result = _shop(tmp_path, "link_shared.py")

        assert "read the same link `order_id`" in result.left("items = ")
        assert "read the same link `order_id`" in result.left("extras = ")
        assert "changes together with" in result.left("order = ")

    @pytest.mark.parametrize(
        "reader",
        [
            "other = order_id",
            "def other(self, value: order_id): return value",
            "def other(self) -> order_id: return self",
            "async def other(self) -> order_id: return self",
            "def other[T: order_id](self, value: T): return value",
        ],
    )
    def test_a_deleted_name_that_the_class_body_reads_is_left(self, tmp_path, reader):
        link = f"order_id = String(max_length=5)\n{reader}"

        result = _shop(tmp_path, "pair.py", items=ITEMS, link=link)

        assert "reads `order_id`, which the rewrite deletes" in result.left("order_id")

    def test_a_method_can_read_a_deleted_name(self, tmp_path):
        link = "order = Reference(Order)\ndef name(self): order = self; return order"

        result = _shop(tmp_path, "pair.py", items=ITEMS, link=link)

        assert result.exit_code == 0, result.output
        assert not result.has("order = Reference(Order)")

    @pytest.mark.parametrize(
        "second",
        [
            'if True:\n    main = HasOne("Item")',
            "main = MAIN",
            'main = HasOne("shop.Item")',
            'main = HasOne("Item", via="order_id")',
        ],
    )
    def test_a_second_field_on_the_link_keeps_both(self, tmp_path, second):
        result = _shop(tmp_path, "second_field.py", second=second)

        assert "`Order.main`" in result.left("items = ")
        assert result.has(second.splitlines()[-1].strip())
        assert result.has("order = Reference(Order)")

    @pytest.mark.parametrize(
        "second",
        [
            'if True:\n    main = HasOne("Other")',
            'if True:\n    main = HasOne("Item", via="order_ref")',
            'main = HasOne("shop.Other")',
        ],
    )
    def test_a_second_field_on_another_link_stops_nothing(self, tmp_path, second):
        result = _shop(tmp_path, "second_field.py", second=second)

        assert result.has('items: list["Item"] = field(default_factory=list)')
        assert not result.has("order = Reference(Order)")

    def test_children_that_extend_one_another_change_in_one_run(self, tmp_path):
        result = _shop(tmp_path, "special_item.py")

        assert result.exit_code == 0, result.output
        assert result.has('items: list["Item"] = field(default_factory=list)')
        assert result.has('specials: list["Special"] = field(default_factory=list)')
        assert "Reference" not in result.after["shop.py"]
        _imports(tmp_path, result.after["shop.py"])
        again = upgrade(tmp_path / "project")
        assert again.stdout.startswith("0 file(s) rewritten")

    def test_a_quoted_name_under_an_import_alias_is_left(self, tmp_path):
        result = _run(tmp_path, _modules(CASES / "quoted_alias"))

        assert '`"Item"` is an import alias' in result.left("items = ")
        assert result.has(
            "order_id: str | None = field(max_length=5, default=None)", "other.py"
        )

    def test_a_value_object_keeps_a_field_with_the_link_name(self, tmp_path):
        result = _shop(tmp_path, "value_object_link.py")

        assert result.has("order_id: str | None = field(max_length=5, default=None)")

    def test_a_new_field_that_unpacks_options_keeps_the_reference(self, tmp_path):
        result = _shop(tmp_path, "new_form_unpacked.py")

        assert "`Order` reads another name" in result.left("order = ")

    def test_a_reference_of_an_abstract_child_is_left(self, tmp_path):
        result = _shop(tmp_path, "abstract_child.py")

        reason = result.left("order = ")
        assert "`Line` is abstract" in reason
        assert "Delete this line" in reason

    @pytest.mark.parametrize("abstract", ["abstract=True", "abstract=FLAG", "**{}"])
    @pytest.mark.parametrize("kind", ["HasMany", "HasOne"])
    def test_a_field_that_names_an_abstract_child_is_left(
        self, tmp_path, kind, abstract
    ):
        items = f'items = {kind}("Item")'
        text = _case("pair.py", items=items, link="order = Reference(Order)")
        text = text.replace("part_of=Order", f"part_of=Order, {abstract}")

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert "Name a concrete entity here" in result.left("items = ")
        assert "changes together with `Order.items`" in result.left("order = ")

    def test_a_child_with_a_false_abstract_option_is_rewritten(self, tmp_path):
        text = _case("pair.py", items=ITEMS, link="order = Reference(Order)")
        text = text.replace("part_of=Order", "part_of=Order, abstract=False")

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.exit_code == 0, result.output
        assert result.has('items: list["Item"] = field(default_factory=list)')

    @pytest.mark.parametrize("stored", ["code__raw", "code-raw"])
    def test_a_derived_link_that_the_new_form_refuses_is_left(self, tmp_path, stored):
        text = _case("identifier_renamed.py").replace('"code"', f'"{stored}"')

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert f"refuses `http_route_{stored}` as `via`" in result.left("hops = ")
        assert "changes together with" in result.left("http_route = ")

    def test_an_old_field_behind_a_name_keeps_the_reference(self, tmp_path):
        result = _shop(tmp_path, "aliased_field.py", field='ITEMS = HasMany("Item")')

        assert result.has('items: list["Item"] = ITEMS')
        assert "finds no field of `Order`" in result.left("order = ")

    def test_an_old_field_behind_a_name_shares_its_link(self, tmp_path):
        result = _shop(
            tmp_path,
            "second_field.py",
            second='main: "Item | None" = MAIN',
        )

        assert "read the same link `order_id`" in result.left("items = ")
        assert "changes together with" in result.left("order = ")

    @pytest.mark.parametrize("value", ["field(default_factory=list)", "make()"])
    def test_a_new_field_behind_a_name_is_followed(self, tmp_path, value):
        result = _shop(tmp_path, "aliased_field.py", field=f"ITEMS = {value}")

        settled = value != "make()"
        assert result.has("order = Reference(Order)") is not settled
        if not settled:
            assert "`Order` reads another name" in result.left("order = ")

    def test_the_via_of_a_new_field_behind_a_name_is_read(self, tmp_path):
        value = 'field(via="order_ref", default_factory=list)'

        result = _shop(tmp_path, "aliased_field.py", field=f"ITEMS = {value}")

        assert "`Order` reads `order_ref`" in result.left("order = ")

    def test_a_via_that_subclasses_share_is_kept(self, tmp_path):
        result = _shop(tmp_path, "base_via.py")

        assert result.has(
            'notes: list["Note"] = field(via="base_id", default_factory=list)'
        )

    def test_a_link_that_takes_the_name_of_a_reference_is_left(self, tmp_path):
        result = _shop(
            tmp_path,
            "pair_and_customer.py",
            items=ITEMS,
            link='buyer = Reference(Customer, referenced_as="order_id")',
        )

        assert "`Item.buyer` stores its link under that name" in result.left("items = ")

    @pytest.mark.parametrize(
        "case", ["base_extended.py", "base_abstract.py", "base_alone.py"]
    )
    def test_a_link_named_per_subclass_is_left(self, tmp_path, case):
        result = _shop(tmp_path, case)

        assert "one `via` cannot keep them all" in result.left("notes = ")

    def test_an_identifier_from_an_unread_base_is_left(self, tmp_path):
        result = _shop(tmp_path, "identifier_unread.py")

        assert "does not settle the identifier of `Order`" in result.left("items = ")

    def test_one_child_of_two_parents(self, tmp_path):
        result = _shop(tmp_path, "two_parents.py")

        assert result.exit_code == 0, result.output
        text = result.after["shop.py"]
        assert "Reference" not in text
        assert result.has('shipment: "Shipment | None" = None')
        assert text.count('fees: list["Fee"] = field(default_factory=list)') == 2
        _imports(tmp_path, text)

    def test_classes_inside_a_function(self, tmp_path):
        result = _shop(tmp_path, "inside_function.py")

        assert result.has("items: list[Item] = field(default_factory=list)")
        assert "Reference" not in result.after["shop.py"]

    @pytest.mark.parametrize(
        ("imported", "prefix"),
        [
            ("from protean.fields import HasMany, HasOne, Reference", ""),
            ("from protean.fields.association import HasMany, HasOne, Reference", ""),
            ("from protean import fields", "fields."),
            ("from protean.fields import *", ""),
        ],
    )
    def test_each_import_style_is_read(self, tmp_path, imported, prefix):
        result = _shop(
            tmp_path,
            "association_import.py",
            None,
            imported=imported,
            fields=f'items = {prefix}HasMany("Item")\nnote = {prefix}HasOne("Note")',
            order=f"order = {prefix}Reference(Order)",
        )

        assert result.exit_code == 0, result.output
        text = result.after["shop.py"]
        assert result.has('items: list["Item"] = field(default_factory=list)')
        assert result.has('note: "Note | None" = None')
        assert not any(name in text for name in ("HasMany", "HasOne", "Reference"))
        _imports(tmp_path, text)

    def test_an_exported_function_keeps_its_import(self, tmp_path):
        result = _run(
            tmp_path,
            {
                "shop.py": _case("pair.py", items=ITEMS, link="")
                + '\n__all__ = ["HasMany"]\n'
            },
        )

        assert result.has('items: list["Item"] = field(default_factory=list)')
        assert result.after["shop.py"].count("HasMany") == 2

    def test_a_conditional_import_in_the_child_keeps_the_parent_field(self, tmp_path):
        modules = _modules(CASES / "conditional")

        result = _run(tmp_path, modules)

        assert "conditional import" in result.left("order = ", "items.py")
        assert "changes together with `Item.order`" in result.left("items = ")

    def test_a_module_that_raises_on_import_is_rewritten(self, tmp_path):
        result = _run(
            tmp_path,
            {
                "shop.py": 'raise RuntimeError("no import")\n'
                + _case("pair.py", items=ITEMS, link="")
            },
        )

        assert result.exit_code == 0
        assert result.has('items: list["Item"] = field(default_factory=list)')

    @pytest.mark.parametrize(
        ("link", "reason"),
        [
            (
                'oid = String(max_length=40, referenced_as="ord_ref")',
                'by hand with `via="ord_ref"`',
            ),
            ('oid: str = field(referenced_as="ord_ref")', "stored under `oid`"),
            ("oid = String(max_length=40, referenced_as=NAME)", "not a string literal"),
        ],
    )
    def test_a_link_field_that_stores_another_name_is_left(
        self, tmp_path, link, reason
    ):
        items = 'items = HasMany("Item", via="oid")'

        result = _shop(tmp_path, "pair.py", items=items, link=link)

        assert result.exit_code == 1
        assert "changes together with `Item.oid`" in result.left("items = ")
        assert result.has(link)
        if link.startswith("oid = "):
            assert reason in result.left("oid = ")
        else:
            assert reason in result.left("items = ")

    def test_a_link_field_that_states_its_own_name_is_deleted(self, tmp_path):
        result = _shop(
            tmp_path,
            "pair.py",
            items='items = HasMany("Item", via="oid")',
            link='oid = String(max_length=40, referenced_as="oid")',
        )

        assert result.exit_code == 0, result.output
        assert "oid" not in result.after["shop.py"].split("class Item")[1]

    @pytest.mark.parametrize(
        "many", ['HasMany("Item")', 'HasMany("Item", colour=1)'], ids=["link", "option"]
    )
    @pytest.mark.parametrize(
        "line",
        [
            'order_id = Reference(Customer, referenced_as="order_id")',
            'buyer = Reference(Customer, referenced_as="order_id")',
            "order_id = List(content_type=String)",
            "order_id = Dict()",
            "order_id = HasOne(Customer)",
        ],
    )
    def test_a_second_run_keeps_a_child_field_that_has_the_link_name(
        self, tmp_path, many, line
    ):
        result = _shop(
            tmp_path, "pair_and_customer.py", items=f"items = {many}", link=line
        )

        assert result.has(line)
        assert result.has(f"items = {many}")
        again = upgrade(tmp_path / "project")
        assert again.exit_code == 1
        assert (tmp_path / "project/shop.py").read_text() == result.after["shop.py"]

    def test_a_held_child_field_names_the_parent_field(self, tmp_path):
        result = _shop(
            tmp_path,
            "pair.py",
            items=ITEMS,
            link="order_id = List(content_type=String)",
        )

        reason = result.left("order_id = ")
        assert "`Order.items` can add the link `order_id` to `Item`" in reason

    @pytest.mark.parametrize(
        ("annotation", "deleted"),
        [
            ("str", True),
            ("Optional[str]", True),
            ("Annotated[str, 5]", True),
            ("'str | None'", True),
            ("uuid.UUID", True),
            ("list[str]", False),
            ("dict", False),
            ("Set", False),
            ("tuple", False),
            ("str | int", False),
            ("Customer", False),
            ("ClassVar", False),
            ('"\\ud800"', False),
        ],
    )
    def test_only_an_annotation_of_one_plain_type_is_a_link(
        self, tmp_path, annotation, deleted
    ):
        link = f"order_id: {annotation}"

        result = _shop(tmp_path, "pair_and_customer.py", items=ITEMS, link=link)

        assert result.has(link) != deleted
        assert result.has(ITEMS) != deleted
        assert result.exit_code == (0 if deleted else 1)

    @pytest.mark.parametrize("function", ["Auto", "Identifier"])
    def test_an_identity_field_with_the_link_name_is_deleted(self, tmp_path, function):
        result = _shop(
            tmp_path, "pair.py", items=ITEMS, link=f"order_id = {function}()"
        )

        assert result.exit_code == 0, result.output
        assert "order_id" not in result.after["shop.py"]

    @pytest.mark.parametrize(
        ("code", "name", "left"),
        [
            ("", "order_id", True),
            ("", "order_code", False),
            ("code = String(identifier=True, max_length=5)", "order_code", True),
            ("code = String(identifier=True, max_length=5)", "order_id", False),
            ("code = make(identifier=True)", "order_code", True),
            ("code = make(identifier=True)", "label", False),
        ],
    )
    @pytest.mark.parametrize(
        "bound", ["def {}(self): ...", "{}: ClassVar[int] = 5", "{} = 5"]
    )
    def test_a_child_name_with_the_query_name_of_the_link_is_left(
        self, tmp_path, code, name, left, bound
    ):
        items = f'items = HasMany("Item", via="oref")\n{code}'.strip()
        link = f"oref = String(max_length=5)\n{bound.format(name)}"

        result = _shop(tmp_path, "pair.py", items=items, link=link)

        if left:
            query = r"a query names the new link `order_\S+`, .*`Item`"
            reason = result.left("items = ")
            assert re.search(query, reason)
            assert f"Rename `Item.{name}`" in reason
            assert result.has("oref = String(max_length=5)")
        else:
            new = 'items: list["Item"] = field(via="oref", default_factory=list)'
            assert result.has(new)
            assert not result.has("oref = String(max_length=5)")

    @pytest.mark.parametrize("index", ["", "oref"])
    @pytest.mark.parametrize(
        ("code", "own", "kept"),
        [
            ("", "order_id = String(max_length=5)", "order_id: str | None"),
            ("", "order_id: int = 0", "order_id: int = 0"),
            (
                "",
                'buyer = Reference(Customer, referenced_as="order_id")',
                "order_id: str | None",
            ),
            (
                "code = String(identifier=True, max_length=5)",
                "order_code = String(max_length=5)",
                "order_code: str | None",
            ),
        ],
    )
    def test_a_child_field_with_the_default_name_of_the_link_stays(
        self, tmp_path, code, own, kept, index
    ):
        text = _case(
            "pair_and_customer.py",
            items=f'items = HasMany("Item", via="oref")\n{code}'.strip(),
            link=f"oref = String(max_length=5)\n{own}",
        ).replace("import Domain", "import Domain, Index")
        if index:
            text = text.replace(
                "part_of=Order", f'part_of=Order, indexes=[Index("{index}")]'
            )

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.exit_code == 0, result.output
        assert result.has(
            'items: list["Item"] = field(via="oref", default_factory=list)'
        )
        assert not result.has("oref = String(max_length=5)")
        assert kept in result.after["shop.py"]
        _imports(tmp_path, result.after["shop.py"])

    @pytest.mark.parametrize("inherited", [False, True])
    @pytest.mark.parametrize(
        ("attribute", "own", "index"),
        [
            ("code: str", "order_badge = ValueObject(Badge)", "oref"),
            ("code: str", "order_badge: Badge | None = None", "oref"),
            (
                'code = String(max_length=5, referenced_as="order_badge_code")',
                "badge = ValueObject(Badge)",
                "order_badge_code",
            ),
            ("code: str", "badge = ValueObject(Badge)", "order_badge_code"),
            ("label: str", "order_badge = ValueObject(Badge)", "order_badge_code"),
            (
                "code: ClassVar[int] = 5",
                "order_badge: Badge | None = None",
                "order_badge_code",
            ),
        ],
    )
    def test_a_value_object_attribute_can_have_the_default_name_of_the_link(
        self, tmp_path, attribute, own, index, inherited
    ):
        held = f"note: str\n{attribute}"
        text = _case(
            "link_indexed.py",
            mark=held if inherited else "pass",
            badge="size: int" if inherited else held,
            items='items = HasMany("Item", via="oref")\n'
            "badge_code = String(identifier=True, max_length=5)",
            link=f"oref = String(max_length=5)\n{own}",
        ).replace('Index("oref")', f'Index("{index}")')

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.exit_code == 0, result.output
        assert result.has(
            'items: list["Item"] = field(via="oref", default_factory=list)'
        )
        assert not result.has("oref = String(max_length=5)")
        _imports(tmp_path, result.after["shop.py"])

    @pytest.mark.parametrize(
        ("own", "clash"),
        [
            ('leaves = HasMany("Leaf", referenced_as="order_id")', False),
            ('leaf = HasOne("Leaf", referenced_as="order_id")', False),
            ('badge = ValueObject(Badge, referenced_as="order_id")', False),
            ('badge = Custom(Badge, referenced_as="order_id")', False),
            ('badge = String(max_length=5, referenced_as="order_id")', False),
            ("badge = String(max_length=5, referenced_as=NAME)", False),
            ("if FLAG:\n    order_id: str", True),
            ("if FLAG:\n    order_id = String(max_length=5)", True),
            (
                'if FLAG:\n    buyer = Reference(Customer, referenced_as="order_id")',
                True,
            ),
            ('order_id: "ClassVar[int]" = 5', True),
            ("order_id: 'typing.ClassVar[int]' = 5", True),
            ('order_id: Annotated[ClassVar[int], "size"] = 5', True),
            ("order_id: \"typing.Annotated[ClassVar[int], 'size']\" = 5", True),
            ('order_id: Annotated["ClassVar[int]", "size"] = 5', True),
        ],
    )
    def test_a_name_that_the_child_may_not_hold_keeps_the_link_field(
        self, tmp_path, own, clash
    ):
        text = _case(
            "link_indexed.py",
            mark="pass",
            badge="code: str",
            items='items = HasMany("Item", via="oref")',
            link=f"oref = String(max_length=5)\n{own}",
        )

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.has("oref = String(max_length=5)")
        assert result.has('items = HasMany("Item", via="oref")')
        if clash:
            assert "`order_id`" in result.left("items = ")
        else:
            assert "Name `order_id` in the index" in result.left("oref = ")

    def test_a_value_object_attribute_that_may_be_absent_keeps_the_link_field(
        self, tmp_path
    ):
        text = _case(
            "link_indexed.py",
            mark="pass",
            badge="code = String(max_length=5)",
            items='items = HasMany("Item", via="oref")\n'
            "badge_code = String(identifier=True, max_length=5)",
            link="oref = String(max_length=5)\n"
            "if FLAG:\n    order_badge = ValueObject(Badge)",
        )

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.has("oref = String(max_length=5)")
        assert "Name `order_badge_code` in the index" in result.left("oref = ")

    @pytest.mark.parametrize(
        ("mark", "badge", "left"),
        [
            ("pass", "code: str = make_code()", False),
            ("code = String(max_length=5)", "code: ClassVar[int] = 5", True),
            (
                'code = String(max_length=5, referenced_as="town")',
                "code: str",
                False,
            ),
            ("pass", "code: Code", False),
            ("pass", "code: list[str]", False),
            ("pass", 'code: Code = "a"', False),
            ("pass", "code: Code = make_code()", False),
            ("pass", 'code = String(max_length=5, referenced_as="town")', False),
        ],
    )
    def test_the_field_name_of_a_value_object_attribute_counts(
        self, tmp_path, mark, badge, left
    ):
        text = _case(
            "link_indexed.py",
            mark=mark,
            badge=badge,
            items='items = HasMany("Item", via="oref")\n'
            "badge_code = String(identifier=True, max_length=5)",
            link="oref = String(max_length=5)\norder_badge: Badge | None = None",
        )
        text = text.replace(
            "type Code = str\n",
            "type Code = str\n\n\ndef make_code():\n    return String(max_length=5)\n",
        )

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.has("oref = String(max_length=5)") == left
        if left:
            assert "Name `order_badge_code` in the index" in result.left("oref = ")
        else:
            _imports(tmp_path, result.after["shop.py"], removed_fields.__file__)

    @pytest.mark.parametrize(
        ("inherited", "own"),
        [
            (
                'badge = String(max_length=5, referenced_as="order_id")',
                "badge: str | None = None",
            ),
            (
                'badge = Reference("Buyer", referenced_as="order_id")',
                "badge: str | None = None",
            ),
            (
                "badge = String(max_length=5)",
                'badge = String(max_length=5, referenced_as="order_id")',
            ),
        ],
    )
    def test_the_nearest_declaration_of_a_child_field_gives_its_stored_name(
        self, tmp_path, inherited, own
    ):
        text = _case("special_item.py")
        for old, new in [
            ("import Domain", "import Domain, Index"),
            ('    items = HasMany("Item")\n', ""),
            ('HasMany("Special")', 'HasMany("Special", via="oref")'),
            ("    order = Reference(Order)", f"    {inherited}"),
            (
                "    label = ",
                f"    oref = String(max_length=5)\n    {own}\n    label = ",
            ),
            (
                "@d.entity(part_of=Order)\nclass Special",
                '@d.entity(part_of=Order, indexes=[Index("oref")])\nclass Special',
            ),
        ]:
            assert old in text
            text = text.replace(old, new)

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.has("oref = String(max_length=5)")
        assert "Name `order_id` in the index" in result.left("oref = ")

    def test_an_index_on_the_default_name_that_a_child_field_holds_is_kept(
        self, tmp_path
    ):
        text = _case(
            "pair.py",
            items='items = HasMany("Item", via="oref")',
            link="oref = String(max_length=5)\norder_id = String(max_length=5)",
        ).replace("import Domain", "import Domain, Index")
        text = text.replace(
            "part_of=Order", 'part_of=Order, indexes=[Index("order_id")]'
        )

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.exit_code == 0, result.output
        assert 'Index("order_id")' in result.after["shop.py"]
        _imports(tmp_path, result.after["shop.py"])

    def test_a_field_of_a_base_class_can_hold_the_default_name(self, tmp_path):
        text = _case("special_item.py").replace(
            "order = Reference(Order)", "order_id = String(max_length=5)"
        )
        text = text.replace('    items = HasMany("Item")\n', "")
        text = text.replace(
            'HasMany("Special")', 'HasMany("Special", via="oref")'
        ).replace(
            "@d.entity(part_of=Order)\nclass Special",
            '@d.entity(part_of=Order, indexes=[Index("oref")])\nclass Special',
        )
        text = text.replace("import Domain", "import Domain, Index")

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.exit_code == 0, result.output
        assert result.has(
            'specials: list["Special"] = field(via="oref", default_factory=list)'
        )
        _imports(tmp_path, result.after["shop.py"])

    def test_a_link_of_another_parent_can_hold_the_default_name(self, tmp_path):
        text = _case(
            "pair.py",
            items='items = HasMany("Item", via="oref")\nboxes = HasMany("Box")',
            link="oref = String(max_length=5)",
        ).replace("import Domain", "import Domain, Index")
        text = text.replace("part_of=Order", 'part_of=Order, indexes=[Index("oref")]')
        text += (
            "\n\n@d.entity(part_of=Order)\nclass Box:\n"
            '    parts = HasMany("Item", via="order_id")\n'
        )

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.exit_code == 0, result.output
        assert result.has(
            'items: list["Item"] = field(via="oref", default_factory=list)'
        )
        _imports(tmp_path, result.after["shop.py"])

    @pytest.mark.parametrize(
        ("via", "buyer", "reason"),
        [
            (
                "order_id",
                'Reference(Missing, referenced_as="order_id")',
                "stores its link under that name",
            ),
            ("order_id", "Reference(Customer, referenced_as=NAME)", "does not settle"),
            ("order_id", "Reference(Customer, **{})", "does not settle"),
            ("buyer_code", "Reference(Missing)", "does not settle"),
            ("order_id", "Reference(Missing)", ""),
        ],
    )
    def test_a_reference_that_stays_can_hold_the_link_name(
        self, tmp_path, via, buyer, reason
    ):
        result = _shop(
            tmp_path,
            "pair_and_customer.py",
            items=f'items = HasMany("Item", via="{via}")',
            link=f"buyer = {buyer}",
        )

        assert result.has(f"buyer = {buyer}")
        if reason:
            left = result.left("items = ")
            assert reason in left
            assert "`Item.buyer`" in left
        else:
            assert result.has('items: list["Item"] = field(default_factory=list)')

    @pytest.mark.parametrize(
        ("via", "index", "left"),
        [
            ("oref", 'Index("oref", "sku")', True),
            ("oref", 'Index("sku", include=["oref"])', True),
            ("oref", "Index(NAME)", True),
            ("oref", 'Index("order_id")', False),
            ("order_id", 'Index("order_id")', False),
        ],
    )
    @pytest.mark.parametrize("form", ["{} = String(max_length=5)", "{}: str"])
    def test_an_index_on_a_deleted_link_keeps_both(
        self, tmp_path, via, index, left, form
    ):
        link = form.format(via)
        items = f'items = HasMany("Item", via="{via}")'
        text = _case("pair.py", items=items, link=link).replace(
            "part_of=Order", f"part_of=Order, indexes=[{index}]"
        )

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.has(link) == left
        if left:
            assert "changes together with `Item.oref`" in result.left("items = ")
        if left and " = " in link:
            assert "Name `order_id` in the index" in result.left("oref = ")

    def test_a_link_with_no_via_in_the_new_form_is_indexed_by_its_own_name(
        self, tmp_path
    ):
        items = 'items = HasMany("Item", via="order_id")\ncode = String(identifier=True, max_length=5)'
        link = "order_id = String(max_length=5)"
        text = _case("pair.py", items=items, link=link).replace(
            "part_of=Order", 'part_of=Order, indexes=[Index("order_id")]'
        )
        text = text.replace(
            "from protean import Domain", "from protean import Domain, Index"
        )

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.exit_code == 0, result.output
        assert result.has('items: list["Item"] = field(default_factory=list)')
        assert not result.has(link)
        _imports(tmp_path, result.after["shop.py"])

    @pytest.mark.parametrize("index", ["lead_ref", "backup_ref"])
    def test_two_links_of_one_child_are_indexed_by_their_own_names(
        self, tmp_path, index
    ):
        items = (
            'items = HasMany("Item", via="lead_ref")\n'
            'spares = HasMany("Item", via="backup_ref")\n'
            "code = String(identifier=True, max_length=5)"
        )
        link = (
            "lead_ref = String(max_length=5)\n"
            "backup_ref = String(max_length=5)\n"
            "order_code: int = 0"
        )
        text = _case("pair.py", items=items, link=link).replace(
            "part_of=Order", f'part_of=Order, indexes=[Index("{index}")]'
        )
        text = text.replace(
            "from protean import Domain", "from protean import Domain, Index"
        )

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.exit_code == 0, result.output
        assert result.has(
            'items: list["Item"] = field(via="lead_ref", default_factory=list)'
        )
        assert not result.has("lead_ref = String(max_length=5)")
        assert result.has("order_code: int = 0")
        _imports(tmp_path, result.after["shop.py"])

    def test_a_new_field_that_states_its_via_is_indexed_by_the_identifier_name(
        self, tmp_path
    ):
        items = 'items: list["Item"] = field(via="order_id")\ncode = String(identifier=True, max_length=5)'
        link = "order_id = String(max_length=5)"
        text = _case("pair.py", items=items, link=link).replace(
            "part_of=Order", 'part_of=Order, indexes=[Index("order_id")]'
        )
        text = text.replace("import (", "import (field,", 1)

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert result.has(link)
        assert "Name `order_code` in the index" in result.left("order_id = ")

    @pytest.mark.parametrize(
        ("via", "option"), [("order_id", ""), ("oref", 'via="oref", ')]
    )
    def test_a_child_field_can_have_the_identifier_name(self, tmp_path, via, option):
        old = f'items = HasMany("Item", via="{via}")'
        code = "code = String(identifier=True, max_length=5)"

        result = _shop(
            tmp_path, "pair.py", items=f"{old}\n{code}", link="order_code: int = 0"
        )

        assert result.has(f'items: list["Item"] = field({option}default_factory=list)')
        assert result.has("order_code: int = 0")
        _imports(tmp_path, result.after["shop.py"])

    @pytest.mark.parametrize(
        ("link", "dropped"),
        [
            (
                "order_id = String(max_length=5, unique=True, required=False)",
                "drops `max_length`, `unique`, and",
            ),
            ("order_id: str = field(max_length=5)", "drops `max_length`, and"),
            ("order_id: str | None = field(default=None)", ""),
            ("order = Reference(Order, referenced_as='order_id')", ""),
            ("order = Reference(Order, required=True)", "drops `required`, and"),
        ],
    )
    def test_the_fix_names_the_options_that_a_deleted_line_set(
        self, tmp_path, link, dropped
    ):
        result = _shop(tmp_path, "pair.py", items=ITEMS, link=link)

        fix = result.at(link)["OLD_FIELD_FUNCTION"]
        assert fix.startswith("Delete this line. ")
        assert ("The rewrite drops" in fix) == bool(dropped)
        assert dropped in fix

    def test_the_parent_field_names_each_line_that_stops_it(self, tmp_path):
        first = "order = Reference(Order, referenced_as=NAME)"
        second = "order_id: str = field(identifier=True, max_length=5)"

        result = _shop(tmp_path, "pair.py", items=ITEMS, link=f"{first}\n{second}")

        lines = result.before["shop.py"].splitlines()
        at = [
            next(n for n, text in enumerate(lines, 1) if text.strip() == line)
            for line in (first, second)
        ]
        reason = result.left("items = ")
        assert f"shop.py:{at[0]} and `Item.order_id` at " in reason
        assert f"shop.py:{at[1]}, which the command cannot rewrite" in reason
        assert "Fix those lines" in reason
        # The plain annotation gets no finding of its own.
        assert "`Item.order_id`: `Item.order_id` is the identifier" in reason

    def test_two_parents_that_share_a_via_change_together(self, tmp_path):
        slots = {
            "order": 'fees = HasMany("Fee", via="ref")',
            "cart": 'extras = HasMany("Fee", via="ref", colour=1)',
        }

        result = _shop(tmp_path, "shared_via.py", **slots)

        assert "takes no `colour`" in result.left("extras = ")
        assert "changes together with `Cart.extras`" in result.left("fees = ")
        assert "changes together with `Cart.extras`" in result.left("ref = ")

    def test_a_parent_whose_name_protean_uses_is_left(self, tmp_path):
        text = _case("pair.py", items=ITEMS, link="").replace("Order", "Copy")

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert "adds the parent object `copy`" in result.left("items = ")

    def test_a_plain_link_in_another_module_is_deleted_there(self, tmp_path):
        modules = _modules(CASES / "folder")
        modules["shop/order.py"] += "    cart_id: str | None = None\n"

        result = _run(tmp_path, modules, STRING)

        assert result.exit_code == 0, result.output
        new = 'orders: list["Order"] = field(default_factory=list)'
        assert result.has(new, "shop/cart.py")
        assert "cart_id" not in result.after["shop/order.py"]
        fixes = [entry["remediation"] for entry in result.findings]
        assert sum(fix.startswith("Delete this line. ") for fix in fixes) == 1

    def test_a_link_two_base_classes_up_is_left(self, tmp_path):
        result = _shop(tmp_path, "link_two_bases_up.py")

        assert "`First` declares a `Reference` to `Order`" in result.left("items = ")
        assert "takes this `Reference` from `First`" in result.left("order = ")

    def test_an_annotation_that_does_not_encode_stops_nothing(self, tmp_path):
        note = 'note: "\\ud800"'

        result = _shop(tmp_path, "pair.py", items=f"{ITEMS}\n{note}", link=note)

        assert result.exit_code == 0, result.output
        assert result.has('items: list["Item"] = field(default_factory=list)')

    def test_an_aliased_import_is_read(self, tmp_path):
        result = _shop(
            tmp_path,
            "association_import.py",
            None,
            imported="from protean.fields import HasMany as Many",
            fields='items = Many("Item")',
            order="sku: str",
        )

        assert result.exit_code == 0, result.output
        assert result.has('items: list["Item"] = field(default_factory=list)')
        assert "Many" not in result.after["shop.py"]


class TestIdentifiers:
    @pytest.mark.parametrize(
        ("imported", "code"),
        [
            ("", "code = LOCAL"),
            ("", "code: LOCAL"),
            ("", 'code: "LOCAL"'),
            ("", "code = Local(identifier=True, max_length=5)"),
            ("from flds import CODE", "code = CODE"),
            ("from flds import CODE as KEY", "code = KEY"),
            ("from flds import *", "code = CODE"),
            ("from flds import *", "code: CODE"),
            ("import flds", "code = flds.CODE"),
            (
                "from flds import String as Text",
                "code = Text(identifier=True, max_length=5)",
            ),
            ("", "code = String()\ncode = String(identifier=True, max_length=5)"),
            ("", "code = String(identifier=True, max_length=5)\ncode: str"),
        ],
    )
    def test_an_identifier_behind_a_name_names_the_link(self, tmp_path, imported, code):
        result = _followed(tmp_path, imported, code)

        assert result.has(
            'items: list["Item"] = field(via="order_code", default_factory=list)'
        ), result.after["shop.py"]
        assert result.has("order_code: str | None = None")

    @pytest.mark.parametrize(
        ("imported", "code"),
        [
            ("from flds import key", "code = key()"),
            ("from flds import FIELDS", "code = FIELDS['code']"),
            ("from flds import *", "code = key()"),
            ("from elsewhere import CODE", "code = CODE"),
            ("import flds", "code = getattr(flds, 'CODE')"),
            ("", "code = functools.partial(String, identifier=True)()"),
            ("", "code = LOCAL if d else String()"),
            ("", "code, name = String(identifier=True, max_length=5), String()"),
            ("", "code = String(identifier=0, max_length=5)"),
            ("", "if d:\n    code = String(identifier=True, max_length=5)"),
            (
                "",
                "code = String(identifier=True, max_length=5)\nkey = String(identifier=True, max_length=5)",
            ),
        ],
    )
    def test_an_identifier_the_source_does_not_settle_is_left(
        self, tmp_path, imported, code
    ):
        result = _followed(tmp_path, imported, code)

        assert result.exit_code == 1
        reason = "does not settle the identifier of `Order`"
        assert reason in result.left("items = ")
        assert reason in result.left("order = ")

    @pytest.mark.parametrize(
        "code",
        [
            "code = String(identifier=True, max_length=5)\ncode = String()",
            "limit = 5",
            "limit = Decimal('5')",
            "limit: Decimal = Decimal('5')",
            "sizes: list[int]",
            "@property\ndef code(self): return 1",
            "code = property(lambda self: 1)",
            "code = str(String(identifier=True, max_length=5))",
            "code: str = str(LOCAL)",
            "code = LOCAL if d else String()\ncode = String()",
        ],
    )
    def test_a_name_that_is_no_identifier_gives_the_default_link(self, tmp_path, code):
        result = _followed(tmp_path, "", code)

        assert result.has('items: list["Item"] = field(default_factory=list)')
        assert result.has("order_id: str | None = None")

    def test_a_base_from_a_star_import_is_left(self, tmp_path):
        result = _run(tmp_path, _modules(CASES / "star_base"))

        assert "does not settle the identifier of `Order`" in result.left("items = ")

    def test_a_base_from_the_standard_library_settles_the_identifier(self, tmp_path):
        imported = "from abc import ABC as Shared"
        result = _shop(tmp_path, "base_imported.py", imported=imported)

        assert result.exit_code == 0, result.output
        assert result.has('items: list["Item"] = field(default_factory=list)')

    def test_a_base_from_another_package_is_left(self, tmp_path):
        imported = "from elsewhere import Shared"
        result = _shop(tmp_path, "base_imported.py", imported=imported)

        assert "does not settle the identifier of `Order`" in result.left("items = ")

    def test_a_star_import_of_protean_settles_the_base(self, tmp_path):
        result = _shop(tmp_path, "star_protean.py")

        assert result.exit_code == 0, result.output
        assert result.has('items: list["Item"] = field(default_factory=list)')
        _imports(tmp_path, result.after["shop.py"])

    def test_an_identifier_of_a_plain_base_is_left(self, tmp_path):
        result = _shop(tmp_path, "plain_base.py")

        assert "does not settle the identifier of `Order`" in result.left("items = ")

    def test_a_class_that_extends_its_own_name_is_left(self, tmp_path):
        modules = {
            name: text.replace("Keyed", "Order")
            for name, text in _modules(CASES / "star_base").items()
        }

        result = _run(tmp_path, modules)

        assert "does not settle the identifier of `Order`" in result.left("items = ")

    def test_a_subclass_that_declares_the_identifier_again_is_left(self, tmp_path):
        text = _case("identifier_inherited.py").replace(
            'notes = HasMany("Note")', 'code = String()\n    notes = HasMany("Note")'
        )

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert "does not settle the identifier of `Book`" in result.left("notes = ")


class TestDeletedLines:
    @pytest.mark.parametrize(
        ("body", "rest"),
        [
            ("order = Reference(Order)", ["pass"]),
            ("order = Reference(Order)  # Parent.\norder_id = String()", ["pass"]),
            (
                "order = Reference(Order)\n\nsku: str\nqty: int",
                ["sku: str", "qty: int"],
            ),
            (
                "sku: str\n\norder = Reference(Order)\norder_id = String()\n\nqty: int",
                ["sku: str", "", "qty: int"],
            ),
            ('"""One line."""\n\norder = Reference(Order)', ['"""One line."""']),
            ("order = Reference(Order); sku: str", ["pass; sku: str"]),
        ],
    )
    def test_the_class_keeps_a_body(self, tmp_path, body, rest):
        result = _shop(tmp_path, "child_body.py", body=body)

        lines = result.after["shop.py"].split("class Item(Entity, part_of=Order):\n")[1]
        assert [line.strip() for line in lines.splitlines()] == rest


NAMED = "name = String(max_length=5)"
BUYER = "buyer = Reference(Customer)"


class TestReferences:
    @pytest.mark.parametrize(
        ("config", "identifier", "new", "held"),
        [
            (STRING, "name = String()", "buyer_id: str | None = None", None),
            (INTEGER, "name = String()", "buyer_id: int | None = None", None),
            (UUID, "name = String()", "buyer_id: uuid.UUID | None = None", "UUID"),
            (
                STRING,
                "customer_code: String(identifier=True, max_length=10)",
                "buyer_customer_code: str | None = None",
                None,
            ),
            (
                INTEGER,
                "key = Text(identifier=True, max_length=9)",
                "buyer_key: str | None = None",
                None,
            ),
            (
                STRING,
                "number = Integer(identifier=True)",
                "buyer_number: int | None = None",
                None,
            ),
            (
                STRING,
                'customer_id: Auto(identifier=True, identity_type="uuid")',
                "buyer_customer_id: uuid.UUID | None = None",
                "UUID",
            ),
            (
                INTEGER,
                "customer_id = Auto(identifier=True)",
                "buyer_customer_id: int | None = None",
                "INT",
            ),
            (
                STRING,
                'customer_id: Auto(identifier=True, identity_type="integer")',
                "buyer_customer_id: int | None = None",
                "INT",
            ),
            (
                INTEGER,
                'customer_id: Auto(identifier=True, identity_type="string")',
                "buyer_customer_id: str | None = None",
                None,
            ),
            (
                STRING,
                'customer_id: Identifier(identifier=True, identity_type="integer")',
                "buyer_customer_id: str | None = None",
                None,
            ),
            (
                STRING,
                "customer_id = Auto(identifier=True, increment=True)",
                "buyer_customer_id: int | None = None",
                None,
            ),
            (
                INTEGER,
                "customer_id = Identifier(identifier=True)",
                "buyer_customer_id: int | None = None",
                "INT",
            ),
            (
                STRING,
                'key = String(identifier=True, max_length=5, referenced_as="code")',
                "buyer_code: str | None = None",
                None,
            ),
        ],
    )
    def test_the_field_takes_the_identifier_type_of_the_target(
        self, tmp_path, config, identifier, new, held
    ):
        result = _shop(
            tmp_path, "reference.py", config, identifier=identifier, buyer=BUYER
        )

        assert result.has(new), result.after["shop.py"]
        found = result.at("buyer = ")
        codes = {"OLD_FIELD_FUNCTION", "REFERENCE_ATTRIBUTE_REMOVED"}
        assert set(found) == codes | ({f"FIELD_HOLDS_{held}"} if held else set())
        fix = found["REFERENCE_ATTRIBUTE_REMOVED"]
        name, annotation = new.removesuffix(" | None = None").split(": ")
        assert f"Use `{name}`." in fix
        assert "The `buyer` attribute and the `buyer` constructor keyword" in fix
        assert f"`type CustomerId = {annotation}`" in fix
        assert ("import uuid\n" in result.after["shop.py"]) == ("uuid" in new)

    @pytest.mark.parametrize(
        ("config", "held"), [(STRING, "str"), (INTEGER, "int"), (UUID, "uuid.UUID")]
    )
    @pytest.mark.parametrize("function", ["Auto", "Identifier"])
    def test_the_field_and_the_identifier_of_the_target_have_one_type(
        self, tmp_path, config, held, function
    ):
        result = _shop(
            tmp_path,
            "reference.py",
            config,
            identifier=f"key = {function}(identifier=True)",
            buyer=BUYER,
        )

        lines = [line.strip() for line in result.after["shop.py"].splitlines()]
        assert any(line.startswith(f"key: {held} = ") for line in lines)
        assert f"buyer_key: {held} | None = None" in lines

    @pytest.mark.parametrize(
        ("declared", "new", "held"),
        [
            ("key: int = auto(identifier=True)", "buyer_key: int | None = None", "INT"),
            ("key: int = field(identifier=True)", "buyer_key: int | None = None", None),
            (
                "key: uuid.UUID = field(identifier=True)",
                "buyer_key: uuid.UUID | None = None",
                "UUID",
            ),
        ],
    )
    def test_a_target_in_the_new_form_is_read(self, tmp_path, declared, new, held):
        result = _shop(tmp_path, "reference_new_form.py", identifier=declared)

        assert result.has(new), result.after["shop.py"]
        holds = {code for code in result.at("buyer = ") if code.startswith("FIELD")}
        assert holds == ({f"FIELD_HOLDS_{held}"} if held else set())

    @pytest.mark.parametrize(
        ("old", "new"),
        [
            (
                'buyer = Reference(Customer, referenced_as="customer_ref")',
                "customer_ref: str | None = None",
            ),
            ("buyer = Reference(Customer, required=True)", "buyer_id: str"),
            ('buyer = Reference("Customer")', "buyer_id: str | None = None"),
            (
                'buyer = Reference(Customer, description="Who pays")',
                'buyer_id: str | None = field(description="Who pays", default=None)',
            ),
        ],
    )
    def test_the_options_of_a_reference(self, tmp_path, old, new):
        result = _shop(tmp_path, "reference.py", identifier=NAMED, buyer=old)

        assert result.exit_code == 0, result.output
        assert result.has(new), result.after["shop.py"]
        _imports(tmp_path, result.after["shop.py"])

    def test_the_fix_names_the_new_argument_of_a_validator(self, tmp_path):
        old = "buyer = Reference(Customer, validators=[print])"

        result = _shop(tmp_path, "reference.py", identifier=NAMED, buyer=old)

        assert result.has(
            "buyer_id: str | None = field(validators=[print], default=None)"
        )
        fix = result.at("buyer = ")["REFERENCE_ATTRIBUTE_REMOVED"]
        assert "Each validator now receives the identifier." in fix

    @pytest.mark.parametrize(
        ("old", "options", "reason"),
        [
            ("buyer = Reference(Customer, unique=True)", "", "needs a length"),
            ("buyer = Reference(Customer, choices=[1])", "", "takes no `choices`"),
            (
                "buyer = Reference(Customer, identifier=True)",
                "",
                "cannot be an identifier",
            ),
            ("buyer = Reference(Customer, renamed_from='b')", "", "no `renamed_from`"),
            ("buyer = Reference(Customer, default=Customer)", "", "default is an agg"),
            (
                "buyer = Reference(Customer, referenced_as=d)",
                "",
                "not a string literal",
            ),
            ("buyer = Reference(Missing)", "", "cannot find one class"),
            ("buyer = Reference(Address)", "", "is a `ValueObject`"),
            (
                "buyer = Reference(Customer)",
                "(indexes=[Index('buyer')])",
                "an index names `buyer`",
            ),
            (
                "buyer = Reference(Customer)",
                "(indexes=[Index('buyer_id')])",
                "needs a length",
            ),
            (
                "buyer = Reference(Customer)\nbuyer_id = String()",
                "",
                "takes the name `buyer_id`",
            ),
        ],
    )
    def test_a_reference_with_no_new_form_is_left(self, tmp_path, old, options, reason):
        result = _run(
            tmp_path,
            {
                "shop.py": _case("reference.py", identifier=NAMED, buyer=old).replace(
                    "@d.aggregate\nclass Order", f"@d.aggregate{options}\nclass Order"
                )
            },
            STRING,
        )

        assert result.exit_code == 1
        assert reason in result.left("buyer = ")

    @pytest.mark.parametrize(
        "index",
        [
            "Index('sku', include=['buyer'])",
            "Index('sku', where=Q(buyer='x'))",
            "Index('sku', where=Q(sku='x') & ~Q(buyer__in=['x']))",
            "Index('sku', where=Q(Q(buyer='x'), sku='y'))",
            "Index('sku', include=COLUMNS)",
            "Index('sku', where=OPEN)",
            "Index('sku', where=Q(**OPEN))",
            "Index('sku', **OPEN)",
            "Index(COLUMN)",
            "Index(*COLUMNS)",
        ],
    )
    def test_a_reference_that_any_part_of_an_index_can_name_is_left(
        self, tmp_path, index
    ):
        shop = _case(
            "reference.py", identifier=NAMED, buyer="buyer = Reference(Customer)"
        ).replace(
            "@d.aggregate\nclass Order", f"@d.aggregate(indexes=[{index}])\nclass Order"
        )

        result = _run(tmp_path, {"shop.py": shop}, STRING)

        assert "an index names `buyer`" in result.left("buyer = ")

    @pytest.mark.parametrize(
        "index",
        [
            "Index('sku', include=['size'], where=None)",
            "Index('sku', where=Q(size=1) | Q(sku__in=['x']))",
            "Index('sku', include=['buyer_id'], where=Q(buyer_id='x'))",
        ],
    )
    def test_an_index_with_no_reference_or_link_key_allows_the_rewrite(
        self, tmp_path, index
    ):
        shop = _case(
            "reference.py", identifier=NAMED, buyer="buyer = Reference(Customer)"
        ).replace(
            "@d.aggregate\nclass Order", f"@d.aggregate(indexes=[{index}])\nclass Order"
        )

        result = _run(tmp_path, {"shop.py": shop}, STRING)

        assert result.has("buyer_id: str | None = None")

    @pytest.mark.parametrize(
        "name",
        ["cust-ref", "from", "_c", "id", "str", "model_config", "meta_", "to_dict"],
    )
    def test_a_name_that_the_new_field_cannot_take_is_left(self, tmp_path, name):
        buyer = f"buyer = Reference(Customer, referenced_as={name!r})"

        result = _shop(tmp_path, "reference.py", identifier=NAMED, buyer=buyer)

        assert f"takes the name `{name}`" in result.left("buyer = ")

    @pytest.mark.parametrize("name", ["datetime", "decimal", "uuid", "typing", "Any"])
    def test_a_name_that_a_new_annotation_can_use_is_left(self, tmp_path, name):
        buyer = f"buyer = Reference(Customer, referenced_as={name!r})\nat = DateTime()"

        result = _shop(tmp_path, "reference.py", identifier=NAMED, buyer=buyer)

        assert f"takes the name `{name}`" in result.left("buyer = ")
        assert result.has("at: datetime.datetime | None = None")

    @pytest.mark.parametrize(
        ("name", "bound", "config", "other", "new"),
        [
            (
                "date",
                "datetime",
                STRING,
                "on = fields.Date()",
                "on: date | None = None",
            ),
            (
                "Decimal",
                "decimal",
                STRING,
                "cost = fields.Decimal()",
                "cost: Decimal | None = None",
            ),
            (
                "UUID",
                "uuid",
                UUID,
                "seller = Reference(Customer)",
                "seller_id: UUID | None = None",
            ),
        ],
    )
    def test_a_type_name_that_a_new_annotation_can_import_is_left(
        self, tmp_path, name, bound, config, other, new
    ):
        result = _shop(
            tmp_path,
            "reference_type_name.py",
            config,
            buyer=f"buyer = Reference(Customer, referenced_as={name!r})\n{other}",
            bound=f"{bound} = 3",
        )

        assert f"takes the name `{name}`" in result.left("buyer = ")
        assert result.has(new)

    @pytest.mark.parametrize(
        "line", ["import datetime as dt", "from os import sep as dt"]
    )
    def test_a_name_that_the_module_imports_is_left(self, tmp_path, line):
        buyer = "buyer = Reference(Customer, referenced_as='dt')\nat = DateTime()"
        shop = _case("reference.py", identifier=NAMED, buyer=buyer)

        result = _run(tmp_path, {"shop.py": f"{line}\n{shop}"}, STRING)

        assert "takes the name `dt`" in result.left("buyer = ")

    @pytest.mark.parametrize(
        ("other", "left"),
        [
            ("size = Integer(default=LIMIT)", True),
            ("def size(self) -> LIMIT: return 1", True),
            ("def size(self): return LIMIT", False),
            ("size = Integer(default=1)", False),
        ],
    )
    def test_a_name_that_the_class_body_reads_is_left(self, tmp_path, other, left):
        buyer = f"buyer = Reference(Customer, referenced_as='LIMIT')\n{other}"
        shop = _case("reference.py", identifier=NAMED, buyer=buyer)

        result = _run(tmp_path, {"shop.py": f"{shop}\nLIMIT = 3\n"}, STRING)

        if left:
            assert "takes the name `LIMIT`" in result.left("buyer = ")
        else:
            assert result.has("LIMIT: str | None = None")

    def test_a_link_with_the_name_of_its_reference_is_left(self, tmp_path):
        buyer = "buyer = Reference(Customer, referenced_as='buyer')"

        result = _shop(tmp_path, "reference.py", identifier=NAMED, buyer=buyer)

        assert "the name of the `Reference` itself" in result.left("buyer = ")

    @pytest.mark.parametrize(
        ("base", "order"),
        [
            ("size: int", "{first}\n{second}"),
            ("{first}", "{second}"),
            ("{second}", "{first}"),
        ],
    )
    def test_two_references_to_one_name_are_left(self, tmp_path, base, order):
        first = "a = Reference(Customer, referenced_as='c', required=True)"
        second = "b = Reference(Customer, referenced_as='c')"
        slots = {
            name: text.format(first=first, second=second)
            for name, text in (("base", base), ("order", order))
        }

        result = _shop(tmp_path, "reference_family.py", **slots)

        assert "takes the name `c`" in result.left("a = ")
        assert "stores its link under that name" in result.left("a = ")
        assert "stores its link under that name" in result.left("b = ")

    @pytest.mark.parametrize(
        ("other", "reason"),
        [
            (
                "Reference('Missing', referenced_as='c_id')",
                "stores its link under that name",
            ),
            (
                "Reference(Customer, referenced_as='c_id', choices=[1])",
                "stores its link under that name",
            ),
            ("Reference('Missing', referenced_as=NAME)", "does not settle"),
            ("Reference('Missing', **{})", "does not settle"),
            ("Reference('Missing')", "does not settle"),
            ("Reference('Missing', referenced_as='other')", ""),
        ],
    )
    @pytest.mark.parametrize(
        ("base", "order"),
        [
            ("size: int", "{first}\n{second}"),
            ("{first}", "{second}"),
            ("{second}", "{first}"),
            ("size: int", "{first}\nif True:\n    {second}"),
        ],
    )
    def test_a_reference_that_stays_can_hold_the_new_name(
        self, tmp_path, base, order, other, reason
    ):
        first = "a = Reference(Customer, referenced_as='c_id')"
        second = f"c = {other}"
        slots = {
            name: text.format(first=first, second=second)
            for name, text in (("base", base), ("order", order))
        }

        result = _shop(tmp_path, "reference_family.py", **slots)

        assert result.has(second), result.after["shop.py"]
        if reason:
            left = result.left("a = ")
            assert "takes the name `c_id`" in left
            assert reason in left
        else:
            assert result.has("c_id: str | None = None")

    @pytest.mark.parametrize(
        ("base", "order"),
        [("customer_ref: str", "{0}"), ("{0}", "customer_ref: str")],
    )
    def test_a_name_that_a_related_class_has_is_left(self, tmp_path, base, order):
        buyer = 'buyer = Reference(Customer, referenced_as="customer_ref")'

        result = _shop(
            tmp_path,
            "reference_family.py",
            base=base.format(buyer),
            order=order.format(buyer),
        )

        assert "takes the name `customer_ref`" in result.left("buyer = ")

    @pytest.mark.parametrize(
        ("indexed", "reason"),
        [("buyer_code", "needs a length"), ("buyer", "an index names `buyer`")],
    )
    def test_an_index_of_a_subclass_keeps_the_reference(
        self, tmp_path, indexed, reason
    ):
        text = _case("index_in_subclass.py").replace('"buyer_code"', f'"{indexed}"')

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert reason in result.left("buyer = ")
        assert result.has("note: str | None = None")

    def test_an_index_of_a_subclass_keeps_a_text_field(self, tmp_path):
        text = _case("index_in_subclass.py").replace('"buyer_code"', '"note"')

        result = _run(tmp_path, {"shop.py": text}, STRING)

        assert "choose the length" in result.left("note = ")

    def test_an_index_in_another_module_keeps_the_reference(self, tmp_path):
        result = _run(tmp_path, _modules(CASES / "index_elsewhere"), STRING)

        assert "an index names `buyer`" in result.left("buyer = ")

    @pytest.mark.parametrize(
        "identifier",
        [
            "key = DateTime(identifier=True)",
            "key = Auto(identifier=True, identity_type=KIND)",
            "key: Key = field(identifier=True)",
        ],
    )
    def test_an_unsettled_identifier_type_is_left(self, tmp_path, identifier):
        result = _shop(tmp_path, "reference_new_form.py", identifier=identifier)

        reason = result.left("buyer = ")
        assert "does not settle the identifier type of `Customer`" in reason

    def test_unreadable_settings_leave_the_reference(self, tmp_path):
        module = _case("reference.py", identifier=NAMED, buyer=BUYER)
        text = module.replace("Domain()", "Domain(config=load())")

        result = _run(tmp_path, {"shop.py": text})

        assert "does not settle the identifier type" in result.left("buyer = ")

    def test_a_reference_to_a_parent_with_no_field_for_it_is_left(self, tmp_path):
        result = _shop(tmp_path, "reference_unlisted.py")

        assert "no field of `Order` that holds `Item`" in result.left("order = ")

    def test_a_reference_to_an_entity_of_another_parent_is_left(self, tmp_path):
        result = _shop(tmp_path, "reference_entity.py")

        assert "`Card` is a `Entity`" in result.left("card = ")

    def test_an_entity_with_no_known_parent_keeps_its_reference(self, tmp_path):
        result = _shop(tmp_path, "reference_orphan.py")

        assert "cannot find the parent of `Item`" in result.left("buyer = ")

    @pytest.mark.parametrize("name", ["Absent", "Unknown"])
    def test_a_base_class_of_an_entity_with_no_known_parent_keeps_its_reference(
        self, tmp_path, name
    ):
        result = _shop(tmp_path, "reference_orphan_base.py")

        reason = result.left(f"{name.lower()}_buyer = ")
        assert f"cannot find the parent of `{name}Item`" in reason

    def test_a_held_entity_with_no_known_parent_loses_its_reference(self, tmp_path):
        result = _shop(tmp_path, "reference_orphan_held.py")

        for line in ("order = Reference(Order)", 'order = Reference("Order")'):
            fix = result.at(line)["OLD_FIELD_FUNCTION"]
            assert fix.startswith("Delete this line. ")
            assert not result.has(line)
        assert result.has('items: list["Item"] = field(default_factory=list)')
        assert result.has('bill: "Bill | None" = None')

    def test_a_child_can_reference_another_aggregate(self, tmp_path):
        result = _shop(tmp_path, "pair_and_customer.py", items=ITEMS, link=BUYER)

        assert result.exit_code == 0, result.output
        assert result.has("buyer_id: str | None = None")

    def test_a_name_that_the_class_body_reads_keeps_the_reference(self, tmp_path):
        buyer = f"{BUYER}\nalias = buyer"

        result = _shop(tmp_path, "reference.py", identifier=NAMED, buyer=buyer)

        reason = result.left("buyer = ")
        assert "of the class body reads `buyer`, which the rewrite removes" in reason

    def test_a_message_and_a_projection_take_the_identifier(self, tmp_path):
        result = _shop(tmp_path, "reference_message.py")

        assert result.exit_code == 0, result.output
        text = result.after["shop.py"]
        assert text.count("buyer_id: str | None = None") == 3
        assert "Reference" not in text
        _imports(tmp_path, text)

    @pytest.mark.parametrize(
        ("shop", "other", "held"), [(STRING, INTEGER, "int"), (INTEGER, STRING, "str")]
    )
    def test_the_domain_of_the_target_sets_the_type(self, tmp_path, shop, other, held):
        modules = _modules(CASES / "folder_identity")
        modules |= {"shop/domain.toml": shop, "other/domain.toml": other}

        result = _run(tmp_path, modules)

        assert result.has(f"buyer_id: {held} | None = None", "shop/order.py")


class TestNames:
    def test_a_class_name_that_the_module_binds_twice_is_left(self, tmp_path):
        result = _shop(tmp_path, "value_object_twice.py")

        assert "cannot find one class for `Address`" in result.left("home = ")

    def test_the_import_decides_between_two_classes(self, tmp_path):
        result = _run(tmp_path, _modules(CASES / "imported"), STRING)

        assert result.has("buyer_code: str | None = None", "third.py")

    @pytest.mark.parametrize("copies", [1, 2])
    def test_a_quoted_name_needs_one_class_in_the_folder(self, tmp_path, copies):
        modules = _modules(CASES / "folder")
        if copies == 2:
            modules["shop/other_order.py"] = modules["shop/order.py"]

        result = _run(tmp_path, modules, STRING)

        if copies == 1:
            new = 'orders: list["Order"] = field(default_factory=list)'
            assert result.has(new, "shop/cart.py")
        else:
            reason = result.left("orders = ", "shop/cart.py")
            assert 'cannot find one class for `"Order"`' in reason

    @pytest.mark.parametrize(
        ("imported", "package"),
        [
            ("from shop.order import *", ""),
            ("from shop import Order", "from shop.order import *\n"),
        ],
    )
    def test_a_class_behind_a_star_import_is_left(self, tmp_path, imported, package):
        modules = _modules(CASES / "folder")
        modules["shop/__init__.py"] += package
        cart = modules["shop/cart.py"].replace('"Order"', "Order")
        modules["shop/cart.py"] = f"{imported}\n{cart}"

        result = _run(tmp_path, modules, STRING)

        reason = result.left("orders = ", "shop/cart.py")
        assert "Import the class by name from the module that declares it" in reason

    def test_a_class_of_another_domain_folder_does_not_count(self, tmp_path):
        modules = _modules(CASES / "folder") | _modules(CASES / "folder_other")

        result = _run(tmp_path, modules, STRING)

        new = 'orders: list["Order"] = field(default_factory=list)'
        assert result.has(new, "shop/cart.py")

    @pytest.mark.parametrize("name", ["Address", '"Address"'])
    def test_a_target_that_the_class_body_binds_is_left(self, tmp_path, name):
        result = _shop(
            tmp_path,
            "value_object.py",
            field=f"Address = String()\nhome = ValueObject({name})",
        )

        assert f"cannot find one class for `{name}`" in result.left("home = ")
