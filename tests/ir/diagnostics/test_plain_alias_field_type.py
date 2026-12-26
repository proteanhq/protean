"""Test the PLAIN_ALIAS_FIELD_TYPE rule of ``protean check``.

The rule reads source, so the elements come from the package in
:mod:`tests.ir.support.plain_alias_domain` or from a package that a test writes.
"""

import importlib
import json
import sys
from pathlib import Path
from textwrap import dedent
from typing import Annotated, Any, Literal, NewType

import pytest

from protean import Domain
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
    for name in [n for n in sys.modules if n.split(".")[0] == "alias_shop"]:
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
            "`type Payload = dict[str, Any]` and `type Items = list[Any]`."
        )
        assert finding["suggestion"] == (
            "type Payload = dict[str, Any]\ntype Items = list[Any]"
        )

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
    def test_a_field_function_in_a_subclass_replaces_the_annotation(self, cls):
        assert _found(_build(cls)) == []

    def test_an_association_in_a_subclass_replaces_the_annotation(self, shop):
        ir = shop(
            {
                "orders.py": """
                    from protean import Aggregate, Entity
                    from protean.fields import HasOne

                    CustomerId = str

                    class Order(Aggregate):
                        customer: CustomerId

                    class LinkedOrder(Order):
                        customer = HasOne("Customer")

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
        """Protean refuses some of these as a field type, so no element can hold them."""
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
        ],
    )
    def test_an_annotation_that_uses_no_alias_as_the_type(self, shop, annotation):
        """A field function lets a class hold an annotation outside the legal types."""
        ir = shop(
            {
                "orders.py": f"""
                    from typing import Annotated, Dict, Literal
                    from protean import Aggregate
                    from protean.fields import String

                    CustomerId = str

                    class build:
                        CustomerId = str

                    class Order(Aggregate):
                        customer_id: {annotation} = String()
                        buyer_id: CustomerId = String()
                """
            },
            "orders:Order",
        )

        assert _fields(ir) == [("Order", "buyer_id")]

    def test_a_domain_with_no_root_path_has_no_finding(self):
        domain = Domain(name="PlainAliasNoRoot", root_path=ROOT)
        domain.register(reported.Order)
        domain.init(traverse=False)
        try:
            domain.root_path = ""
            assert _found(IRBuilder(domain).build()) == []
        finally:
            domain.close()

    def test_a_name_that_an_inner_scope_binds(self, shop):
        """The class body and a function's parameter, body and type parameter each hide the module's alias."""
        ir = shop(
            {
                "orders.py": """
                    from protean import Aggregate
                    from protean.fields import String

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

                    def by_type_parameter[CustomerId]():
                        class GenericOrder(Aggregate):
                            customer_id: CustomerId = String()
                        return GenericOrder

                    def unshadowed():
                        class OpenOrder(Aggregate):
                            customer_id: CustomerId
                        return OpenOrder

                    Parameter = by_parameter(str)
                    Local = by_body()
                    Generic = by_type_parameter()
                    Open = unshadowed()
                """
            },
            "orders:BodyOrder",
            "orders:Parameter",
            "orders:Local",
            "orders:Generic",
            "orders:Open",
        )

        assert _fields(ir) == [("OpenOrder", "customer_id")]

    def test_an_import_cycle_that_never_assigns_the_name_ends(self, shop):
        """The source of two modules imports the name from each other after the load."""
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
        source = tmp_path / "shop" / "alias_command_shop.py"
        source.parent.mkdir()
        source.write_text(
            dedent("""
                from enum import Enum, StrEnum

                from protean import Domain

                domain = Domain(name="AliasCommandShop")

                class Status(Enum):
                    OPEN = "open"

                class Channel(StrEnum):
                    WEB = "web"

                @domain.value_object
                class Address:
                    city: str

                StatusAlias = Status
                ChannelAlias = Channel
                AddressAlias = Address
                CustomerId = str

                @domain.aggregate
                class Order:
                    status: StatusAlias
                    channel: ChannelAlias
                    address: AddressAlias
                    customer_id: CustomerId
            """),
            encoding="utf-8",
        )

        run = run_check(source, tmp_path)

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
