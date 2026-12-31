"""Test the PLAIN_ALIAS_FIELD_TYPE rule of ``protean check``.

The rule reads source, so the elements come from files: the packages
:mod:`tests.ir.support.plain_alias_domain` and ``tests/ir/support/plain_alias_shop``,
or a package that a test writes.
"""

import importlib
import json
import sys
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from textwrap import dedent
from typing import Annotated, Any, Literal, NewType
from uuid import UUID

import pytest

from protean import Domain
from protean.ir.analysis import plain_aliases
from protean.ir.analysis.plain_aliases import _is_plain
from protean.ir.builder import IRBuilder
from protean.ir.diagnostics import DiagnosticCode
from protean.utils.globals import current_domain
from tests.cli.forked_check import run_check
from tests.ir.support import plain_alias_domain as _pkg
from tests.ir.support.plain_alias_domain import inherited, reported, types, unreported

CODE = DiagnosticCode.PLAIN_ALIAS_FIELD_TYPE

ROOT = str(Path(_pkg.__file__).parent)
TYPES = types.__name__


def _build(*elements: type, root_path: str = ROOT, lint: dict | None = None) -> dict:
    domain = Domain(name="PlainAlias", root_path=root_path)
    if lint is not None:
        domain.config["lint"] = lint
    for element in elements:
        domain.register(element)
    try:
        domain.init(traverse=False)
        return IRBuilder(domain).build()
    finally:
        domain.close()


def _found(ir: dict) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == CODE]


def _fields(ir: dict) -> list[tuple[str, str]]:
    return [(d["element"].rpartition(".")[2], d["field"]) for d in _found(ir)]


def _message(cls: str, field: str, alias: str, module: str, statement: str) -> str:
    return (
        f"Field `{field}` of `{cls}` uses the plain alias `{alias}` from `{module}`, "
        f"so the IR records no name for its type. Declare `{statement}`."
    )


@pytest.fixture
def shop(tmp_path, monkeypatch):
    """Return a function that writes the package ``alias_shop`` and builds its IR.

    The function takes the source of each file and the elements to register, each
    written ``module:Class``.
    """
    monkeypatch.syspath_prepend(str(tmp_path))
    root = tmp_path / "alias_shop"

    def build(files: dict[str, str], *elements: str, broken: str | None = None) -> dict:
        for name, source in {"__init__.py": "", **files}.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(dedent(source), encoding="utf-8")
        importlib.invalidate_caches()
        classes = []
        for element in elements:
            module, _, name = element.partition(":")
            loaded = importlib.import_module(f"alias_shop.{module}")
            classes.append(getattr(loaded, name))
        if broken is not None:
            (root / broken).write_text("def broken(:\n", encoding="utf-8")
        return _build(*classes, root_path=str(root))

    yield build
    for name in [n for n in sys.modules if n.startswith("alias_shop")]:
        del sys.modules[name]


_ORDER = """
    from protean import Aggregate
    {imports}

    class Order(Aggregate):
        customer_id: {annotation}
"""


def _order(imports: str, annotation: str = "CustomerId") -> str:
    return _ORDER.format(imports=imports, annotation=annotation)


class TestReportedFields:
    def test_the_finding_names_the_alias_its_module_and_the_type_statement(self):
        ir = _build(reported.Order)

        findings = _found(ir)
        assert len(findings) == 1
        # The registry adds the rationale and the fix under ``rule``.
        assert {k: v for k, v in findings[0].items() if k != "rule"} == {
            "code": "PLAIN_ALIAS_FIELD_TYPE",
            "level": "warning",
            "category": "aggregate_design",
            "element": f"{reported.__name__}.Order",
            "field": "customer_id",
            "message": _message(
                "Order", "customer_id", "CustomerId", TYPES, "type CustomerId = str"
            ),
            "suggestion": "type CustomerId = str",
            "teaching_skills": ["add-field"],
        }

    @pytest.mark.parametrize(
        ("cls", "field", "alias", "module", "value"),
        [
            (reported.ProductOrder, "product_id", "ProductId", TYPES, "str"),
            (reported.OptionalOrder, "customer_id", "CustomerId", TYPES, "str"),
            (reported.ListOrder, "customer_ids", "CustomerId", TYPES, "str"),
            (reported.DictOrder, "by_region", "CustomerId", TYPES, "str"),
            (reported.ReexportedOrder, "customer_id", "CustomerId", TYPES, "str"),
            (
                reported.DeepOrder,
                "line_id",
                "LineId",
                f"{_pkg.__name__}.sales.lines.types",
                "str",
            ),
            (reported.DerivedOrder, "derived_id", "DerivedId", TYPES, "BaseId"),
            (reported.PayloadOrder, "payload", "Payload", TYPES, "dict[str, Any]"),
            (reported.CodesOrder, "codes", "Codes", TYPES, "list[str]"),
            (reported.MaybeOrder, "code", "MaybeCode", TYPES, "Optional[str]"),
            (reported.LocalOrder, "local_id", "LocalId", reported.__name__, "str"),
            (reported.QuotedOrder, "customer_id", "CustomerId", TYPES, "str"),
            (reported.RenamedOrder, "customer_id", "CustomerId", TYPES, "str"),
            (reported.DottedOrder, "customer_id", "CustomerId", TYPES, "str"),
            (reported.PackageDottedOrder, "customer_id", "CustomerId", TYPES, "str"),
            (reported.FieldFunctionOrder, "customer_id", "CustomerId", TYPES, "str"),
        ],
        ids=lambda value: value.__name__ if isinstance(value, type) else "",
    )
    def test_each_way_to_write_the_alias_is_reported(
        self, cls, field, alias, module, value
    ):
        ir = _build(cls)

        assert _fields(ir) == [(cls.__name__, field)]
        finding = _found(ir)[0]
        statement = f"type {alias} = {value}"
        assert finding["message"] == _message(
            cls.__name__, field, alias, module, statement
        )
        assert finding["suggestion"] == statement

    def test_entity_value_object_event_and_command_fields_are_reported(self):
        ir = _build(
            reported.Order,
            reported.OrderLine,
            reported.Buyer,
            reported.OrderPlaced,
            reported.PlaceOrder,
        )

        assert sorted(_fields(ir)) == [
            ("Buyer", "customer_id"),
            ("Order", "customer_id"),
            ("OrderLine", "product_id"),
            ("OrderPlaced", "customer_id"),
            ("PlaceOrder", "customer_id"),
        ]

    def test_one_finding_names_every_alias_of_a_field_in_source_order(self):
        ir = _build(reported.TwoAliasOrder)

        assert _fields(ir) == [("TwoAliasOrder", "document")]
        finding = _found(ir)[0]
        assert finding["message"] == (
            "Field `document` of `TwoAliasOrder` uses the plain alias `Payload` "
            f"from `{TYPES}`, and the plain alias `Items` from `{TYPES}`, so the "
            "IR records no name for its type. Declare "
            "`type Document = dict[str, Any] | list[Any]`, and write the field in "
            "`TwoAliasOrder` as `document: Document`."
        )
        assert finding["suggestion"] == (
            "type Document = dict[str, Any] | list[Any]\ndocument: Document"
        )

    def test_each_field_of_an_element_gets_its_own_finding(self, shop):
        ir = shop(
            {
                "orders.py": """
                    from protean import Aggregate

                    CustomerId = str

                    class Order(Aggregate):
                        buyer_id: CustomerId | None
                        guest_ids: list[CustomerId]
                """
            },
            "orders:Order",
        )

        assert _fields(ir) == [("Order", "buyer_id"), ("Order", "guest_ids")]
        assert [d["suggestion"] for d in _found(ir)] == ["type CustomerId = str"] * 2

    @pytest.mark.parametrize(
        "simple",
        [
            str,
            int,
            float,
            bool,
            Decimal,
            date,
            datetime,
            time,
            timedelta,
            bytes,
            UUID,
        ],
    )
    def test_an_alias_of_each_simple_type_is_reported(self, shop, simple):
        imports = (
            ""
            if simple.__module__ == "builtins"
            else f"from {simple.__module__} import {simple.__name__}\n    "
        )
        ir = shop(
            {"orders.py": _order(f"{imports}CustomerId = {simple.__name__}")},
            "orders:Order",
        )

        assert [d["suggestion"] for d in _found(ir)] == [
            f"type CustomerId = {simple.__name__}"
        ]

    def test_the_key_of_a_dict_alias_can_be_an_enum(self, shop):
        """A field function lets a class hold a ``dict`` whose key is not ``str``."""
        ir = shop(
            {
                "orders.py": """
                    from enum import Enum
                    from protean import Aggregate
                    from protean.fields import FieldSpec

                    class Status(Enum):
                        OPEN = "open"

                    Counts = dict[Status, int]
                    Latest = dict[str, Status]

                    class Order(Aggregate):
                        counts: Counts = FieldSpec(dict)
                        latest: Latest
                """
            },
            "orders:Order",
        )

        assert [(d["field"], d["suggestion"]) for d in _found(ir)] == [
            ("counts", "type Counts = dict[Status, int]")
        ]

    def test_an_alias_under_a_symlinked_folder_is_reported(self, shop, tmp_path):
        """The domain's root path goes through a link, and the modules' own paths do not."""
        shop({"orders.py": _order("CustomerId = str")}, "orders:Order")
        link = tmp_path / "link"
        link.symlink_to(tmp_path, target_is_directory=True)
        orders = importlib.import_module("alias_shop.orders")

        ir = _build(orders.Order, root_path=str(link / "alias_shop"))

        assert _fields(ir) == [("Order", "customer_id")]

    def test_a_module_imported_through_a_symlink_is_placed_by_its_real_file(
        self, shop, tmp_path
    ):
        for folder in (tmp_path / "alias_shop" / "real", tmp_path / "elsewhere"):
            folder.mkdir(parents=True)
            (folder / "names.py").write_text("CustomerId = str\n", encoding="utf-8")
            link = tmp_path / "alias_shop" / f"{folder.name}_link"
            link.symlink_to(folder, target_is_directory=True)

        ir = shop(
            {
                "orders.py": """
                    from protean import Aggregate
                    from alias_shop.elsewhere_link.names import CustomerId as Outside
                    from alias_shop.real_link.names import CustomerId as Inside

                    class Order(Aggregate):
                        inside: Inside
                        outside: Outside
                """
            },
            "orders:Order",
        )

        assert _fields(ir) == [("Order", "inside")]

    @pytest.mark.parametrize(
        ("imports", "annotation"),
        [
            (
                "from typing import Dict as D\n    CustomerId = str",
                "D[str, CustomerId]",
            ),
            (
                "from typing import Dict\n    D = Dict\n    CustomerId = str",
                "D[str, CustomerId]",
            ),
            (
                "from typing import TypeAlias as TA\n    CustomerId: TA = str",
                "CustomerId",
            ),
            (
                "if False: from typing import TypeAlias\n    CustomerId: TypeAlias = str",
                "CustomerId",
            ),
        ],
    )
    def test_a_typing_name_is_read_by_the_object_it_holds(
        self, shop, imports, annotation
    ):
        source = "\n    from __future__ import annotations" + _order(
            imports, annotation
        )

        assert _fields(shop({"orders.py": source}, "orders:Order")) == [
            ("Order", "customer_id")
        ]

    def test_two_names_for_one_alias_are_one_alias(self, shop):
        ir = shop(
            {
                "names.py": "CustomerId = str\n",
                "orders.py": """
                    from protean import Aggregate
                    from protean.fields import FieldSpec
                    from alias_shop.names import CustomerId, CustomerId as BuyerId

                    class Order(Aggregate):
                        customer_id: CustomerId | BuyerId = FieldSpec(str)
                """,
            },
            "orders:Order",
        )

        (finding,) = _found(ir)
        assert finding["message"] == _message(
            "Order",
            "customer_id",
            "CustomerId",
            "alias_shop.names",
            "type CustomerId = str",
        )
        assert finding["suggestion"] == "type CustomerId = str"

    def test_the_suggested_name_differs_from_a_type_inside_it(self, shop):
        ir = shop(
            {
                "names.py": "from decimal import Decimal\nPrice = Decimal\n",
                "orders.py": """
                    from protean import Aggregate
                    from alias_shop.names import Price

                    class Order(Aggregate):
                        decimal: list[Price | None]
                """,
            },
            "orders:Order",
        )

        assert [d["suggestion"] for d in _found(ir)] == [
            "type DecimalType = list[Decimal | None]\ndecimal: DecimalType"
        ]

    def test_the_suggested_name_differs_from_a_star_imported_name(self, shop):
        ir = shop(
            {
                "names.py": "CustomerIds = 3",
                "types.py": "CustomerId = str",
                "orders.py": """
                    from protean import Aggregate
                    from alias_shop.names import *
                    from alias_shop.types import CustomerId

                    class Order(Aggregate):
                        customer_ids: list[CustomerId | None]
                """,
            },
            "orders:Order",
        )

        assert [d["suggestion"] for d in _found(ir)] == [
            "type CustomerIdsType = list[str | None]\ncustomer_ids: CustomerIdsType"
        ]

    def test_an_alias_that_a_star_import_leaves_alone_is_reported(self, shop):
        """The names a ``*`` import binds are those in ``__all__``, or the public ones."""
        ir = shop(
            {
                "names.py": "BuyerId = str",
                "listed.py": "__all__ = ['Other']\nOther = CustomerId = int",
                "public.py": "Another = _GuestId = int",
                "orders.py": """
                    from protean import Aggregate
                    from alias_shop.names import BuyerId

                    CustomerId = str
                    _GuestId = str
                    from alias_shop.listed import *
                    from .public import *

                    class Order(Aggregate):
                        buyer_id: BuyerId
                        customer_id: CustomerId
                        guest_id: _GuestId
                """,
            },
            "orders:Order",
        )

        assert _fields(ir) == [
            ("Order", "buyer_id"),
            ("Order", "customer_id"),
            ("Order", "guest_id"),
        ]

    @pytest.mark.parametrize("value", ["field()", '"unknown"'])
    def test_an_annotation_and_a_later_value_in_one_class_body(self, shop, value):
        """Python joins ``x: T`` and a later ``x = v`` into one declaration."""
        ir = shop(
            {
                "orders.py": f"""
                    from protean import Aggregate
                    from protean.fields import field

                    CustomerId = str

                    class Order(Aggregate):
                        customer_id: CustomerId
                        customer_id = {value}
                """
            },
            "orders:Order",
        )

        assert _fields(ir) == [("Order", "customer_id")]
        assert _found(ir)[0]["suggestion"] == "type CustomerId = str"

    def test_the_reported_domain_still_stores_the_aggregate(self):
        domain = Domain(name="PlainAliasRuns", root_path=ROOT)
        domain.register(reported.Order)
        domain.init(traverse=False)
        try:
            with domain.domain_context():
                order = reported.Order(customer_id="c1", note="gift")
                current_domain.repository_for(reported.Order).add(order)
                stored = current_domain.repository_for(reported.Order).get(order.id)
                assert stored.customer_id == "c1"
        finally:
            domain.close()

    def test_an_import_of_a_dotted_module_is_followed(self, shop):
        ir = shop(
            {
                "names.py": "CustomerId = str\n",
                "plain.py": _order(
                    "import alias_shop.names", "alias_shop.names.CustomerId"
                ),
                "renamed.py": _order(
                    "import alias_shop.names as n", "n.CustomerId"
                ).replace("Order", "Renamed"),
                "relative.py": _order(
                    "from . import names", "names.CustomerId"
                ).replace("Order", "Relative"),
            },
            "plain:Order",
            "renamed:Renamed",
            "relative:Relative",
        )

        assert sorted(_fields(ir)) == [
            ("Order", "customer_id"),
            ("Relative", "customer_id"),
            ("Renamed", "customer_id"),
        ]
        assert {d["suggestion"] for d in _found(ir)} == {"type CustomerId = str"}

    def test_a_package_that_imports_its_own_submodule_is_followed(self, shop):
        ir = shop(
            {
                "__init__.py": "from . import names\n",
                "names.py": "CustomerId = str\n",
                "orders.py": _order("from alias_shop import names", "names.CustomerId"),
            },
            "orders:Order",
        )

        assert _fields(ir) == [("Order", "customer_id")]
        assert "from `alias_shop.names`" in _found(ir)[0]["message"]


_TYPED_ORDER = """
    from typing import Any, Optional, Union
    from protean import Aggregate
    from protean.fields import field

    {statements}

    class Base{base}:
        {declaration}

    class Order({bases}):
        note: str
"""

_ALIASES = ("CustomerId = str", "Payload = dict[str, Any]", "Items = list[Any]")


class TestTheSuggestedFix:
    """Each test writes the suggested lines into the source and builds the result."""

    def _fix_of(self, shop, declaration: str, *, mixin: bool = False) -> str:
        """Return the suggestion, after a build that follows it records the type's name."""
        shape = (
            {"base": "", "bases": "Base, Aggregate"}
            if mixin
            else {"base": "(Aggregate)", "bases": "Base"}
        )

        def build(module: str, statements: list[str], written: str) -> dict:
            source = _TYPED_ORDER.format(
                statements="\n    ".join(statements), declaration=written, **shape
            )
            return shop({f"{module}.py": source}, f"{module}:Order")

        (finding,) = _found(build("orders", list(_ALIASES), declaration))
        lines = finding["suggestion"].split("\n")
        statements = [line for line in lines if line.startswith("type ")]
        fields = lines[len(statements) :]
        assert finding["message"].endswith(
            f", and write the field in `Base` as `{fields[0]}`."
            if fields
            else f" Declare `{statements[0]}`."
        )

        ir = build("fixed", statements, fields[0] if fields else declaration)
        assert _found(ir) == []
        assert [entry["name"] for entry in ir["shared_types"].values()] == [
            statement.split()[1] for statement in statements
        ]
        return finding["suggestion"]

    @pytest.mark.parametrize(
        "declaration",
        [
            "x: CustomerId",
            "x: CustomerId | None = None",
            "x: Optional[CustomerId] = None",
            "x: Optional[list[CustomerId]] = None",
            "x: Union[CustomerId, None] = None",
            "x: CustomerId | CustomerId",
            "x: list[CustomerId] | None = None",
            "x: dict[str, CustomerId]",
            'x: "list[CustomerId]"',
            'x: CustomerId = field(default="u")',
        ],
    )
    def test_the_type_statement_alone(self, shop, declaration):
        assert self._fix_of(shop, declaration) == "type CustomerId = str"

    @pytest.mark.parametrize(
        ("declaration", "statement", "field"),
        [
            (
                "customer_ids: list[CustomerId | None]",
                "type CustomerIds = list[str | None]",
                "customer_ids: CustomerIds",
            ),
            (
                "ids: list['CustomerId | None'] = field(default_factory=list)",
                "type Ids = list[str | None]",
                "ids: Ids = field(default_factory=list)",
            ),
            (
                "document: Payload | Items",
                "type Document = dict[str, Any] | list[Any]",
                "document: Document",
            ),
            (
                "document: Payload | list[Any] | None = None",
                "type Document = dict[str, Any] | list[Any] | None",
                "document: Document = None",
            ),
            (
                "names: dict[CustomerId, CustomerId]",
                "type Names = dict[str, str]",
                "names: Names",
            ),
            (
                "payload: Payload | Items",
                "type PayloadType = dict[str, Any] | list[Any]",
                "payload: PayloadType",
            ),
        ],
    )
    def test_one_statement_for_the_whole_type(
        self, shop, declaration, statement, field
    ):
        """A ``type`` statement is not legal where these fields write the alias."""
        assert self._fix_of(shop, declaration) == f"{statement}\n{field}"

    @pytest.mark.parametrize(
        "source",
        [
            """
            class Order(Aggregate):
                CustomerIds: ClassVar[int] = 3
                customer_ids: list[CustomerId | None]
            """,
            """
            def build():
                CustomerIds = 3
                class Order(Aggregate):
                    customer_ids: list[CustomerId | None]
                return Order
            Order = build()
            """,
            """
            class Outer:
                CustomerIds = 3
                class Order(Aggregate):
                    customer_ids: list[CustomerId | None]
            Order = Outer.Order
            """,
        ],
        ids=["class_body", "function", "outer_class"],
    )
    def test_the_suggested_name_differs_from_a_name_in_a_scope_around_the_field(
        self, shop, source
    ):
        header = (
            "from typing import ClassVar\nfrom protean import Aggregate\n{statement}\n"
        )
        before = header.format(statement="CustomerId = str") + dedent(source)
        (finding,) = _found(shop({"orders.py": before}, "orders:Order"))
        statement, declaration = finding["suggestion"].split("\n")
        assert statement == "type CustomerIdsType = list[str | None]"

        after = header.format(statement=statement) + dedent(source).replace(
            "customer_ids: list[CustomerId | None]", declaration
        )
        ir = shop({"fixed.py": after}, "fixed:Order")

        assert _found(ir) == []
        assert [entry["name"] for entry in ir["shared_types"].values()] == [
            "CustomerIdsType"
        ]

    @pytest.mark.parametrize(
        ("declaration", "suggestion"),
        [
            ("x: CustomerId", "type CustomerId = str\nx: CustomerId = field()"),
            (
                'x: CustomerId = "u"',
                "type CustomerId = str\nx: CustomerId = field(default='u')",
            ),
            ("x: list[CustomerId | None]", "type X = list[str | None]\nx: X = field()"),
            ("x: CustomerId = field()", "type CustomerId = str"),
            (
                "x: list[CustomerId | None] = field()",
                "type X = list[str | None]\nx: X = field()",
            ),
        ],
    )
    def test_a_field_of_a_mixin_needs_field(self, shop, declaration, suggestion):
        assert self._fix_of(shop, declaration, mixin=True) == suggestion


class TestInheritedFields:
    def test_an_inherited_field_is_read_where_it_is_declared(self):
        """``inherited`` has a ``type LocalId`` statement, and the parent's module a plain alias."""
        ir = _build(inherited.InheritingOrder, inherited.SameClassOrder)

        assert [(d["element"], d["message"]) for d in _found(ir)] == [
            (
                f"{inherited.__name__}.InheritingOrder",
                _message(
                    "InheritingOrder",
                    "local_id",
                    "LocalId",
                    reported.__name__,
                    "type LocalId = str",
                ),
            )
        ]

    def test_a_plain_default_keeps_the_finding(self):
        assert _fields(_build(inherited.DefaultedOrder)) == [
            ("DefaultedOrder", "local_id")
        ]

    @pytest.mark.parametrize(
        "cls", [inherited.ReplacedOrder, inherited.ReplacedOrderChild]
    )
    def test_a_field_with_a_value_in_a_subclass_replaces_the_annotation(self, cls):
        assert _found(_build(cls)) == []

    def test_an_association_in_a_subclass_replaces_the_annotation(self, shop):
        ir = shop(
            {
                "orders.py": """
                    from protean import Aggregate, Entity
                    from protean.fields.association import _HasOne

                    CustomerId = str

                    class Order(Aggregate):
                        customer: CustomerId

                    class LinkedOrder(Order):
                        customer = _HasOne("Customer")

                    class Customer(Entity, part_of=LinkedOrder):
                        name: str
                """
            },
            "orders:Order",
            "orders:LinkedOrder",
            "orders:Customer",
        )

        assert _fields(ir) == [("Order", "customer")]

    def test_a_field_of_a_mixin_is_read_in_the_mixin_module(self, shop):
        ir = shop(
            {
                "mixins.py": """
                    CustomerId = str

                    class HasCustomer:
                        customer_id: CustomerId
                """,
                "orders.py": """
                    from protean import Aggregate
                    from alias_shop.mixins import HasCustomer

                    class Order(HasCustomer, Aggregate):
                        note: str
                """,
            },
            "orders:Order",
        )

        assert _fields(ir) == [("Order", "customer_id")]
        assert "from `alias_shop.mixins`" in _found(ir)[0]["message"]

    def test_a_class_name_defined_twice_keeps_the_finding_of_an_inherited_field(
        self, shop
    ):
        ir = shop(
            {
                "orders.py": """
                    from protean import Aggregate
                    CustomerId = str

                    class Base(Aggregate):
                        inherited: CustomerId

                    class Order(Aggregate):
                        own: CustomerId

                    class Order(Base):
                        own: CustomerId
                """
            },
            "orders:Order",
        )

        assert _fields(ir) == [("Order", "inherited")]

    def test_an_annotated_field_beside_an_inherited_replacement(self, shop):
        """A plain default in the subclass keeps the annotation of the parent."""
        ir = shop(
            {
                "orders.py": """
                    from protean import Aggregate
                    from protean.fields import field

                    CustomerId = str

                    class Order(Aggregate):
                        customer_id: CustomerId = field()

                    class GuestOrder(Order):
                        customer_id = "guest"
                        note: str
                """
            },
            "orders:Order",
            "orders:GuestOrder",
        )

        assert _fields(ir) == [
            ("GuestOrder", "customer_id"),
            ("Order", "customer_id"),
        ]


class TestFieldsThatAreNotReported:
    @pytest.mark.parametrize(
        "cls",
        [
            unreported.RegionOrder,
            unreported.KeyOrder,
            unreported.AccountOrder,
            unreported.GuardedOrder,
            unreported.PointOrder,
            unreported.StatusOrder,
        ],
    )
    def test_the_field_has_no_finding(self, cls):
        assert _found(_build(cls)) == []

    def test_an_alias_of_a_value_object_has_no_finding(self):
        assert _found(_build(types.Address, unreported.AddressOrder)) == []

    @pytest.mark.parametrize(
        "value",
        [
            Any,
            None,
            "str",
            NewType("CustomerId", str),
            Annotated[str, "an id"],
            Literal["in", "out"],
            list[types.Address],
            dict[str, types.Status],
            types.RegionId,
            list[types.RegionId],
            types.Channel,
            types.Address | None,
        ],
        ids=str,
    )
    def test_a_value_that_is_more_than_simple_types_is_not_plain(self, value):
        assert _is_plain(value) is False

    @pytest.mark.parametrize(
        "value",
        [str, dict, list[Any], dict[types.Status, int], set[str] | None],
        ids=str,
    )
    def test_simple_types_and_their_collections_are_plain(self, value):
        assert _is_plain(value) is True

    def test_a_type_statement_that_rebinds_an_imported_alias(self, shop):
        ir = shop(
            {
                "names.py": "CustomerId = str\n",
                "orders.py": _order(
                    "from alias_shop.names import CustomerId\n    type CustomerId = str"
                ),
            },
            "orders:Order",
        )

        assert _found(ir) == []

    @pytest.mark.parametrize(
        "imports",
        [
            "from alias_shop.names import *",
            "if True: from alias_shop.names import CustomerId",
            'CustomerId = "str"',
            "CustomerId, _ = str, int",
            "CustomerId: type[str] = str",
        ],
    )
    def test_an_assignment_the_rule_does_not_read(self, shop, imports):
        ir = shop(
            {"names.py": "CustomerId = str\n", "orders.py": _order(imports)},
            "orders:Order",
        )

        assert _found(ir) == []

    @pytest.mark.parametrize("star", ["{star}", "if True: {star}"])
    @pytest.mark.parametrize(
        "binding", ["CustomerId = str", "from alias_shop.names import CustomerId"]
    )
    @pytest.mark.parametrize("value", ["str", "Status"])
    def test_a_star_import_that_rebinds_the_alias(self, shop, star, binding, value):
        """The live name comes from a module outside the domain."""
        star = star.format(star="from alias_shop.vendor.names import *")
        ir = shop(
            {
                "names.py": "CustomerId = str\n",
                "vendor/__init__.py": "",
                "vendor/pyproject.toml": "",
                "vendor/names.py": f"""
                    from enum import Enum

                    class Status(Enum):
                        OPEN = "open"

                    CustomerId = {value}
                """,
                "orders.py": _order(f"{binding}\n    {star}"),
            },
            "orders:Order",
        )

        assert _found(ir) == []

    @pytest.mark.parametrize(
        "marker", ["domain.toml", ".domain.toml", "pyproject.toml", "pyvenv.cfg"]
    )
    def test_an_alias_in_a_folder_outside_the_domain(self, shop, marker):
        ir = shop(
            {
                "inner/__init__.py": "",
                "inner/names.py": "CustomerId = str\n",
                f"inner/{marker}": "",
                "open/__init__.py": "",
                "open/names.py": "BuyerId = str\n",
                "orders.py": """
                    from protean import Aggregate
                    from alias_shop.inner.names import CustomerId
                    from alias_shop.open.names import BuyerId

                    class Order(Aggregate):
                        customer_id: CustomerId
                        buyer_id: BuyerId
                """,
            },
            "orders:Order",
        )

        assert _fields(ir) == [("Order", "buyer_id")]

    @pytest.mark.parametrize(
        "annotation",
        [
            'Literal["CustomerId"]',
            'Annotated[str, "CustomerId"]',
            '"CustomerId is not valid("',
            "build().CustomerId",
            "Dict[CustomerId, int]",
            '"Missing[CustomerId, int]"',
            "Items[str]",
        ],
    )
    def test_an_annotation_that_uses_no_alias_as_the_type(self, shop, annotation):
        """A field function lets a class hold an annotation outside the legal types."""
        ir = shop(
            {
                "orders.py": f"""
                    from typing import Annotated, Dict, Literal
                    from protean import Aggregate
                    from protean.fields import FieldSpec

                    CustomerId = str
                    Items = list

                    class build:
                        CustomerId = str

                    class Order(Aggregate):
                        customer_id: {annotation} = FieldSpec(str)
                        buyer_id: CustomerId
                """
            },
            "orders:Order",
        )

        assert _fields(ir) == [("Order", "buyer_id")]

    @pytest.mark.parametrize(
        "annotation",
        [
            'FieldSpec(str, choices=["CustomerId"])',
            'FieldSpec(str, default="CustomerId")',
            "FieldSpec(list, content_type=CustomerId)",
        ],
    )
    def test_an_argument_of_a_field_spec_in_the_annotation(self, shop, annotation):
        ir = shop(
            {
                "orders.py": _order(
                    "from protean.fields import FieldSpec\n    CustomerId = str",
                    annotation,
                )
            },
            "orders:Order",
        )

        assert _found(ir) == []

    @pytest.mark.parametrize(
        "body",
        [
            "customer_id: CustomerId\n    customer_id: str",
            "if True:\n        customer_id: CustomerId",
            "customer_id: CustomerId.upper = FieldSpec(str)",
        ],
        ids=["annotated_again", "inside_if", "attribute_of_the_alias"],
    )
    def test_a_class_body_the_rule_reports_nothing_for(self, shop, body):
        source = (
            "from protean import Aggregate\n"
            "from protean.fields import FieldSpec\n"
            "CustomerId = str\n"
            "class Order(Aggregate):\n"
            f"    {body}\n"
            "    buyer_id: CustomerId\n"
        )

        ir = shop({"orders.py": source}, "orders:Order")

        assert _fields(ir) == [("Order", "buyer_id")]

    @pytest.mark.parametrize(
        "second", ["customer: str", 'customer: "Customer | None" = None']
    )
    def test_a_class_name_that_the_module_defines_twice(self, shop, second):
        """The source cannot tell which of the two classes is the live one."""
        ir = shop(
            {
                "orders.py": f"""
                    from protean import Aggregate, Entity

                    CustomerId = str

                    class Order(Aggregate):
                        customer: CustomerId

                    class LinkedOrder(Order):
                        customer: CustomerId

                    class LinkedOrder(Order):
                        {second}

                    class Customer(Entity, part_of=LinkedOrder):
                        name: str
                """
            },
            "orders:Order",
            "orders:LinkedOrder",
            "orders:Customer",
        )

        assert _fields(ir) == [("Order", "customer")]

    def test_a_quoted_name_in_a_package_that_is_not_loaded(self, shop):
        """The rule never imports a package to read an annotation."""
        ir = shop(
            {
                "../alias_shop_vendor/__init__.py": "",
                "../alias_shop_vendor/lazy/__init__.py": "",
                "../alias_shop_vendor/lazy/names.py": "CustomerId = str\n",
                "orders.py": """
                    import alias_shop_vendor
                    from protean import Aggregate
                    from protean.fields import FieldSpec

                    BuyerId = str

                    class Order(Aggregate):
                        customer_id: "alias_shop_vendor.lazy.names.CustomerId" = FieldSpec(str)
                        buyer_id: BuyerId
                """,
            },
            "orders:Order",
        )

        assert _fields(ir) == [("Order", "buyer_id")]
        assert "alias_shop_vendor.lazy" not in sys.modules

    def test_a_domain_with_no_root_path_has_no_finding(self, monkeypatch):
        # An empty path must not be read as the current folder.
        monkeypatch.chdir(ROOT)
        domain = Domain(name="PlainAliasNoRoot", root_path=ROOT)
        domain.register(reported.Order)
        domain.init(traverse=False)
        try:
            domain.root_path = ""
            assert _found(IRBuilder(domain).build()) == []
        finally:
            domain.close()

    def test_a_name_that_an_inner_scope_binds(self, shop):
        """The class body and a function's parameter, body, import and type parameter each hide the module's alias."""
        ir = shop(
            {
                "names.py": "CustomerId = str\n",
                "orders.py": """
                    from protean import Aggregate
                    from protean.fields import FieldSpec

                    CustomerId = str

                    class BodyOrder(Aggregate):
                        type CustomerId = str
                        customer_id: CustomerId

                    def by_parameter(CustomerId):
                        class ParameterOrder(Aggregate):
                            customer_id: CustomerId
                        return ParameterOrder

                    def by_body():
                        type CustomerId = str
                        class LocalOrder(Aggregate):
                            customer_id: CustomerId
                        return LocalOrder

                    def by_import():
                        from alias_shop.names import CustomerId
                        class ImportOrder(Aggregate):
                            customer_id: CustomerId
                        return ImportOrder

                    def by_type_parameter[CustomerId]():
                        class GenericOrder(Aggregate):
                            customer_id: CustomerId = FieldSpec(str)
                        return GenericOrder

                    def unshadowed():
                        class OpenOrder(Aggregate):
                            customer_id: CustomerId
                        return OpenOrder

                    Parameter = by_parameter(str)
                    Local = by_body()
                    Imported = by_import()
                    Generic = by_type_parameter()
                    Open = unshadowed()
                """,
            },
            "orders:BodyOrder",
            "orders:Parameter",
            "orders:Local",
            "orders:Imported",
            "orders:Generic",
            "orders:Open",
        )

        assert _fields(ir) == [("OpenOrder", "customer_id")]

    def test_an_import_cycle_that_never_assigns_the_name_ends(self, shop):
        """Each module's last statement for the name imports it from the other module."""
        ir = shop(
            {
                "first.py": """
                    CustomerId = str
                    from alias_shop.second import CustomerId
                """,
                "second.py": """
                    CustomerId = str
                    from alias_shop.first import CustomerId
                """,
                "orders.py": _order("from alias_shop.first import CustomerId"),
            },
            "orders:Order",
        )

        assert _found(ir) == []


class TestTheCheckCommand:
    def test_enum_and_value_object_aliases_pass_the_command(self, tmp_path):
        """The command loads the domain by path and reports only the alias of ``str``."""
        shop = Path(_pkg.__file__).parent.parent / "plain_alias_shop" / "shop.py"

        run = run_check(shop, tmp_path)

        assert run.returncode == 1, run.stderr
        assert _fields(json.loads(run.stdout)) == [("Order", "customer_id")]


class TestFailOpen:
    _FILES = {
        "broken.py": _order("CustomerId = str"),
        "readable.py": _order("CustomerId = str").replace("Order", "Readable"),
    }

    def test_unparseable_source_has_no_finding(self, shop):
        ir = shop(self._FILES, "broken:Order", "readable:Readable", broken="broken.py")

        assert _fields(ir) == [("Readable", "customer_id")]

    def test_an_unparseable_alias_module_has_no_finding(self, shop):
        ir = shop(
            {
                "names.py": "CustomerId = str\n",
                "orders.py": _order("from alias_shop.names import CustomerId"),
                "readable.py": self._FILES["readable.py"],
            },
            "orders:Order",
            "readable:Readable",
            broken="names.py",
        )

        assert _fields(ir) == [("Readable", "customer_id")]

    def test_a_class_with_no_source_has_no_finding(self):
        """A class that ``type()`` builds declares the field and hides the parent's annotation."""
        generated = type(
            "GeneratedOrder",
            (reported.LocalOrder,),
            {
                "__module__": "alias_module_with_no_file",
                "__annotations__": {"local_id": str},
            },
        )

        ir = _build(generated, reported.Order)

        assert _fields(ir) == [("Order", "customer_id")]


class TestReadErrors:
    def test_a_module_getattr_that_raises_does_not_stop_the_build(self, shop):
        source = """
            from protean import Aggregate
            from protean.fields import FieldSpec

            CustomerId = str
            BuyerId = str
            del BuyerId

            def __getattr__(name):
                raise RuntimeError(name)

            class Order(Aggregate):
                buyer_id: "BuyerId" = FieldSpec(str)
                customer_id: CustomerId
        """

        assert _fields(shop({"orders.py": source}, "orders:Order")) == [
            ("Order", "customer_id")
        ]

    @pytest.mark.parametrize("error", [RecursionError, MemoryError])
    def test_source_too_deep_to_walk_has_no_finding(self, monkeypatch, error):
        def is_plain(value: Any) -> bool:
            if value is types.ProductId:
                raise error
            return _is_plain(value)

        monkeypatch.setattr(plain_aliases, "_is_plain", is_plain)
        monkeypatch.setattr(types, "ProductId", int)

        ir = _build(reported.ProductOrder, reported.Order)

        assert _fields(ir) == [("Order", "customer_id")]


class TestSuppressionAndOrder:
    def test_the_lint_config_hides_the_finding(self):
        ir = _build(reported.Order, lint={"suppressions": {CODE: 100}})

        assert _found(ir) == []

    def test_suppress_checks_hides_the_finding(self):
        ir = _build(reported.SuppressedOrder, reported.Order)

        assert _fields(ir) == [("Order", "customer_id")]

    def test_two_builds_give_the_same_list(self):
        elements = (
            reported.ListOrder,
            reported.TwoAliasOrder,
            reported.Order,
            reported.DeepOrder,
        )

        first = _found(_build(*elements))
        second = _found(_build(*elements))

        assert [d["field"] for d in first] == [
            "line_id",
            "customer_ids",
            "customer_id",
            "document",
        ]
        assert second == first
