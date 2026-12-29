"""The old forms that ``protean upgrade`` reports and does not rewrite.

A comment at the end of a line in ``upgrade_trees/report_rules`` names the finding
that the line must give. A line with no such comment must give none.
"""

import json
import re
import shutil
from pathlib import Path

import pytest

from protean.upgrade_rewrite import _check_compiles, scan
from protean.upgrade_rewrite.findings import TITLES
from tests.support.upgrade_roles import ROLES, upgrade

RULES = ROLES.parent / "report_rules"
GUIDE = "https://docs.proteanhq.com/reference/migration/v0-19/#"
RULE_TITLES = {
    "INCREMENT_REMOVED": "Database-assigned identifier",
    "DEFAULTS_HOOK_REMOVED": "`defaults` method that Protean no longer calls",
    "FLATTENED_VALUE_OBJECT_NAME": "Flattened value object name",
    "POSITIONAL_CONSTRUCTION": "Positional argument to a domain element",
    "DICT_FOR_OBJECT": "Dict passed for an object",
    "STORED_NAME_QUERY_KEY": "Stored name used as a query key",
    "ASSOCIATION_NAME_QUERY_KEY": "Link queried by its association name",
    "IDENTIFIER_NEEDS_MAX_LENGTH": "Text identifier with no length",
    "EVENT_SOURCED_FIELD_NOT_APPLIED": (
        "Field that no event sets on an event-sourced aggregate"
    ),
}
UNCOUNTED = {"DEFAULTS_HOOK_REMOVED", "EVENT_SOURCED_FIELD_NOT_APPLIED"}
MARK = re.compile(r"# ([A-Z_]+)$")
MODELS = """
from protean import Aggregate, Entity, ValueObject, apply
from protean.fields import {fields}


class Address(ValueObject):
    city: str | None = None


class OrderItem(Entity, part_of="Order"):
    sku: str | None = None


"""


def models(*lines: str, fields: str = "field") -> str:
    """Return a module with a value object, an entity and ``lines``."""
    return MODELS.format(fields=fields) + "\n".join(lines) + "\n"


def copy(tmp_path: Path, *modules: str) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    for module in modules:
        shutil.copy(RULES / module, root / module)
    return root


def write(tmp_path: Path, **modules: str) -> Path:
    """Write each module into a new folder and return the folder."""
    root = tmp_path / "project"
    root.mkdir()
    for name, text in modules.items():
        (root / f"{name}.py").write_text(text)
    return root


def check(target: Path) -> list[dict]:
    """Return the entries of ``--check`` for the codes of these rules."""
    result = upgrade("--check", target, "--format", "json")
    assert result.stdout, result.exception
    return [e for e in json.loads(result.stdout) if e["code"] in RULE_TITLES]


def place(entry: dict) -> tuple[str, int]:
    path, _, line = entry["element"].rpartition(":")
    return Path(path).name, int(line)


def found(target: Path, module: str) -> set[tuple[int, str]]:
    entries = check(target)
    return {
        (line, entry["code"])
        for entry in entries
        for name, line in [place(entry)]
        if name == module
    }


def marked(module: str) -> set[tuple[int, str]]:
    lines = (RULES / module).read_text().splitlines()
    marks = [(number, MARK.search(line)) for number, line in enumerate(lines, 1)]
    return {(number, mark[1]) for number, mark in marks if mark}


def fixes(target: Path, module: str) -> dict[int, str]:
    """Return the fix at each line number of ``module``, and refuse a line with two findings."""
    result = {}
    for entry in check(target):
        name, line = place(entry)
        if name == module:
            assert line not in result
            result[line] = entry["remediation"]
    return result


def fix_of(target: Path, module: str, text: str) -> str:
    """Return the fix at the only line of ``module`` that reads ``text`` without its mark."""
    lines = (target / module).read_text().splitlines()
    [number] = [n for n, x in enumerate(lines, 1) if MARK.sub("", x).strip() == text]
    return fixes(target, module)[number]


def one(target: Path) -> dict:
    """Return the only entry of these rules."""
    entries = check(target)
    assert len(entries) == 1, entries
    return entries[0]


class TestReportedLines:
    @pytest.mark.parametrize(
        "module",
        [
            "defaults.py",
            "dicts.py",
            "event_sourced.py",
            "flattened.py",
            "increments.py",
            "positional.py",
            "queries.py",
        ],
    )
    def test_each_marked_line_and_no_other(self, tmp_path, module):
        expected = marked(module)
        assert expected
        assert found(copy(tmp_path, "models.py", module), module) == expected

    @pytest.mark.parametrize(
        "module",
        ["defaults.py", "dicts.py", "flattened.py", "positional.py", "queries.py"],
    )
    def test_reported_forms_keep_their_text(self, tmp_path, module):
        root = copy(tmp_path, "models.py", module)
        before = (root / module).read_bytes()
        result = upgrade(root)
        assert f"{module}:" in result.stdout
        assert (root / module).read_bytes() == before

    @pytest.mark.parametrize(
        "module",
        ["dicts.py", "flattened.py", "positional.py", "queries.py"],
    )
    def test_a_run_after_the_rewrite_reads_the_new_form(self, tmp_path, module):
        root = copy(tmp_path, "models.py", module)
        before = check(root)
        upgrade(root)
        assert (
            "shipping_address: Address | None = None"
            in (root / "models.py").read_text()
        )
        # The rewrite deletes ``order``, so a query by it is out of reach.
        kept = [
            place(e)
            for e in before
            if e["code"] != "ASSOCIATION_NAME_QUERY_KEY" or "seller" in e["remediation"]
        ]
        assert kept
        assert [
            place(e)
            for e in check(root)
            if e["code"] != "ASSOCIATION_NAME_QUERY_KEY" or "seller" in e["remediation"]
        ] == kept

    def test_titles(self):
        assert RULE_TITLES.items() <= TITLES.items()

    def test_an_entry_holds_the_place_the_old_form_and_the_fix(self, tmp_path):
        root = write(
            tmp_path,
            shop=models(
                "class Order(Aggregate):",
                "    name: str",
                "",
                'Order({"name": "x"})',
            ),
        )
        entry = one(root)
        assert place(entry) == ("shop.py", 17)
        assert entry["detail"] == 'Order({"name": "x"})'
        assert entry["title"] == RULE_TITLES["POSITIONAL_CONSTRUCTION"]
        assert '`Order(name="x")`' in entry["remediation"]


class TestCounts:
    """The exit codes and the count lines of each code alone in a module."""

    ORDER = ("class Order(Aggregate):", "    address: Address | None = None", "")
    COUNTED = {
        "INCREMENT_REMOVED": models(
            "class Order(Aggregate):",
            "    number = Auto(increment=True)",
            fields="Auto",
        ),
        "IDENTIFIER_NEEDS_MAX_LENGTH": models(
            "class Order(Aggregate):",
            "    code: str = field(identifier=True)",
        ),
        "FLATTENED_VALUE_OBJECT_NAME": models(*ORDER, "Order(address_city=1)"),
        "POSITIONAL_CONSTRUCTION": models(*ORDER, "Order(1)"),
        "DICT_FOR_OBJECT": models(*ORDER, "Order(address={})"),
        "STORED_NAME_QUERY_KEY": models(*ORDER, "dao.filter(address_city=1)"),
        "ASSOCIATION_NAME_QUERY_KEY": models(
            "class Order(Aggregate):",
            "    buyer = Reference('Missing', referenced_as='buyer_ref')",
            "",
            "dao.filter(buyer=1)",
            fields="Reference",
        ),
    }
    # The finding of the field that stays with the old ``Reference``.
    EXTRA = {"ASSOCIATION_NAME_QUERY_KEY": 1}
    BEHAVIOUR = {
        "DEFAULTS_HOOK_REMOVED": (
            "info",
            models("class Order(Aggregate):", "    def defaults(self): ..."),
        ),
        "EVENT_SOURCED_FIELD_NOT_APPLIED": (
            "warning",
            models(
                "class Order(Aggregate, event_sourced=True):",
                "    owner: str",
            ),
        ),
    }

    def test_every_rule_is_covered(self):
        assert {*self.COUNTED, *self.BEHAVIOUR} == set(RULE_TITLES)
        assert set(self.BEHAVIOUR) == UNCOUNTED

    @pytest.mark.parametrize("code", COUNTED)
    def test_a_counted_form(self, tmp_path, code):
        root = write(tmp_path, shop=self.COUNTED[code])
        before = (root / "shop.py").read_bytes()
        entry = one(root)
        assert (entry["code"], entry["level"]) == (code, "warning")
        assert entry["remediation"].startswith("Left unchanged: ")
        count = 1 + self.EXTRA.get(code, 0)
        checked = upgrade("--check", root)
        assert checked.exit_code == 1
        assert checked.stdout.splitlines()[-1] == f"{count} old form(s) found"
        result = upgrade(root)
        assert result.exit_code == 1
        assert result.stdout.splitlines()[-1] == (
            f"0 file(s) rewritten, {count} form(s) left unchanged"
        )
        assert (root / "shop.py").read_bytes() == before

    @pytest.mark.parametrize("code", BEHAVIOUR)
    def test_an_uncounted_form(self, tmp_path, code):
        level, text = self.BEHAVIOUR[code]
        root = write(tmp_path, shop=text)
        entry = one(root)
        assert (entry["code"], entry["level"]) == (code, level)
        checked = upgrade("--check", root)
        assert checked.exit_code == 0
        assert f": {code} " in checked.stdout
        assert checked.stdout.splitlines()[-1] == "No old forms found."
        result = upgrade(root)
        assert result.exit_code == 0
        assert f": {code} " in result.stdout
        assert result.stdout.splitlines()[-1] == (
            "0 file(s) rewritten, 0 form(s) left unchanged"
        )
        assert (root / "shop.py").read_text() == text

    def test_a_defaults_method_and_a_positional_call(self, tmp_path):
        text = models(
            "class Order(Aggregate):",
            "    name: str",
            "    def defaults(self): ...",
            "",
            'Order({"name": "x"})',
        )
        root = write(tmp_path, shop=text)
        result = upgrade(root)
        assert result.exit_code == 1
        assert [place(entry)[1] for entry in check(root)] == [16, 18]
        assert (root / "shop.py").read_text() == text
        assert upgrade("--check", root).stdout.endswith("1 old form(s) found\n")

    @pytest.mark.parametrize("code", BEHAVIOUR)
    def test_findings_on_source_survive_a_rewrite_that_does_not_parse(
        self, tmp_path, code
    ):
        path = write(tmp_path, shop=self.BEHAVIOUR[code][1]) / "shop.py"
        [result] = scan(path)
        [form] = result.forms
        assert form.finding.code == code
        result.rewritten = "class ("
        _check_compiles(result)
        assert result.rewritten is None
        assert result.forms == [form]


class TestFixes:
    @pytest.mark.parametrize(
        "line, call",
        [
            ('Order({"name": "x"})', 'Order(name="x")'),
            ("Order(data)", "Order(**data)"),
            ("Order(*args)", "Order(name=...)"),
            ("Address(*args)", "Address(city=...)"),
            ('Purchase(data, name="y")', 'Purchase(**data, name="y")'),
            ('models.Order({"name": "x"}, name="y")', 'models.Order(name="y")'),
            ('Order({"full name": "x"})', 'Order(**{"full name": "x"})'),
            ("Order(data, extra)", "Order(**(data | extra))"),
            ('Order("x")', "Order(name=...)"),
            ('Order(["x"])', "Order(name=...)"),
            ("Order(data or extra)", "Order(**(data or extra))"),
            ('Customer({"name": "x"})', 'Customer(name="x")'),
            ("Customer(data)", "Customer(**data)"),
            ("Customer(*args)", "Customer(name=...)"),
            ('Address({"city": "x"})', 'Address(city="x")'),
            ("Address(data)", "Address(**data)"),
            ('PlaceOrder({"address": None})', "PlaceOrder(address=None)"),
            ("PlaceOrder(data)", "PlaceOrder(**data)"),
            ("PlaceOrder(*args)", "PlaceOrder(address=...)"),
            ('OrderPlaced({"code": "x"})', 'OrderPlaced(code="x")'),
            ("OrderPlaced(data)", "OrderPlaced(**data)"),
            ("OrderPlaced(*args)", "OrderPlaced(code=...)"),
            ('FindOrder({"code": "x"})', 'FindOrder(code="x")'),
            ("FindOrder(data)", "FindOrder(**data)"),
            ("FindOrder(*args)", "FindOrder(code=...)"),
            ('OrderList({"code": "x"})', 'OrderList(code="x")'),
            ("OrderList(data)", "OrderList(**data)"),
            ("OrderList(*args)", "OrderList(code=...)"),
            ('Fulfilment({"code": "x"})', 'Fulfilment(code="x")'),
            ("Fulfilment(data)", "Fulfilment(**data)"),
            ("Fulfilment(*args)", "Fulfilment(code=...)"),
            (
                'Order({"shipping_address": {"city": "Pune"}})',
                'Order(shipping_address=Address(city="Pune"))',
            ),
        ],
    )
    def test_positional(self, tmp_path, line, call):
        fix = fix_of(
            copy(tmp_path, "models.py", "positional.py"), "positional.py", line
        )
        assert f"`{call}`" in fix
        assert "keyword arguments" in fix
        assert fix.endswith(f"{GUIDE}construction-takes-keyword-arguments-only")

    def test_a_dict_beside_a_keyword_can_repeat_it(self, tmp_path):
        root = copy(tmp_path, "models.py", "positional.py")
        repeat = "Remove each key of the dict that the call also passes by keyword."
        assert repeat in fix_of(root, "positional.py", 'Purchase(data, name="y")')
        assert repeat not in fix_of(root, "positional.py", "Order(data)")

    @pytest.mark.parametrize(
        "arguments, call",
        [
            ('{"address_city": "x"}', 'Order(address=Address(city="x"))'),
            (
                '{"address_city": "x", "address_zip": 1, "name": "y"}',
                'Order(address=Address(city="x", zip=1), name="y")',
            ),
            (
                '{"address_city": "x", "address": None}',
                "Order(address=...)",
            ),
            ('{"town": "x"}', "Order(address=...)"),
            (
                '{"items": [first, {"sku": 2}]}',
                "Order(items=[first, OrderItem(sku=2)])",
            ),
            (
                '{"name": "y"}, address={"city": "x"}',
                'Order(name="y", address=Address(city="x"))',
            ),
            ('{"class": 1}', 'Order(**{"class": 1})'),
            ("{1: 2}", "Order(address=...)"),
            ('{"name": "a", "name": "b"}', 'Order(name="b")'),
            ('{"name": "a"}, **more', 'Order(name="a", **more)'),
            ("await load()", "Order(**(await load()))"),
        ],
    )
    def test_the_keywords_are_ones_that_protean_takes(self, tmp_path, arguments, call):
        root = write(
            tmp_path,
            shop=models(
                "class Place(ValueObject):",
                "    city: str | None = None",
                "    zip: int | None = None",
                "    area = String(referenced_as='town')",
                "    region = String(referenced_as='town')",
                "class Order(Aggregate):",
                "    address: Place | None = None",
                "    name: str | None = None",
                "    items: list[OrderItem] = field(default_factory=list)",
                "async def build():",
                f"    Order({arguments})",
                fields="String, field",
            )
            .replace("class Address(ValueObject):\n    city: str | None = None\n", "")
            .replace("Place", "Address"),
        )
        [fix] = [
            entry["remediation"]
            for entry in check(root)
            if entry["code"] == "POSITIONAL_CONSTRUCTION"
        ]
        assert f"`{call}`" in fix
        repeats = "Remove each keyword that the unpacked dict also holds." in fix
        assert repeats is ("**more" in arguments)

    @pytest.mark.parametrize(
        "holder, text",
        [
            ("(await repo.get(1))", "(await repo.get(1)).address.city"),
            ("(a or b)", "(a or b).address.city"),
            ("rows[0]", "rows[0].address.city"),
            ("repo.get(1)", "repo.get(1).address.city"),
        ],
    )
    def test_an_attribute_keeps_the_parentheses_of_its_object(
        self, tmp_path, holder, text
    ):
        lines = "async def show(repo, a, b, rows):", f"    {holder}.address_city"
        root = write(tmp_path, shop=models(*TestCounts.ORDER, *lines))
        assert f"use `{text}`." in one(root)["remediation"]

    @pytest.mark.parametrize(
        "line, text",
        [
            (
                'Order(shipping_address_city="Pune")',
                "`shipping_address=Address(...)`, with `city`",
            ),
            ('Order(town="Pune")', "`shipping_address=Address(...)`, with `area`"),
            ('PlaceOrder(address_city="Pune")', "`address=Address(...)`"),
            (
                "print(order.shipping_address_city)",
                "use `order.shipping_address.city`.",
            ),
            (
                'order.shipping_address_city = "Pune"',
                "read the value as `order.shipping_address.city`. A value object is immutable, so assign a new one to `order.shipping_address`",
            ),
        ],
    )
    def test_flattened(self, tmp_path, line, text):
        fix = fix_of(copy(tmp_path, "models.py", "flattened.py"), "flattened.py", line)
        assert text in fix
        assert fix.endswith(f"{GUIDE}a-value-object-field-takes-only-a-value-object")

    def test_a_name_of_several_fields_lists_each(self, tmp_path):
        root = copy(tmp_path, "models.py", "flattened.py")
        fix = fix_of(root, "flattened.py", "print(order.town)")
        assert "`order.shipping_address.area` or `order.location.area` or" in fix
        assert "`order.address.area`" in fix

    @pytest.mark.parametrize(
        "line, text",
        [
            (
                'Order(shipping_address={"city": "Pune"})',
                'shipping_address=Address(city="Pune")',
            ),
            ("Order(shipping_address=dict(payload))", "shipping_address=Address(...)"),
            ('Order(customer={"name": "A"})', 'customer=Customer(name="A")'),
            ('Order(items=[{"sku": "S1"}])', 'items=[OrderItem(sku="S1")]'),
            (
                'Order(items=[rows[0], {"sku": "S1"}])',
                'items=[rows[0], OrderItem(sku="S1")]',
            ),
            ('order.shipping_address = {"city": "Pune"}', 'Address(city="Pune")'),
            ('order.items = [{"sku": "S1"}]', '[OrderItem(sku="S1")]'),
        ],
    )
    def test_dict(self, tmp_path, line, text):
        fix = fix_of(copy(tmp_path, "models.py", "dicts.py"), "dicts.py", line)
        assert f"`{text}`" in fix
        assert fix.endswith(
            f"{GUIDE}a-constructor-refuses-a-dict-where-an-object-is-expected"
        )

    @pytest.mark.parametrize(
        "value, text",
        [
            ('dict(city="Pune")', 'Address(city="Pune")'),
            ('{"a city": "Pune"}', "Address(...)"),
            ("{**payload}", "Address(...)"),
            ('[{"city": "Pune"}]', 'Address(city="Pune")'),
            ('{\n    "city": "Pune",\n}', 'Address(city="Pune")'),
        ],
    )
    def test_each_way_to_write_a_dict(self, tmp_path, value, text):
        root = write(
            tmp_path, shop=models(*TestCounts.ORDER, f"Order(address={value})")
        )
        entry = one(root)
        assert entry["code"] == "DICT_FOR_OBJECT"
        assert f"`address={text}`" in entry["remediation"]

    @pytest.mark.parametrize(
        "line, key",
        [
            ('dao.filter(shipping_address_city="Pune")', "shipping_address__city"),
            (
                'dao.exclude(shipping_address_city__contains="P")',
                "shipping_address__city__contains",
            ),
            ('dao.order_by("-shipping_address_city")', "-shipping_address__city"),
            (
                'dao.order_by(["name", "shipping_address_city"])',
                "shipping_address__city",
            ),
            ('repo.find_by(full_name="x")', "name"),
            ('dao.filter(Q(full_name="x"))', "name"),
            ('dao.filter(Where(full_name="x"))', "name"),
            ('dao.only("full_name")', "name"),
            ("dao.filter(order=o)", "order_id"),
            ("dao.filter(order__in=ids)", "order_id__in"),
            ('dao.order_by("-seller")', "-seller_ref"),
        ],
    )
    def test_query_key(self, tmp_path, line, key):
        fix = fix_of(copy(tmp_path, "models.py", "queries.py"), "queries.py", line)
        assert f": `{key}`." in fix
        assert fix.endswith(f"{GUIDE}queries-and-indexes-take-domain-names")

    def test_increment(self, tmp_path):
        root = copy(tmp_path, "increments.py")
        unique = "`field(default_factory=..., unique=True)`"
        either = "`field(identifier=True, default_factory=...)` when `identifier` is true, or"
        for text, form in [
            (
                "maybe_key = A(identifier=KEYED, increment=True)",
                f"{either} {unique} when it is false, by hand",
            ),
            (
                'quoted_maybe: "A(identifier=KEYED, increment=True)"',
                f"{either} {unique} when it is false, by hand",
            ),
            (
                "maybe_line = A(identifier=KEYED, increment=True)",
                f"{either} `field(default_factory=...)` when it is false, by hand",
            ),
            (
                "never_key = A(identifier=False, increment=True)",
                f"Write {unique} by hand",
            ),
            ("number = A(increment=True)", unique),
            (
                "key = A(identifier=True, increment=True)",
                "`field(identifier=True, default_factory=...)`",
            ),
            ("NUMBER = A(increment=True)", f"{unique} on each class"),
            ("nested = A(increment=True)", unique),
            ('quoted: "A(increment=True)"', unique),
            (
                'quoted_key: "A(identifier=True, increment=True)"',
                "`field(identifier=True, default_factory=...)`",
            ),
            ('quoted_line: "A(increment=True)"', "`field(default_factory=...)`"),
            ("ledger_number = A(increment=True)", "`field(default_factory=...)`"),
            ("line_number = A(increment=True)", "`field(default_factory=...)`"),
            ("part = A(increment=True)", "`field(default_factory=...)`"),
        ]:
            assert form in fix_of(root, "increments.py", text)
        for fix in fixes(root, "increments.py").values():
            assert "`increment` entry of the migration guide" in fix
            assert fix.endswith(f"{GUIDE}autoincrementtrue-is-removed")

    def test_an_increment_line_is_listed_once(self, tmp_path):
        root = copy(tmp_path, "increments.py")
        result = upgrade("--check", root, "--format", "json")
        listed = [
            (place(e)[1], e["code"])
            for e in json.loads(result.stdout)
            if e["code"] in {"INCREMENT_REMOVED", "OLD_FIELD_FUNCTION"}
        ]
        marks = sorted(marked("increments.py"))
        # The last line holds a ``String`` call too.
        assert listed == [*marks, (marks[-1][0], "OLD_FIELD_FUNCTION")]

    def test_defaults(self, tmp_path):
        found = fixes(copy(tmp_path, "defaults.py"), "defaults.py")
        assert set(found) == {line for line, _code in marked("defaults.py")}
        assert len(found) == 4
        for fix in found.values():
            assert "named factory method" in fix
            assert "Protean no longer calls this method" in fix
            assert fix.endswith(f"{GUIDE}defaults-removed")

    def test_event_sourced(self, tmp_path):
        root = copy(tmp_path, "event_sourced.py")
        fix = fix_of(root, "event_sourced.py", "nickname = String(required=True)")
        assert (
            "Carry the field on the creation event, and assign `self.nickname`" in fix
        )
        assert 'the section "Carry the field on the creation event"' in fix
        assert fix.endswith(f"{GUIDE}carry-the-field-on-the-creation-event")
        assert "so it holds `None`" in fix
        line = 'parent = Reference("Account", required=True)'
        assert "`self.parent_id`" in fix_of(root, "event_sourced.py", line)

    def test_a_filled_list_that_only_the_old_form_replays(self, tmp_path):
        """The run that writes the factory lists the field, and so does the next one."""
        text = models(
            "class Order(Aggregate, event_sourced=True):",
            "    colours = List(default=['red'])",
            fields="List",
        )
        root = write(tmp_path, shop=text)
        assert (
            "so, once the new form gives its default through a function, it holds `None`"
            in one(root)["remediation"]
        )
        assert "EVENT_SOURCED_FIELD_NOT_APPLIED" in upgrade(root).stdout
        assert "default_factory=lambda: ['red']" in (root / "shop.py").read_text()
        assert "so it holds `None`" in one(root)["remediation"]

    def test_findings_are_in_line_order_and_listed_once(self, tmp_path):
        root = write(
            tmp_path,
            shop=models(
                *TestCounts.ORDER,
                "def show(x, dao):",
                "    print(x.address_city, x.address_city)",
                "    dao.filter(address_city=1)",
                "class Late(Aggregate):",
                "    def defaults(self): ...",
                "Order(address={})",
            ),
        )
        assert [place(entry)[1] for entry in check(root)] == [18, 19, 21, 22]


class TestNewForm:
    """The rules read the annotations that the rewrite writes."""

    @pytest.mark.parametrize(
        "annotation",
        [
            "Address | None",
            '"Address | None"',
            "Optional[Address]",
            '"Address"',
            "Shipping",
            "Delivery",
            "Parcel",
            "Union[Address, None]",
            "Annotated[Address, 1]",
        ],
    )
    def test_value_object(self, tmp_path, annotation):
        root = write(
            tmp_path,
            shop="from typing import Annotated, NewType, Optional, Union\n"
            + models(
                "type Shipping = Address | None",
                "Delivery = Address | None",
                'Parcel = NewType("Parcel", Address)',
                "class Order(Aggregate):",
                f"    ship: {annotation}",
                'Order(ship_city="Pune")',
                'Order(ship={"city": "Pune"})',
            ),
        )
        assert [(place(e)[1], e["code"]) for e in check(root)] == [
            (20, "FLATTENED_VALUE_OBJECT_NAME"),
            (21, "DICT_FOR_OBJECT"),
        ]

    @pytest.mark.parametrize(
        "annotation, fix",
        [
            ("list[OrderItem]", 'items=[OrderItem(sku="S1")]'),
            ('list["OrderItem"]', 'items=[OrderItem(sku="S1")]'),
            ('"list[OrderItem]"', 'items=[OrderItem(sku="S1")]'),
            ("OrderItem | None", 'items=OrderItem(sku="S1")'),
        ],
    )
    def test_children(self, tmp_path, annotation, fix):
        root = write(
            tmp_path,
            shop=models(
                "class Order(Aggregate):",
                f"    items: {annotation} = field(default_factory=list)",
                'Order(items=[{"sku": "S1"}])',
            ),
        )
        assert f"`{fix}`" in one(root)["remediation"]

    @pytest.mark.parametrize(
        "annotation",
        [
            "dict[str, Any]",
            "list[Address]",
            "Address | dict",
            "Any",
            "Unknown",
            "Payload",
            "'not a type'",
            "1",
        ],
    )
    def test_a_field_that_can_hold_a_dict_clears_its_name(self, tmp_path, annotation):
        """An assignment to ``address`` can name either field, so it gives no finding."""
        root = write(
            tmp_path,
            shop="from typing import Any\n"
            + models(
                *TestCounts.ORDER,
                "class Payload: ...",
                "class Other(Aggregate):",
                f"    address: {annotation}",
                "def change(b):",
                '    b.address = {"city": "Pune"}',
            ),
        )
        assert check(root) == []

    @pytest.mark.parametrize(
        "custom, count",
        [
            ("Custom(dict)", 0),
            ("Custom(Payload)", 0),
            ("Custom(str)", 1),
            ("List()", 0),
            ("ValueObjectList(content_type=Address)", 0),
        ],
    )
    def test_an_old_field_can_hold_a_dict(self, tmp_path, custom, count):
        root = write(
            tmp_path,
            shop="from protean.fields import Custom, List, ValueObjectList\n"
            + models(
                *TestCounts.ORDER,
                "class Payload: ...",
                "class Other(Aggregate):",
                f"    address = {custom}",
                "def change(b):",
                '    b.address = {"city": "Pune"}',
            ),
        )
        found = [entry["code"] for entry in check(root)]
        assert found.count("DICT_FOR_OBJECT") == count

    @pytest.mark.parametrize(
        "annotation", ["str", "Size", "datetime", "ClassVar[dict]"]
    )
    def test_a_plain_field_does_not_clear_its_name(self, tmp_path, annotation):
        root = write(
            tmp_path,
            shop="from datetime import datetime\nfrom enum import Enum\n"
            "from typing import ClassVar\n"
            + models(
                *TestCounts.ORDER,
                "class Size(Enum):",
                "    SMALL = 1",
                "class Other(Aggregate):",
                f"    address: {annotation}",
                "def change(b):",
                '    b.address = {"city": "Pune"}',
            ),
        )
        assert one(root)["code"] == "DICT_FOR_OBJECT"

    @pytest.mark.parametrize(
        "statement", ["b.address: Address = {}", "b.other = b.address = {}"]
    )
    def test_each_way_to_assign_a_dict(self, tmp_path, statement):
        lines = "def change(b):", f"    {statement}"
        root = write(tmp_path, shop=models(*TestCounts.ORDER, *lines))
        assert one(root)["code"] == "DICT_FOR_OBJECT"

    @pytest.mark.parametrize(
        "aliases",
        [
            ["type Loop = Other", "type Other = Loop"],
            [
                "type Alias0 = Address",
                *(f"type Alias{n} = Alias{n - 1}" for n in range(1, 300)),
                "type Loop = Alias299",
            ],
        ],
        ids=["cycle", "long chain"],
    )
    def test_an_alias_that_the_command_does_not_follow(self, tmp_path, aliases):
        root = write(
            tmp_path,
            shop=models(
                *aliases,
                "class Order(Aggregate):",
                "    address: Loop",
                "Order(address={})",
            ),
        )
        assert check(root) == []


class TestCollisions:
    """A name that some element uses is no flattened or stored name, and a queryable one no association name."""

    READS = "def show(x, dao):\n    x.customer_id\n    dao.filter(customer_id=1)\n"
    HOLDER = (
        "class Person(ValueObject):\n    id: str\n"
        "class Order(Aggregate):\n    customer: Person | None = None\n"
    )

    def test_the_flattened_name_alone_is_reported(self, tmp_path):
        root = write(tmp_path, shop=models(self.HOLDER, self.READS))
        assert [entry["code"] for entry in check(root)] == [
            "FLATTENED_VALUE_OBJECT_NAME",
            "STORED_NAME_QUERY_KEY",
        ]

    def test_an_attribute_that_protean_gives_an_aggregate_is_not_reported(
        self, tmp_path
    ):
        holder = (
            "class Stamp(ValueObject):\n"
            "    number: str = String(referenced_as='_version')\n"
            "    code: str = String(referenced_as='stamp_code')\n"
            "class Letter(Aggregate):\n    stamp: Stamp | None = None\n"
        )
        reads = "def show(letter):\n    letter._version\n    letter.stamp_code\n"
        root = write(tmp_path, shop=models(holder, reads, fields="String"))
        found = [
            entry["remediation"]
            for entry in check(root)
            if entry["code"] == "FLATTENED_VALUE_OBJECT_NAME"
        ]
        assert len(found) == 1
        assert "`letter.stamp.code`" in found[0]

    @pytest.mark.parametrize(
        "body",
        [
            "    customer_id: str",
            "    @property\n    def customer_id(self): ...",
            "    customer = Reference('Buyer')",
            "    buyer = Reference('Buyer', referenced_as='customer_id')",
        ],
    )
    def test_another_element_has_the_name(self, tmp_path, body):
        root = write(
            tmp_path,
            shop=models(self.HOLDER, self.READS, fields="Reference"),
            other="from protean import Aggregate\nfrom protean.fields import Reference\n"
            "class Buyer(Aggregate): ...\n"
            f"class Visit(Aggregate):\n{body}\n",
        )
        codes = [e["code"] for e in check(root)]
        assert codes == []

    @pytest.mark.parametrize(
        ("body", "found"),
        [
            ("    customer_id: str", []),
            ("    buyer = Reference('Buyer', referenced_as='customer_id')", []),
            (
                "    @property\n    def customer_id(self): ...",
                ["ASSOCIATION_NAME_QUERY_KEY"],
            ),
        ],
    )
    def test_an_association_name_on_another_element(self, tmp_path, body, found):
        root = write(
            tmp_path,
            shop="from protean import Aggregate\nfrom protean.fields import Reference\n"
            "class Buyer(Aggregate): ...\n"
            "class Order(Aggregate):\n    customer_id = Reference('Buyer')\n"
            f"class Visit(Aggregate):\n{body}\n"
            "def show(dao):\n    dao.filter(customer_id=1)\n",
        )
        assert [entry["code"] for entry in check(root)] == found

    def test_the_link_that_a_parent_adds_is_right(self, tmp_path):
        text = models(
            "class Header(ValueObject):",
            "    id: str",
            "class Basket(Aggregate):",
            "    order: Header | None = None",
            "class Order(Aggregate):",
            "    items: list[OrderItem] = field(default_factory=list)",
            "def show(x):",
            "    x.order_id",
        )
        assert check(write(tmp_path, shop=text)) == []

    def test_the_identifier_that_protean_adds_is_right(self, tmp_path):
        text = models(
            "class Header(ValueObject):",
            "    code = String(referenced_as='id')",
            "class Basket(Aggregate):",
            "    header: Header | None = None",
            "def show(x):",
            "    x.id",
            fields="String",
        )
        assert check(write(tmp_path, shop=text)) == []

    def test_a_stored_name_that_another_element_declares(self, tmp_path):
        text = models(
            "class Order(Aggregate):",
            "    name = String(referenced_as='label')",
            "class Other(Aggregate):",
            "    label: str | None = None",
            "dao.filter(label=1)",
            fields="String",
        )
        assert check(write(tmp_path, shop=text)) == []

    @pytest.mark.parametrize("other, codes", [("order: str", []), ("x: str", [1])])
    def test_an_association_name_that_another_element_declares(
        self, tmp_path, other, codes
    ):
        text = models(
            "class Line(Entity, part_of='Order'):",
            "    order = Reference('Order')",
            "class Order(Aggregate):",
            f"    {other}",
            "dao.filter(order=1)",
            fields="Reference",
        )
        assert len(check(write(tmp_path, shop=text))) == len(codes)


class TestQueries:
    def test_a_link_takes_the_name_of_the_target_identifier(self, tmp_path):
        text = models(
            "class Customer(Aggregate):",
            "    code: str = field(identifier=True, max_length=9)",
            "class Order(Aggregate):",
            "    buyer = Reference(Customer)",
            "dao.filter(buyer=1)",
            fields="Reference, field",
        )
        assert ": `buyer_code`." in one(write(tmp_path, shop=text))["remediation"]

    @pytest.mark.parametrize(
        "statement, count",
        [
            ("from protean import Q as Where", 1),
            ("from protean import F as Where", 0),
            ("from vendor import Q as Where", 0),
            ("from .protean import Q as Where", 0),
        ],
    )
    def test_an_alias_of_q(self, tmp_path, statement, count):
        lines = statement, *TestCounts.ORDER, "Where(address_city=1)"
        assert len(check(write(tmp_path, shop=models(*lines)))) == count

    @pytest.mark.parametrize("parameter, count", [("other", 0), ("shop", 1)])
    def test_an_attribute_of_a_module(self, tmp_path, parameter, count):
        lines = "import shop", f"def show({parameter}):", "    shop.address_city"
        root = write(tmp_path, shop=models(*TestCounts.ORDER), use="\n".join(lines))
        assert len(check(root)) == count


class TestNames:
    """A call counts when its name leads to one element class of the project."""

    @pytest.mark.parametrize(
        "text, count",
        [
            ("from shop.models import Order\nOrder(data)", 1),
            ("from shop.models import Order as O\nO(data)", 1),
            ("import shop.models\nshop.models.Order(data)", 1),
            ("from shop import models as m\nm.Order(data)", 1),
            ("from shop.api import Order\nOrder(data)", 1),
            ("from shop.models import *\nOrder(data)", 1),
            ("from other.models import Order\nOrder(data)", 0),
            ("from shop.models import Order\nOrder = make()\nOrder(data)", 0),
            ("from shop.models import Order\ndef f(Order): Order(data)", 0),
            ("def f():\n    from shop.models import Order\n    Order(data)", 1),
            ("Order(data)", 0),
            ("from shop.models import Plain\nPlain(data)", 0),
        ],
    )
    def test_imports(self, tmp_path, text, count):
        package = tmp_path / "shop"
        package.mkdir()
        (package / "__init__.py").touch()
        (package / "models.py").write_text(
            models("class Order(Aggregate):", "    name: str", "class Plain: ...")
        )
        (package / "api.py").write_text("from shop.models import Order\n")
        (package / "use.py").write_text(text + "\n")
        entries = check(tmp_path)
        assert [entry["code"] for entry in entries] == (
            ["POSITIONAL_CONSTRUCTION"] * count
        )

    def test_a_registered_class(self, tmp_path):
        """The call that registers a class passes it by position, and is no construction."""
        text = (
            "from protean import Domain\nfrom protean.fields import String\n"
            'domain = Domain(name="Shop")\n'
            "@domain.aggregate\nclass Order:\n    name = String()\n"
            "class Buyer:\n    name = String()\n"
            "domain.aggregate(Buyer)\n"
            "Order(data)\n"
            "Buyer(data)\n"
        )
        entries = check(write(tmp_path, shop=text))
        assert [place(entry)[1] for entry in entries] == [10, 11]

    def test_a_subclass_has_the_fields_of_its_base(self, tmp_path):
        root = write(
            tmp_path,
            shop=models(
                *TestCounts.ORDER,
                "class Late(Order): ...",
                "class Bare(Order):",
                "    address = None",
                'Late(address_city="Pune")',
                'Bare(address={"city": "Pune"})',
            ),
        )
        assert place(one(root)) == ("shop.py", 20)

    def test_a_file_alone_reads_the_classes_of_its_project(self, tmp_path):
        root = copy(tmp_path, "models.py", "positional.py")
        entries = check(root / "positional.py")
        assert {place(entry)[1] for entry in entries} == {
            line for line, _code in marked("positional.py")
        }


class TestEventSourced:
    HEAD = "from protean import Domain, apply as on\nimport protean\n"

    @pytest.mark.parametrize(
        "text, count",
        [
            ("class A(Aggregate, event_sourced=True):\n    owner: str", 1),
            ("class A(Aggregate):\n    owner: str", 0),
            ("class A(Aggregate, event_sourced=FLAG):\n    owner: str", 0),
            (
                "class A(Aggregate, event_sourced=False, is_event_sourced=True):\n    owner: str",
                0,
            ),
            ("@domain.aggregate(event_sourced=True)\nclass A:\n    owner: str", 1),
            (
                "class P(Aggregate, abstract=True, event_sourced=True): ...\nclass A(P):\n    owner: str",
                0,
            ),
            (
                "class A(Aggregate, event_sourced=True):\n    owner: str\n    @protean.apply\n    def f(self, e): self.owner = 1",
                0,
            ),
            (
                "class A(Aggregate, event_sourced=True):\n    owner: str\n    @other\n    def f(self, e): self.owner = 1",
                1,
            ),
            (
                "class A(Aggregate, event_sourced=True):\n    owner: str\n    @on\n    def f(self, e): self.owner: str",
                1,
            ),
            (
                "class A(Aggregate, event_sourced=True):\n    owner: str\n    @on\n    def f(self, e): (self.owner, x) = e",
                0,
            ),
            ("class A(Aggregate, dict, event_sourced=True):\n    owner: str", 0),
            (
                "from vendor import Mixin\nclass P(Mixin, Aggregate, abstract=True): ...\nclass A(P, event_sourced=True):\n    owner: str",
                0,
            ),
            (
                "class A(Entity, part_of='B', event_sourced=True):\n    owner: str",
                0,
            ),
            (
                "from vendor import apply as put\nclass A(Aggregate, event_sourced=True):\n    owner: str\n    @put\n    def f(self, e): self.owner = 1",
                1,
            ),
            (
                "class A(Aggregate, event_sourced=True):\n    owner: str\n    @on\n    def f(self, e): setattr(e, 'owner', 1)",
                1,
            ),
            (
                "class A(Aggregate, event_sourced=True):\n    owner: str\n    @on\n    def f(self, e):\n        def g(self): self.owner = 1",
                1,
            ),
            (
                "class A(Aggregate, event_sourced=True):\n    owner: str\n    @on\n    def f(self, e):\n        class G:\n            def g(self): self.owner = 1",
                1,
            ),
            (
                "class A(Aggregate, event_sourced=True):\n    owner: str\n    @on\n    def f(self, e): return lambda: setattr(self, 'owner', 1)",
                1,
            ),
            (
                "class A(Aggregate, event_sourced=True):\n    owner: str\n    @on\n    def f(self, e):\n        with e:\n            if e: self.owner = 1",
                0,
            ),
            (
                "class A(Aggregate, event_sourced=True):\n    if True:\n        owner: str\n        @on\n        def f(self, e): self.owner = 1",
                0,
            ),
            (
                "class P[T](Aggregate, abstract=True): ...\nclass A(P[int], event_sourced=True):\n    owner: str",
                1,
            ),
        ],
    )
    def test_the_aggregate_and_its_methods(self, tmp_path, text, count):
        source = self.HEAD + models("domain = Domain()", text)
        entries = check(write(tmp_path, shop=source))
        assert [e["code"] for e in entries] == (
            ["EVENT_SOURCED_FIELD_NOT_APPLIED"] * count
        )

    @pytest.mark.parametrize(
        "statement, count",
        [
            ("x = String(required=True, default=None)", 0),
            ("x = String(default=list)", 0),
            ("x = String(default=make)", 1),
            ("x = String(default=unknown)", 0),
            ("x = String(default_factory=make)", 1),
            ("x = List(default_factory=list)", 0),
            ("x = String(required=FLAG)", 0),
            ("x = Auto(**OPTIONS)", 0),
            ("x = Auto(default='web')", 0),
            ("x = Auto(default=None)", 1),
            ("x = Auto(default=make)", 1),
            ("x = Dict(default={})", 0),
            ("x = List(default=[])", 0),
            ("x = String(default=set())", 0),
            ("x = List(default=['red'])", 1),
            ("x = Dict(default={'a': 1})", 1),
            ("x = List(default=COLOURS)", 1),
            ("x = String(default=lambda: 'a')", 1),
            ("x = DateTime(auto_now=True, required=True)", 0),
            ("x = DateTime(auto_now_add=True, required=True)", 0),
            ("x = Reference('Missing', required=True)", 0),
            ("x = Reference('Missing', referenced_as='y', required=True)", 1),
            ("x: str = field(identifier=True, max_length=3, default='a')", 1),
            ("x: dict[str, int] = field(default_factory=dict)", 0),
            ("x: set[str] = field(default_factory=set)", 0),
            ("x = ValueObject(Address, required=True)", 1),
            ("x = make()", 0),
            ("x: str = field(**OPTIONS)", 0),
            ("x: str = field(identifier=True, max_length=3)", 1),
            ("x: Unknown", 0),
            ("x: str = make()", 0),
            ("x: Shared", 0),
            ("x: list[str]", 1),
            ("x: OrderItem", 1),
            ("x: OrderItem = field(description='The first item')", 1),
            ("x: OrderItem | None = None", 0),
            ("x: list[OrderItem]", 0),
            ("x: Literal[False]", 1),
            ("x: Literal[True, False]", 1),
            ("x: Literal['a', None]", 0),
            ("x: str = field(default='open', default_factory=None)", 0),
            ("x: str = field(default_factory=None)", 1),
        ],
    )
    def test_the_value_before_the_first_event(self, tmp_path, statement, count):
        text = "from typing import Annotated, Literal\n" + models(
            "def make(): ...",
            "COLOURS = ['red']",
            "Shared = Annotated[str, field(default_factory=make)]",
            "class A(Aggregate, event_sourced=True):",
            f"    {statement}",
            fields="Auto, DateTime, Dict, List, Reference, String, ValueObject, field",
        ).replace("Entity, ValueObject,", "Entity, ValueObject as VO,").replace(
            "Address(ValueObject)", "Address(VO)"
        )
        found = [entry["code"] for entry in check(write(tmp_path, shop=text))]
        assert found.count("EVENT_SOURCED_FIELD_NOT_APPLIED") == count

    @pytest.mark.parametrize(
        "head, field_call, rest, count",
        [
            (
                "from builtins import list as empty",
                "field(default_factory=empty)",
                "",
                0,
            ),
            ("import builtins", "field(default_factory=builtins.list)", "", 0),
            ("empty = list", "field(default_factory=empty)", "", 0),
            ("empty = other\nother = empty", "field(default_factory=empty)", "", 1),
            ("def list(): ...", "field(default_factory=list)", "", 1),
            ("from vendor import list", "field(default_factory=list)", "", 1),
            ("", "field(default_factory=list)", "def list(self): ...", 0),
            (
                "from builtins import list as empty",
                "List(default_factory=empty)",
                "",
                0,
            ),
            ("def list(): ...", "List(default_factory=list)", "", 1),
            ("def list(): ...", "List(default=list)", "", 1),
            ("", "List(default=list)", "def list(self): ...", 0),
        ],
    )
    def test_a_collection_factory_is_known_by_what_its_name_binds(
        self, tmp_path, head, field_call, rest, count
    ):
        annotation = ": tuple[str, ...]" if field_call.startswith("field") else ""
        text = models(
            head,
            "class A(Aggregate, event_sourced=True):",
            f"    x{annotation} = {field_call}",
            f"    {rest}",
            fields="List, field",
        )
        assert len(check(write(tmp_path, shop=text))) == count

    def test_a_factory_that_the_class_body_binds_first(self, tmp_path):
        text = models(
            "class A(Aggregate, event_sourced=True):",
            "    def list(): ...",
            "    x: tuple[str, ...] = field(default_factory=list)",
        )
        assert place(one(write(tmp_path, shop=text))) == ("shop.py", 16)

    @pytest.mark.parametrize(
        "default, count",
        [("next_code", 1), ("Codes.next_code", 1), ("CODE", 0), ("vendor_code", 0)],
    )
    def test_a_default_from_another_module(self, tmp_path, default, count):
        root = write(
            tmp_path,
            codes="CODE = 'a'\ndef next_code(): ...\n"
            "class Codes:\n    @staticmethod\n    def next_code(): ...\n",
            shop="from codes import CODE, Codes, next_code\n"
            "from vendor import vendor_code\n"
            + models(
                "class A(Aggregate, event_sourced=True):",
                f"    x = String(default={default})",
                fields="String",
            ),
        )
        assert len(check(root)) == count

    def test_an_inherited_field_and_method(self, tmp_path):
        root = write(
            tmp_path,
            base=models(
                "class Base(Aggregate, abstract=True):",
                "    owner: str",
                "    region: str",
                "    @apply",
                "    def moved(self, event): self.region = event.region",
            ),
            shop="from base import Base\n"
            "class A(Base, event_sourced=True): ...\n"
            "class B(Base, event_sourced=True): ...\n",
        )
        assert place(one(root)) == ("base.py", 15)
