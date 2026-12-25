"""``protean upgrade`` rewrites embedded value objects, associations and references."""

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent

import pytest

from tests.support.upgrade_roles import INTEGER, STRING, UUID, upgrade

TREES = Path(__file__).parents[1] / "support" / "upgrade_trees"
OLD = TREES / "associations_old"
EXPECTED = TREES / "associations_expected"
SCRIPTS = TREES / "scripts"

HEADER = """\
import enum
import os

from protean import Domain, Index
from protean.fields import (
    Auto, DateTime, Dict, HasMany, HasOne, Identifier, Integer, List, Reference,
    String, Text, ValueObject,
)

d = Domain()

@d.value_object
class Address:
    street = String(max_length=50)

"""


@dataclass
class Result:
    """What ``--check`` listed for a project, and the text of each module after the rewrite."""

    before: dict[str, str]
    after: dict[str, str]
    findings: list[dict[str, str]]
    exit_code: int
    output: str

    def at(self, line: str, module: str = "shop.py") -> dict[str, str]:
        """Return the fix by code at the one source line that starts with ``line``."""
        numbers = [
            number
            for number, text in enumerate(self.before[module].splitlines(), 1)
            if text.strip().startswith(line)
        ]
        assert len(numbers) == 1, (line, numbers)
        found = [
            entry
            for entry in self.findings
            if entry["element"].endswith(f"/{module}:{numbers[0]}")
        ]
        codes = {entry["code"]: entry["remediation"] for entry in found}
        assert len(codes) == len(found), found
        return codes

    def has(self, line: str, module: str = "shop.py") -> bool:
        """Return whether a line of the rewritten module reads ``line``."""
        return line in [text.strip() for text in self.after[module].splitlines()]

    def left(self, line: str, module: str = "shop.py") -> str:
        """Return the reason at ``line``, which must be unchanged and listed once.

        The class form can still rename ``ValueObject`` on it to the import's alias.
        """
        found = self.at(line, module)
        assert set(found) == {"OLD_FIELD_FUNCTION"}
        original = [
            text.strip()
            for text in self.before[module].splitlines()
            if text.strip().startswith(line)
        ]
        kept = [original[0], original[0].replace("ValueObject", "ValueObjectField")]
        assert any(self.has(text, module) for text in kept), self.after[module]
        reason = found["OLD_FIELD_FUNCTION"]
        assert reason.startswith("Left unchanged: ")
        return reason


def _write(root: Path, modules: dict[str, str], config: str | None) -> None:
    root.mkdir()
    (root / "pyproject.toml").touch()
    if config is not None:
        (root / "domain.toml").write_text(config)
    for name, text in modules.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def _run(
    tmp_path: Path, modules: dict[str, str], config: str | None = None, only: str = ""
) -> Result:
    root = tmp_path / "project"
    _write(root, modules, config)
    target = root / only if only else root
    check = upgrade("--check", target, "--format", "json")
    assert check.stdout, check.exception
    unchanged = {name: (root / name).read_text() for name in modules}
    assert unchanged == modules
    result = upgrade(target)
    after = {name: (root / name).read_text() for name in modules}
    return Result(
        modules, after, json.loads(check.stdout), result.exit_code, result.stdout
    )


def _shop(tmp_path: Path, body: str, config: str | None = STRING) -> Result:
    return _run(tmp_path, {"shop.py": HEADER + dedent(body)}, config)


def _python(script: str, *args: object) -> str:
    """Run a support script in a fresh process and return the last line it prints."""
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / script), *(str(arg) for arg in args)],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def _imports(tmp_path: Path, text: str) -> None:
    """Import a rewritten module in a fresh process and initialize its domain."""
    path = tmp_path / "rewritten.py"
    path.write_text(f"{text}\n\nd.init(traverse=False)\n")
    done = subprocess.run(
        [sys.executable, str(path)], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr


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

        old, new = (
            json.loads(
                _python("load_tree.py", each, "shop.domain:shop").splitlines()[-1]
            )
            for each in (OLD, tree)
        )

        assert "HasMany(" not in (tree / "shop" / "books.py").read_text()
        assert ["ENTITY", "shop.comments.Comment"] in old["elements"]
        assert new["elements"] == old["elements"]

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
        _python("child_rows.py", OLD, database, "store")
        upgrade(tree)

        assert 'via="book_isbn"' in (tree / "shop" / "books.py").read_text()
        output = _python("child_rows.py", tree, database, "load")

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
        result = _shop(tmp_path, f"@d.aggregate\nclass Order:\n    {old}\n")

        assert result.exit_code == 0, result.output
        assert result.has(new), result.after["shop.py"]
        assert set(result.at(old)) == {"OLD_FIELD_FUNCTION"}
        assert "class Address(ValueObject):" in result.after["shop.py"]
        assert "ValueObjectField" not in result.after["shop.py"]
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
        result = _shop(tmp_path, f"@d.aggregate\nclass Order:\n    {old}\n")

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
            ("a = ValueObject(Address, referenced_as='b')", "no `referenced_as`"),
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
        result = _shop(
            tmp_path,
            f"""
            class Plain:
                pass

            @d.aggregate
            class Customer:
                name = String()

            @d.entity(part_of=Customer)
            class Line:
                name = String()

            @d.aggregate
            class Order:
                {old}
            """,
        )

        assert result.exit_code == 1
        assert reason in result.left(old)

    def test_the_alias_covers_only_the_call_that_stays(self, tmp_path):
        result = _shop(
            tmp_path,
            """
            @d.aggregate
            class Order:
                kept = ValueObject(Missing)
                home = ValueObject(Address)
            """,
        )

        text = result.after["shop.py"]
        assert result.has("kept = ValueObjectField(Missing)")
        assert result.has("home: Address | None = None")
        assert "ValueObject as ValueObjectField" in text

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
        module = dedent(f"""\
            {imported}
            from protean import Domain

            d = Domain()

            @d.value_object
            class Address:
                street: str

            @d.aggregate
            class Order:
                home = {call}(Address)
            """)

        result = _run(tmp_path, {"shop.py": module})

        assert result.exit_code == 0, result.output
        assert result.has("home: Address | None = None")
        if imported.startswith("from protean.fields"):
            assert imported not in result.after["shop.py"]
        _imports(tmp_path, result.after["shop.py"])


PAIR = """
@d.aggregate
class Order:
    items = {many}

@d.entity(part_of=Order)
class Item:
    sku = String(max_length=5)
    {link}
"""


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
        result = _shop(
            tmp_path,
            f"""
            @d.entity(part_of="Order")
            class Item:
                sku = String(max_length=5)

            @d.aggregate
            class Order:
                {old}
            """,
        )

        assert result.exit_code == 0, result.output
        assert result.has(new), result.after["shop.py"]
        assert set(result.at(old)) == {"OLD_FIELD_FUNCTION"}
        _imports(tmp_path, result.after["shop.py"])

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
            ('a = HasMany(Item, via="id")', "`Item` already has that name"),
            ("a = HasMany(Item, **{})", "unpacks arguments with `**`"),
            ("a = b = HasMany(Item)", "outside a class field statement"),
            ("a = HasMany(Item), HasOne(Item)", ""),
        ],
    )
    def test_an_association_with_no_new_form_is_left(self, tmp_path, old, reason):
        result = _shop(
            tmp_path,
            f"""
            NAME = os.environ.get("LINK", "order_id")

            @d.aggregate
            class Customer:
                name = String()

            @d.entity(part_of="Order")
            class Item:
                sku = String(max_length=5)

            @d.aggregate
            class Order:
                {old}
            """,
        )

        assert result.exit_code == 1
        if reason:
            assert reason in result.left(old)
        assert result.has(old)

    def test_a_count_limit_on_a_list_is_kept(self, tmp_path):
        result = _shop(
            tmp_path, PAIR.format(many='HasMany("Item", max_length=3)', link="")
        )

        assert result.has(
            'items: list["Item"] = field(max_length=3, default_factory=list)'
        )

    def test_referenced_as_on_the_identifier_names_the_link(self, tmp_path):
        result = _shop(
            tmp_path,
            """
            @d.aggregate
            class HTTPRoute:
                key = String(identifier=True, max_length=5, referenced_as="code")
                hops = HasMany("Hop")

            @d.entity(part_of=HTTPRoute)
            class Hop:
                http_route = Reference(HTTPRoute)
            """,
        )

        assert result.has(
            'hops: list["Hop"] = field(via="http_route_code", default_factory=list)'
        )
        assert "Reference(" not in result.after["shop.py"]
        assert (
            "class Hop(Entity, part_of=HTTPRoute):\n    pass" in result.after["shop.py"]
        )

    def test_an_inherited_identifier_names_the_link(self, tmp_path):
        result = _shop(
            tmp_path,
            """
            @d.aggregate(abstract=True)
            class Coded:
                code = String(identifier=True, max_length=5)

            @d.aggregate
            class Book(Coded):
                notes = HasMany("Note")

            @d.entity(part_of=Book)
            class Note:
                text = String(max_length=5)
            """,
        )

        assert result.has(
            'notes: list["Note"] = field(via="book_code", default_factory=list)'
        )

    def test_two_links_with_other_names_are_left_on_both_sides(self, tmp_path):
        result = _shop(
            tmp_path,
            """
            @d.aggregate
            class Book:
                isbn = String(identifier=True, max_length=13)
                comments = HasMany("Comment")

            @d.entity(part_of=Book)
            class Comment:
                book = Reference(Book, referenced_as="isbn")

            @d.aggregate
            class Order:
                items = HasMany("OrderItem", via="owner_id")

            @d.entity(part_of=Order)
            class OrderItem:
                owner = Reference(Order)
            """,
        )

        assert "shop.py:24, which the command" in result.left("comments = ")
        reason = result.left("book = ")
        assert "stores the link under `isbn`, and `Book` reads `book_isbn`" in reason
        assert "changes together with `OrderItem.owner`" in result.left("items = ")
        assert "names the parent object `order`" in result.left("owner = ")

    def test_a_link_field_is_deleted_and_reported(self, tmp_path):
        result = _shop(
            tmp_path,
            """
            @d.aggregate
            class Author:
                posts = HasMany("BlogPost", via="author_uuid")

            @d.entity(part_of=Author)
            class BlogPost:
                author_uuid = String()
                title = String(max_length=5)
            """,
        )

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
            tmp_path,
            PAIR.format(many='HasMany("Item")', link="order_id: str | None = None"),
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
        ],
    )
    def test_a_link_that_must_stay_keeps_the_parent_field(self, tmp_path, link, reason):
        result = _shop(tmp_path, PAIR.format(many='HasMany("Item")', link=link))

        assert result.exit_code == 1
        assert result.left("items = ")
        assert result.has(link)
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
        ],
    )
    def test_a_child_that_uses_a_link_name_keeps_the_parent_field(
        self, tmp_path, clash
    ):
        result = _shop(tmp_path, PAIR.format(many='HasMany("Item")', link=clash))

        assert "already has that name" in result.left("items = ")

    @pytest.mark.parametrize(
        "many", ['HasMany("Item", colour=1)', 'HasMany("Item", via="a__b")']
    )
    def test_a_parent_field_that_stays_keeps_the_link(self, tmp_path, many):
        result = _shop(
            tmp_path,
            PAIR.format(
                many=many, link='order = Reference(Order, referenced_as="a__b")'
            ),
        )

        result.left("items = ")
        result.left("order = ")

    @pytest.mark.parametrize(
        ("name", "reason"),
        [
            ("order", "`Linked` already has that name"),
            ("owner", "`Linked` declares a `Reference` to `Order`"),
        ],
    )
    def test_a_link_in_a_base_of_the_child_is_left_on_both_sides(
        self, tmp_path, name, reason
    ):
        result = _shop(
            tmp_path,
            f"""
            @d.aggregate
            class Order:
                items = HasMany("Item")

            class Linked:
                {name} = Reference(Order)

            @d.entity(part_of=Order)
            class Item(Linked):
                sku = String(max_length=5)
            """,
        )

        assert reason in result.left("items = ")
        assert "`Item` is a child of `Order`" in result.left(f"{name} = ")

    def test_a_link_to_an_unsettled_identifier_is_left(self, tmp_path):
        result = _shop(
            tmp_path,
            """
            @d.aggregate
            class Order:
                code = String(identifier=KEYED, max_length=5)
                items = HasMany("Item", via="order_code")

            @d.entity(part_of=Order)
            class Item:
                order = Reference(Order)

            @d.aggregate
            class Invoice:
                about = Reference(Order)
            """,
        )

        unsettled = "does not settle the identifier of `Order`"
        assert "changes together with `Item.order`" in result.left("items = ")
        assert unsettled in result.left("order = ")
        assert unsettled in result.left("about = ")

    def test_a_child_named_outside_an_element_adds_no_link(self, tmp_path):
        result = _shop(
            tmp_path,
            """
            class Printer:
                item: "Item"

            @d.aggregate
            class Order:
                name: str

            @d.entity(part_of=Order)
            class Item:
                printer_id = String(max_length=5)
            """,
        )

        assert result.exit_code == 0, result.output
        assert result.has("printer_id: str | None = field(max_length=5, default=None)")

    def test_two_fields_that_read_one_link_are_left(self, tmp_path):
        result = _shop(
            tmp_path,
            """
            @d.aggregate
            class Order:
                items = HasMany("Item")
                extras = HasMany("Item")

            @d.entity(part_of=Order)
            class Item:
                order = Reference(Order)
            """,
        )

        assert "read the same link `order_id`" in result.left("items = ")
        assert "read the same link `order_id`" in result.left("extras = ")
        assert "changes together with" in result.left("order = ")

    @pytest.mark.parametrize("options", ["", "(abstract=True)"])
    def test_a_link_named_per_subclass_is_left(self, tmp_path, options):
        result = _shop(
            tmp_path,
            f"""
            @d.aggregate{options}
            class Base:
                code = String(identifier=True, max_length=5)
                notes = HasMany("Note")

            @d.aggregate
            class Book(Base):
                title = String(max_length=5)

            @d.entity(part_of=Book)
            class Note:
                text = String(max_length=5)
            """,
        )

        assert "one `via` cannot keep them all" in result.left("notes = ")

    def test_an_identifier_from_an_unread_base_is_left(self, tmp_path):
        result = _shop(
            tmp_path,
            """
            from warehouse import Stocked

            @d.aggregate
            class Order(Stocked):
                items = HasMany("Item")

            @d.entity(part_of=Order)
            class Item:
                sku = String(max_length=5)
            """,
        )

        assert "does not settle the identifier of `Order`" in result.left("items = ")

    def test_one_child_of_two_parents(self, tmp_path):
        result = _shop(
            tmp_path,
            """
            @d.aggregate
            class Order:
                fees = HasMany("Fee")
                shipment = HasOne("Shipment")

            @d.entity(part_of=Order)
            class Shipment:
                fees = HasMany("Fee")

            @d.entity(part_of=Order)
            class Fee:
                order = Reference(Order)
                shipment = Reference(Shipment)
                name = String(max_length=5)
            """,
        )

        assert result.exit_code == 0, result.output
        assert "Reference" not in result.after["shop.py"]
        _imports(tmp_path, result.after["shop.py"])

    def test_classes_inside_a_function(self, tmp_path):
        result = _shop(
            tmp_path,
            """
            def build():
                @d.entity(part_of="Order")
                class Item:
                    order = Reference("Order")
                    sku = String(max_length=5)

                @d.aggregate
                class Order:
                    items = HasMany(Item)

                return Order
            """,
        )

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
        module = dedent(f"""\
            {imported}
            from protean import Domain

            d = Domain()

            @d.aggregate
            class Order:
                items = {prefix}HasMany("Item")
                note = {prefix}HasOne("Note")

            @d.entity(part_of=Order)
            class Item:
                order = {prefix}Reference(Order)

            @d.entity(part_of=Order)
            class Note:
                text: str
            """)

        result = _run(tmp_path, {"shop.py": module})

        assert result.exit_code == 0, result.output
        text = result.after["shop.py"]
        assert result.has('items: list["Item"] = field(default_factory=list)')
        assert result.has('note: "Note | None" = None')
        assert not any(name in text for name in ("HasMany", "HasOne", "Reference"))
        _imports(tmp_path, text)

    def test_an_exported_function_keeps_its_import(self, tmp_path):
        result = _shop(
            tmp_path,
            '__all__ = ["HasMany"]\n' + PAIR.format(many='HasMany("Item")', link=""),
        )

        assert result.has('items: list["Item"] = field(default_factory=list)')
        assert "import" in result.after["shop.py"].split("HasMany")[0]
        assert result.after["shop.py"].count("HasMany") == 2

    def test_a_conditional_import_in_the_child_keeps_the_parent_field(self, tmp_path):
        child = dedent("""\
            from protean.fields import String
            if True:
                from protean.fields import Reference
            from shop import Order, d

            @d.entity(part_of=Order)
            class Item:
                order = Reference(Order)
            """)
        parent = HEADER + PAIR.split("@d.entity")[0].format(many='HasMany("Item")')

        result = _run(tmp_path, {"shop.py": parent, "items.py": child})

        assert "conditional import" in result.left("order = ", "items.py")
        assert "changes together with `Item.order`" in result.left("items = ")

    def test_a_module_that_raises_on_import_is_rewritten(self, tmp_path):
        result = _shop(
            tmp_path,
            'raise RuntimeError("no import")\n'
            + PAIR.format(many='HasMany("Item")', link=""),
        )

        assert result.exit_code == 0
        assert result.has('items: list["Item"] = field(default_factory=list)')


class TestDeletedLines:
    @pytest.mark.parametrize(
        ("body", "rest"),
        [
            ("order = Reference(Order)", ["pass"]),
            ("order = Reference(Order)  # Parent.\n    order_id = String()", ["pass"]),
            (
                "order = Reference(Order)\n\n    sku: str\n    qty: int",
                ["sku: str", "qty: int"],
            ),
            (
                "sku: str\n\n    order = Reference(Order)\n    order_id = String()\n\n    qty: int",
                ["sku: str", "", "qty: int"],
            ),
            ('"""One line."""\n\n    order = Reference(Order)', ['"""One line."""']),
            ("order = Reference(Order); sku: str", ["pass; sku: str"]),
        ],
    )
    def test_the_class_keeps_a_body(self, tmp_path, body, rest):
        parent = PAIR.split("@d.entity")[0].format(many='HasMany("Item")')

        result = _shop(
            tmp_path, f"{parent}@d.entity(part_of=Order)\nclass Item:\n    {body}\n"
        )

        lines = result.after["shop.py"].split("class Item(Entity, part_of=Order):\n")[1]
        assert [line.strip() for line in lines.splitlines()] == rest


def _customer(identifier: str = "name = String(max_length=5)") -> str:
    return f"\n@d.aggregate\nclass Customer:\n    {identifier}\n"


def _order(line: str, options: str = "") -> str:
    return f"\n@d.aggregate{options}\nclass Order:\n    {line}\n"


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
            tmp_path,
            _customer(identifier) + _order("buyer = Reference(Customer)"),
            config,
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
        customer = f"import uuid\nfrom protean.fields import auto, field\n{_customer(declared)}"

        result = _shop(tmp_path, customer + _order("buyer = Reference(Customer)"))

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
        result = _shop(tmp_path, _customer() + _order(old))

        assert result.exit_code == 0, result.output
        assert result.has(new), result.after["shop.py"]
        _imports(tmp_path, result.after["shop.py"])

    def test_the_fix_names_the_new_argument_of_a_validator(self, tmp_path):
        old = "buyer = Reference(Customer, validators=[print])"

        result = _shop(tmp_path, _customer() + _order(old))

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
                "buyer = Reference(Customer)\n    buyer_id = String()",
                "",
                "takes the name `buyer_id`",
            ),
        ],
    )
    def test_a_reference_with_no_new_form_is_left(self, tmp_path, old, options, reason):
        result = _shop(tmp_path, _customer() + _order(old, options))

        assert result.exit_code == 1
        assert reason in result.left("buyer = ")

    @pytest.mark.parametrize(
        "identifier",
        [
            "key = DateTime(identifier=True)",
            "key = Auto(identifier=True, identity_type=KIND)",
            "key: Key = field(identifier=True)",
        ],
    )
    def test_an_unsettled_identifier_type_is_left(self, tmp_path, identifier):
        prefix = "from protean.fields import field\n"

        result = _shop(
            tmp_path,
            prefix + _customer(identifier) + _order("buyer = Reference(Customer)"),
        )

        reason = result.left("buyer = ")
        assert "does not settle the identifier type of `Customer`" in reason

    def test_unreadable_settings_leave_the_reference(self, tmp_path):
        module = HEADER.replace("Domain()", "Domain(config=load())")
        text = module + _customer() + _order("buyer = Reference(Customer)")

        result = _run(tmp_path, {"shop.py": text})

        assert "does not settle the identifier type" in result.left("buyer = ")

    def test_a_reference_to_a_parent_with_no_field_for_it_is_left(self, tmp_path):
        result = _shop(
            tmp_path,
            _order("name = String()")
            + "\n@d.entity(part_of=Order)\nclass Item:\n    order = Reference(Order)\n",
        )

        assert "no field of `Order` that holds `Item`" in result.left("order = ")

    def test_a_reference_to_an_entity_of_another_parent_is_left(self, tmp_path):
        result = _shop(
            tmp_path,
            _customer()
            + "\n@d.entity(part_of=Customer)\nclass Card:\n    number = String()\n"
            + _order("card = Reference(Card)"),
        )

        assert "`Card` is a `Entity`" in result.left("card = ")

    def test_an_entity_with_no_known_parent_keeps_its_reference(self, tmp_path):
        result = _shop(
            tmp_path,
            _customer()
            + '\n@d.entity(part_of="Gone")\nclass Item:\n    buyer = Reference(Customer)\n',
        )

        assert "cannot find the parent of `Item`" in result.left("buyer = ")

    def test_a_child_can_reference_another_aggregate(self, tmp_path):
        result = _shop(
            tmp_path,
            _customer()
            + PAIR.format(many='HasMany("Item")', link="buyer = Reference(Customer)"),
        )

        assert result.exit_code == 0, result.output
        assert result.has("buyer_id: str | None = None")


class TestNames:
    def test_a_class_name_that_the_module_binds_twice_is_left(self, tmp_path):
        second = "@d.value_object\nclass Address:\n    city = String()\n"

        result = _shop(tmp_path, second + _order("home = ValueObject(Address)"))

        assert "cannot find one class for `Address`" in result.left("home = ")

    ORDER = dedent("""\
        from protean import Domain
        from protean.fields import String

        d = Domain()

        @d.{element}
        class Order:
            {key} = String(identifier=True, max_length=5)
        """)

    def test_the_import_decides_between_two_classes(self, tmp_path):
        third = dedent("""\
            from protean.fields import Reference
            from first import Order, d

            @d.aggregate
            class Parcel:
                buyer = Reference(Order)
            """)
        modules = {
            "first.py": self.ORDER.format(element="aggregate", key="code"),
            "second.py": self.ORDER.format(element="aggregate", key="number"),
            "third.py": third,
        }

        result = _run(tmp_path, modules, STRING)

        assert result.has("buyer_code: str | None = None", "third.py")

    @pytest.mark.parametrize("copies", [1, 2])
    def test_a_quoted_name_needs_one_class_in_the_folder(self, tmp_path, copies):
        entity = dedent("""\
            from protean.fields import String
            from shop import d

            @d.entity(part_of="Cart")
            class Order:
                name = String(max_length=5)
            """)
        cart = dedent("""\
            from protean.fields import HasMany
            from shop import d

            @d.aggregate
            class Cart:
                orders = HasMany("Order")
            """)
        modules = {
            "shop/__init__.py": "from protean import Domain\n\nd = Domain()\n",
            "shop/cart.py": cart,
        }
        for number in range(copies):
            modules[f"shop/order_{number}.py"] = entity

        result = _run(tmp_path, modules, STRING)

        if copies == 1:
            new = 'orders: list["Order"] = field(default_factory=list)'
            assert result.has(new, "shop/cart.py")
        else:
            reason = result.left("orders = ", "shop/cart.py")
            assert 'cannot find one class for `"Order"`' in reason

    @pytest.mark.parametrize("name", ["Address", '"Address"'])
    def test_a_target_that_the_class_body_binds_is_left(self, tmp_path, name):
        result = _shop(
            tmp_path,
            f"""
            @d.aggregate
            class Order:
                Address = String()
                home = ValueObject({name})
            """,
        )

        assert f"cannot find one class for `{name}`" in result.left("home = ")
