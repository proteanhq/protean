"""Test the VALUE_OBJECT_ENTITY_MISMATCH rule of ``protean check``."""

import ast
import importlib
import inspect
import sys
from pathlib import Path
from textwrap import dedent

import pytest

from protean import CommandHandler, Domain
from protean.ir._value_object_conversions import _enclosing_comprehensions
from protean.ir.builder import IRBuilder
from protean.ir.constants import BOUND_KEYS
from protean.ir.diagnostics import DiagnosticCode
from tests.ir.support import value_object_entity_mismatch_domain as _pkg
from tests.ir.support.value_object_entity_mismatch_domain import (
    accounts,
    associations,
    call_sites,
    elements,
    generated,
    inherited,
    overridden,
    pairs,
    reported,
    unresolved,
)

pytestmark = pytest.mark.no_test_domain

CODE = DiagnosticCode.VALUE_OBJECT_ENTITY_MISMATCH
ROOT = str(Path(_pkg.__file__).parent)

_ELEMENTS = (
    elements.Order,
    elements.OrderItem,
    elements.OrderItemPayload,
    elements.RefundPayload,
    elements.Parcel,
    elements.PlaceOrder,
    elements.OrderPlaced,
)


def _build(*classes: type, root_path: str = ROOT) -> dict:
    domain = Domain(name="Mismatch", root_path=root_path)
    try:
        for cls in classes:
            domain.register(cls)
        domain.init(traverse=False)
        return IRBuilder(domain).build()
    finally:
        domain.close()


def _found(ir: dict) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == CODE]


def _handlers(module) -> list[type]:
    """Return the handlers that ``module`` declares, in source order."""
    return [
        cls
        for cls in vars(module).values()
        if inspect.isclass(cls)
        and cls.__module__ == module.__name__
        and hasattr(cls, "place")
    ]


def _line_of(cls: type, text: str, method: str = "place") -> int:
    lines, start = inspect.getsourcelines(getattr(cls, method))
    return start + next(i for i, line in enumerate(lines) if text in line)


class TestResolvedArguments:
    @pytest.mark.parametrize(
        "handler",
        _handlers(reported),
        ids=lambda cls: cls.__name__,
    )
    def test_each_form_gives_the_finding(self, handler):
        findings = _found(_build(*_ELEMENTS, handler))

        assert len(findings) == 1
        finding = findings[0]
        assert finding["element"] == f"{elements.__name__}.OrderItemPayload"
        assert finding["field"] == "quantity"
        assert finding["category"] == "aggregate_design"
        assert finding["level"] == "warning"
        line = _line_of(handler, ".from_value_object(")
        assert finding["message"] == (
            "Value object `OrderItemPayload` does not declare field `quantity` of "
            f"`OrderItem`. `{reported.__name__}.{handler.__name__}.place, "
            f"line {line}` converts `OrderItemPayload` to `OrderItem`."
        )


class TestUnresolvedArguments:
    @pytest.mark.parametrize(
        "handler", _handlers(unresolved), ids=lambda cls: cls.__name__
    )
    def test_the_form_gives_no_finding(self, handler):
        assert issubclass(handler, CommandHandler)

        assert _found(_build(*_ELEMENTS, handler)) == []


class TestCallSites:
    _SITES = (call_sites.SecondHandler, call_sites.FirstHandler)

    def test_one_pair_gives_one_finding_at_the_first_site(self):
        findings = _found(_build(*_ELEMENTS, *self._SITES))

        assert len(findings) == 1
        line = _line_of(call_sites.FirstHandler, "first = ")
        assert (
            f"`{call_sites.__name__}.FirstHandler.place, line {line}`"
            in findings[0]["message"]
        )

    def test_the_module_name_orders_the_sites_before_the_class_name(self):
        in_later_module = reported.AnnotatedLocalName
        findings = _found(_build(*_ELEMENTS, in_later_module, call_sites.SecondHandler))

        assert in_later_module.__name__ < call_sites.SecondHandler.__name__
        assert len(findings) == 1
        assert (
            f"`{call_sites.__name__}.SecondHandler.accept, line "
            in findings[0]["message"]
        )

    def test_registration_order_does_not_change_the_diagnostics(self):
        forward = _build(*_ELEMENTS, *self._SITES)
        backward = _build(*_ELEMENTS, *reversed(self._SITES))

        assert len(_found(forward)) == 1
        assert _found(forward) == _found(backward)


@pytest.fixture
def shop(tmp_path, monkeypatch):
    """Return a function that writes the module ``mismatch_shop.domain`` and returns the rule's findings.

    ``line`` and ``payload`` are the field declarations of the entity
    ``OrderLine`` and the value object ``LinePayload``. A handler converts one to
    the other in ``body``. ``extra`` is module source placed before both classes,
    ``after`` is module source placed after the command, ``also`` names more
    classes to register, and ``options`` are class options of the value object.
    """
    monkeypatch.syspath_prepend(str(tmp_path))
    root = tmp_path / "mismatch_shop"
    root.mkdir()
    (root / "__init__.py").write_text("", encoding="utf-8")

    def findings(
        line: str,
        payload: str,
        extra: str = "",
        also: tuple[str, ...] = (),
        options: str = "",
        after: str = "",
        body: str = "return OrderLine.from_value_object(command.line)",
    ) -> list[dict]:
        source = (
            _HEADER
            + dedent(extra)
            + _BODY.format(
                line=line, payload=payload, options=options, after=after, body=body
            )
        )
        (root / "domain.py").write_text(source, encoding="utf-8")
        importlib.invalidate_caches()
        module = importlib.import_module("mismatch_shop.domain")
        names = ("Order", "OrderLine", "LinePayload", "PlaceOrder", "Handler", *also)
        return _found(
            _build(*(getattr(module, name) for name in names), root_path=str(root))
        )

    yield findings
    for name in [n for n in sys.modules if n.startswith("mismatch_shop")]:
        del sys.modules[name]


_HEADER = """\
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated

from protean import Aggregate, Command, CommandHandler, Entity, ValueObject, handle
from protean.fields import DateTime, Identifier, Reference, String, auto, computed, field, timestamp


class Order(Aggregate):
    note: str | None = None


class Size(Enum):
    SMALL = "small"
    LARGE = "large"


class Fit(Enum):
    SMALL = "small"
    LARGE = "large"


class Money(ValueObject):
    amount: int


class Weight(ValueObject):
    amount: int

"""

_BODY = """

class OrderLine(Entity, part_of=Order):
    sku: str
    {line}


class LinePayload(ValueObject{options}):
    sku: str
    {payload}


class PlaceOrder(Command, part_of=Order):
    line: LinePayload

{after}

class Handler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        {body}
"""

_VALUE_OBJECTS = ("Money", "Weight")


class TestTypeDifferences:
    @pytest.mark.parametrize(
        ("key", "line", "payload"),
        [
            ("kind", "price: Money", "price: str"),
            ("type", "quantity: int", "quantity: str"),
            ("content_type", "tags: list[int]", "tags: list[str]"),
            ("target", "price: Money", "price: Weight"),
            ("enum_type", "size: Size", "size: str"),
            ("enum_type", "size: Size", "size: Fit"),
            ("content_enum_type", "sizes: list[Size]", "sizes: list[str]"),
            ("content_enum_type", "sizes: list[Size]", "sizes: list[Fit]"),
            ("content_nullable", "tags: list[str]", "tags: list[str | None]"),
            ("required", "code: str", 'code: str = "A"'),
            ("nullable", 'code: str = "A"', 'code: str | None = "A"'),
        ],
    )
    def test_a_type_key_that_differs_is_reported(self, shop, key, line, payload):
        findings = shop(line, payload, also=_VALUE_OBJECTS)

        assert [d["field"] for d in findings] == [line.partition(":")[0]]
        assert f"`{key}` is " in findings[0]["message"]

    def test_the_message_gives_both_values(self, shop):
        [finding] = shop("quantity: int", "quantity: float")

        assert finding["message"].startswith(
            "Field `quantity` of value object `LinePayload` differs from the same "
            'field of `OrderLine`: `type` is `"Float"` on `LinePayload` and '
            '`"Integer"` on `OrderLine`. `mismatch_shop.domain.Handler.place, line '
        )

    def test_two_keys_that_differ_give_one_finding_naming_both(self, shop):
        [finding] = shop(
            "code: str = field(max_length=8)",
            "code: str | None = field(max_length=9)",
        )

        assert "`nullable` is `true` on `LinePayload` and not set" in finding["message"]
        assert "`max_length` is `9` on `LinePayload` and `8`" in finding["message"]

    def test_each_differing_field_gives_a_finding_in_name_order(self, shop):
        findings = shop("weight: int\n    colour: str", "weight: str")

        assert [d["field"] for d in findings] == ["colour", "weight"]

    def test_a_missing_optional_field_is_reported(self, shop):
        [finding] = shop("notes: str | None = None", "")

        assert finding["field"] == "notes"

    def test_a_matching_value_object_gives_nothing(self, shop):
        fields = "quantity: int = field(min_value=1)\n    size: Size\n    price: Money"

        assert shop(fields, fields, also=_VALUE_OBJECTS) == []

    @pytest.mark.parametrize(
        ("line", "payload"),
        [
            ('code: str = field(choices=["A", "B"])', "code: str"),
            ('code: str = field(pattern="^A")', "code: str"),
        ],
        ids=["choices", "pattern"],
    )
    def test_choices_and_pattern_are_not_compared(self, shop, line, payload):
        assert shop(line, payload) == []

    def test_an_enum_class_given_as_choices_is_compared(self, shop):
        [finding] = shop(
            "size = String(choices=Size, max_length=10)",
            "size: str = field(max_length=10)",
        )

        assert finding["field"] == "size"
        assert "`enum_type` is not set on `LinePayload`" in finding["message"]


_BOUND_CASES = {
    "max_length": ("str", "20", "50"),
    "min_length": ("str", "2", "3"),
    "min_value": ("int", "1", "2"),
    "max_value": ("int", "10", "20"),
    "greater_than": ("int", "1", "2"),
    "less_than": ("int", "10", "20"),
    "precision": ("Decimal", "8, scale=2", "9, scale=2"),
    "scale": ("Decimal", "2, precision=8", "3, precision=8"),
}


class TestLimitDifferences:
    def test_every_bound_key_has_a_case(self):
        assert set(_BOUND_CASES) == set(BOUND_KEYS)

    @pytest.mark.parametrize("key", _BOUND_CASES)
    def test_a_bound_that_differs_is_reported(self, shop, key):
        python_type, ours, theirs = _BOUND_CASES[key]

        [finding] = shop(
            f"value: {python_type} = field({key}={ours})",
            f"value: {python_type} = field({key}={theirs})",
        )

        assert finding["field"] == "value"
        assert (
            f"differs from the same field of `OrderLine`: `{key}` is "
            in (finding["message"])
        )

    def test_a_bound_the_value_object_lacks_is_reported(self, shop):
        [finding] = shop("code: str = field(max_length=20)", "code: str")

        assert "`max_length` is not set on `LinePayload` and `20`" in finding["message"]

    def test_a_union_of_dict_and_list_equals_its_first_collection(self, shop):
        assert (
            shop(
                "details: dict[str, Any] | list[Any]",
                "details: dict[str, Any]",
                extra="from typing import Any",
            )
            == []
        )

    def test_one_decimal_limit_written_two_ways_gives_nothing(self, shop):
        assert (
            shop(
                "price: Decimal = field(min_value=0)",
                'price: Decimal = field(min_value=Decimal("0.00"))',
            )
            == []
        )

    def test_a_limit_from_a_shared_type_equals_the_same_limit_on_the_field(self, shop):
        assert (
            shop(
                "code: Code",
                "code: str = field(max_length=20)",
                extra="type Code = Annotated[str, field(max_length=20)]\n",
            )
            == []
        )

    def test_a_limit_that_differs_from_the_shared_type_is_reported(self, shop):
        [finding] = shop(
            "code: Code",
            "code: str = field(max_length=50)",
            extra="type Code = Annotated[str, field(max_length=20)]\n",
        )

        assert "`max_length` is `50` on `LinePayload` and `20`" in finding["message"]


class TestSkippedFields:
    @pytest.mark.parametrize(
        "line",
        [
            "line_id: str = auto(identifier=True)",
            "created = DateTime(auto_now_add=True)",
            "updated = DateTime(auto_now=True)",
            'saved: datetime = timestamp(on="save")',
            "order = Reference(Order)",
            "@computed\n    def total(self) -> int:\n        return 1",
        ],
        ids=["auto", "auto_now_add", "auto_now", "timestamp", "parent", "computed"],
    )
    def test_a_skipped_field_is_not_reported(self, shop, line):
        assert shop(line, "") == []

    @pytest.mark.parametrize(
        ("line", "payload"),
        [
            ("", "id: str | None = None"),
            ('saved: datetime = timestamp(on="save")', "saved: str"),
        ],
        ids=["generated identifier", "timestamp"],
    )
    def test_a_skipped_field_is_not_compared(self, shop, line, payload):
        assert shop(line, payload) == []

    def test_an_identifier_field_is_reported_although_it_generates_its_value(
        self, shop
    ):
        findings = shop("code = Identifier(identifier=True)", "")

        assert [d["field"] for d in findings] == ["code"]

    _COMPUTED = "@computed\n    def total(self) -> int:\n        return 1"

    def test_a_computed_field_of_the_value_object_counts_as_required(self, shop):
        assert shop("total: int", self._COMPUTED) == []

    def test_the_type_of_a_computed_field_is_compared(self, shop):
        [finding] = shop("total: float", self._COMPUTED)

        assert '`type` is `"Integer"` on `LinePayload`' in finding["message"]
        assert "`required`" not in finding["message"]

    def test_an_identifier_with_a_default_factory_is_reported(self, shop):
        findings = shop(
            "code: str = field("
            "identifier=True, max_length=8, default_factory=lambda: 'A-1')",
            "",
        )

        assert [d["field"] for d in findings] == ["code"]

    def test_a_reference_to_another_aggregate_is_reported(self, shop):
        findings = shop(
            "vendor = Reference(Vendor)",
            "",
            extra="class Vendor(Aggregate):\n    name: str\n",
            also=("Vendor",),
        )

        assert [d["field"] for d in findings] == ["vendor"]

    def test_a_reference_differs_from_another_field_of_the_same_name(self, shop):
        [finding] = shop(
            "vendor = Reference(Vendor)",
            "vendor: str",
            extra="class Vendor(Aggregate):\n    name: str\n",
            also=("Vendor",),
        )

        assert finding["field"] == "vendor"
        assert "differs from the same field" in finding["message"]
        assert '`kind` is `"standard"` on `LinePayload`' in finding["message"]

    @pytest.mark.parametrize("option", ["identifier", "unique"])
    @pytest.mark.parametrize("default", ["", "default=None, "])
    def test_optionality_of_an_identity_field_is_not_compared(
        self, shop, option, default
    ):
        line = f"code: str = field({option}=True, max_length=8, min_length=1)"
        payload = f"code: str | None = field({default}max_length=8, min_length=1)"

        assert shop(line, payload) == []

    @pytest.mark.parametrize("option", ["identifier", "unique"])
    def test_a_limit_of_an_identity_field_is_compared(self, shop, option):
        line = f"code: str = field({option}=True, max_length=8, min_length=1)"

        [finding] = shop(line, "code: str | None = field(max_length=9, min_length=1)")

        assert "`max_length` is `9`" in finding["message"]
        assert "nullable" not in finding["message"]


class TestSuppression:
    def test_suppress_checks_on_the_value_object_silences_the_finding(self, shop):
        options = ', suppress_checks=["VALUE_OBJECT_ENTITY_MISMATCH"]'

        assert shop("quantity: int", "", options=options) == []


class TestLineOrder:
    def test_line_99_comes_before_line_100(self, shop):
        """A comparison of the lines as text would name line 100."""
        call = "OrderLine.from_value_object(command.line)"
        source = _HEADER + _BODY
        first_line = source[: source.index("{body}")].count("\n") + 1
        # ``{line}`` holds one line, as it does in the template.
        padding = "\n" * (99 - first_line)

        [finding] = shop(
            "quantity: int", "", extra=padding, body=f"first = {call}\n        {call}"
        )

        assert "Handler.place, line 99`" in finding["message"]


class TestAggregates:
    def test_an_aggregate_receiver_is_checked(self):
        findings = _found(
            _build(
                accounts.Account,
                accounts.AccountPayload,
                accounts.OpenAccount,
                accounts.Handler,
            )
        )

        assert [d["field"] for d in findings] == ["credit_limit"]
        assert findings[0]["element"] == f"{accounts.__name__}.AccountPayload"
        assert "`Account`" in findings[0]["message"]


class TestGeneratedValueObject:
    def test_a_generated_payload_drops_the_limit(self):
        ir = _build(
            generated.Order,
            generated.OrderItem,
            generated.Payload,
            generated.PlaceOrder,
            generated.Handler,
        )

        findings = _found(ir)
        command = ir["clusters"][f"{generated.__name__}.Order"]["commands"][
            f"{generated.__name__}.PlaceOrder"
        ]
        assert [d["field"] for d in findings] == ["sku"]
        assert findings[0]["element"] == command["fields"]["item"]["target"]
        assert "`max_length` is not set" in findings[0]["message"]


class TestAssociations:
    def test_matching_payload_fields_are_reported_and_still_fill_the_entity(self):
        domain = Domain(name="Associations", root_path=ROOT)
        for cls in (
            associations.Vendor,
            associations.Order,
            associations.OrderItem,
            associations.GiftWrap,
            associations.OrderItemPayload,
            associations.GiftWrapPayload,
            associations.OrderPayload,
            associations.PlaceOrder,
            associations.Handler,
        ):
            domain.register(cls)
        domain.init(traverse=False)
        try:
            findings = _found(IRBuilder(domain).build())
            with domain.domain_context():
                order = associations.Order.from_value_object(
                    associations.OrderPayload(
                        vendor_id="V-1",
                        items=[associations.OrderItemPayload(sku="A-1")],
                        gift_wrap=associations.GiftWrapPayload(colour="red"),
                    )
                )
                assert order.vendor_id == "V-1"
                assert [item.sku for item in order.items] == ["A-1"]
                assert order.gift_wrap.colour == "red"
        finally:
            domain.close()

        messages = {d["field"]: d["message"] for d in findings}
        assert sorted(messages) == ["gift_wrap", "items", "vendor"]
        assert "does not declare field `vendor`" in messages["vendor"]
        assert '`"has_many"` on `Order`' in messages["items"]
        assert '`"has_one"` on `Order`' in messages["gift_wrap"]


class TestInheritedMethods:
    def test_a_call_in_an_unregistered_mixin_gives_no_finding(self):
        assert hasattr(inherited.InheritsTheCall, "place")
        assert "place" not in vars(inherited.InheritsTheCall)

        assert _found(_build(*_ELEMENTS, inherited.InheritsTheCall)) == []


class TestReboundNames:
    """A name that the module can bind again gives no finding.

    Each binding keeps the class, so the domain still initializes.
    """

    @pytest.mark.parametrize("name", ["LinePayload", "OrderLine", "PlaceOrder"])
    @pytest.mark.parametrize(
        "rebind",
        [
            "if Order:\n    {name} = {name}",
            "try:\n    {name} = {name}\nfinally:\n    pass",
            "for {name} in [{name}]:\n    pass",
            "def swap():\n    global {name}\n    {name} = {name}",
        ],
        ids=["if", "try", "for", "global"],
    )
    def test_a_rebound_name_gives_no_finding(self, shop, name, rebind):
        argument = "command.line" if name == "PlaceOrder" else "LinePayload(sku='A-1')"

        findings = shop(
            "quantity: int",
            "",
            after=rebind.format(name=name),
            body=f"return OrderLine.from_value_object({argument})",
        )

        assert findings == []

    def test_a_name_bound_once_after_an_unrelated_block_gives_the_finding(self, shop):
        findings = shop(
            "quantity: int",
            "",
            after="if Order:\n    other = Money\n",
            body="return OrderLine.from_value_object(LinePayload(sku='A-1'))",
        )

        assert [d["field"] for d in findings] == ["quantity"]


class TestOverriddenMethods:
    def _build(self, handler):
        return _found(
            _build(
                overridden.Order,
                overridden.PlainItem,
                overridden.PricedItem,
                overridden.InheritsThePrice,
                overridden.ItemPayload,
                overridden.PricedPayload,
                handler,
            )
        )

    @pytest.mark.parametrize(
        "handler",
        [
            overridden.ToTheOverride,
            overridden.ToTheInheritedOverride,
            overridden.FromTheOverride,
        ],
        ids=lambda cls: cls.__name__,
    )
    def test_a_conversion_through_an_override_gives_no_finding(self, handler):
        assert self._build(handler) == []

    def test_the_same_payload_without_an_override_is_reported(self):
        findings = self._build(overridden.ToThePlainItem)

        assert [d["field"] for d in findings] == ["price"]


class TestPairs:
    def test_each_pair_gives_its_own_finding(self):
        findings = _found(
            _build(
                pairs.Order,
                pairs.Item,
                pairs.Parcel,
                pairs.Sticker,
                pairs.ItemPayload,
                pairs.OtherPayload,
                pairs.Handler,
            )
        )

        prefix = f"{pairs.__name__}."
        found = {
            (
                finding["element"].removeprefix(prefix),
                finding["message"].partition(" of `")[2].partition("`")[0],
                finding["field"],
            )
            for finding in findings
        }
        assert len(findings) == len(found)
        assert found == {
            ("ItemPayload", "Item", "quantity"),
            ("ItemPayload", "Parcel", "weight"),
            ("ItemPayload", "Sticker", "order"),
            ("OtherPayload", "Item", "quantity"),
        }

    def test_a_value_object_outside_every_cluster_is_read(self):
        ir = _build(pairs.Order, pairs.Item, pairs.ItemPayload, pairs.OneItemHandler)

        assert f"{pairs.__name__}.ItemPayload" in ir["value_objects"]
        assert [d["field"] for d in _found(ir)] == ["quantity"]


class TestInternalElements:
    @pytest.mark.parametrize("handlers", [(), (pairs.OwnedPayloadHandler,)])
    @pytest.mark.parametrize(
        ("internal", "section"),
        [(pairs.Item, "entities"), (pairs.OwnedPayload, "value_objects")],
        ids=["entity", "value-object"],
    )
    def test_an_internal_element_in_a_cluster_gives_no_finding(
        self, internal, section, handlers
    ):
        domain = Domain(name="Mismatch", root_path=ROOT)
        try:
            for cls in (pairs.Order, pairs.Item, pairs.OwnedPayload, *handlers):
                domain._register_framework_element(
                    cls, internal=cls is internal, auto_generated=False
                )
            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
        finally:
            domain.close()

        cluster = ir["clusters"][f"{pairs.__name__}.Order"]
        assert f"{pairs.__name__}.{internal.__name__}" in cluster[section]
        assert _found(ir) == []

    def test_the_same_pair_is_reported_when_neither_is_internal(self):
        findings = _found(
            _build(
                pairs.Order, pairs.Item, pairs.OwnedPayload, pairs.OwnedPayloadHandler
            )
        )

        assert [d["field"] for d in findings] == ["quantity"]


class TestNestedComprehensions:
    def test_a_deep_nesting_is_walked_once(self):
        """A walk that visits each outermost iterable twice does not finish."""
        nested = "convert(x)"
        for _ in range(40):
            nested = f"[x for x in {nested}]"
        [method] = ast.parse(f"def place(x):\n    return {nested}\n").body
        [call] = [node for node in ast.walk(method) if isinstance(node, ast.Call)]

        assert _enclosing_comprehensions(method, call) == ()
