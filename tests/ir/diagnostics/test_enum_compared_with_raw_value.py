"""Test the rule against the sample domain in :mod:`tests.ir.support.enum_comparison_domain.catalog`.

The rule reads method bodies through the static analysis in
``protean.ir.analysis``, which needs real, importable source.
"""

import inspect
import re
from pathlib import Path

import pytest

from protean import Domain
from protean.ir.builder import IRBuilder
from protean.ir.diagnostics import REGISTRY, DiagnosticCode
from tests.ir.support import enum_comparison_domain as _pkg
from tests.ir.support.enum_comparison_domain import catalog

CORPUS_ROOT = str(Path(_pkg.__file__).parent)

CODE = DiagnosticCode.ENUM_COMPARED_WITH_RAW_VALUE

_METHOD_RE = re.compile(r"^Method `(?P<method>\w+)` of `(?P<cls>\w+)`")

_ALL_ELEMENTS = (
    catalog.Order,
    catalog.SpecialOrder,
    catalog.LineItem,
    catalog.Address,
    catalog.TextOrder,
    catalog.ShipOrder,
    catalog.OrderCommandHandler,
    catalog.OrderRepository,
)


def _build(name: str, *elements: type, lint: dict | None = None) -> dict:
    domain = Domain(name=name, root_path=CORPUS_ROOT)
    if lint is not None:
        domain.config["lint"] = lint
    for element in elements:
        domain.register(element)
    try:
        domain.init(traverse=False)
        return IRBuilder(domain).build()
    finally:
        domain.close()


def _flagged(ir: dict) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == CODE]


def _by_method(ir: dict) -> dict[tuple[str, str], list[dict]]:
    found: dict[tuple[str, str], list[dict]] = {}
    for finding in _flagged(ir):
        match = _METHOD_RE.search(finding["message"])
        assert match, f"message names no method: {finding['message']}"
        found.setdefault((match["cls"], match["method"]), []).append(finding)
    return found


def _one(ir: dict, method: str, cls: str = "Order") -> dict:
    findings = _by_method(ir).get((cls, method), [])
    assert len(findings) == 1, findings
    return findings[0]


def _line_of(cls: type, method: str) -> int:
    """Return the line of the ``return`` statement that holds the comparison."""
    lines, start = inspect.getsourcelines(getattr(cls, method))
    offset = next(i for i, line in enumerate(lines) if "return" in line)
    return start + offset


@pytest.fixture(scope="module")
def corpus_ir() -> dict:
    return _build("EnumComparison", *_ALL_ELEMENTS)


class TestReportedComparisons:
    def test_text_comparison_is_a_warning_at_its_line(self, corpus_ir):
        finding = _one(corpus_ir, "eq_text")

        assert finding["level"] == "warning"
        assert finding["category"] == "aggregate_design"
        assert finding["element"] == f"{catalog.__name__}.Order"
        assert finding["field"] == "status"
        assert f"(line {_line_of(catalog.Order, 'eq_text')})" in finding["message"]
        assert "`OrderStatus.SHIPPED`" in finding["message"]
        assert finding["suggestion"] == "self.status == OrderStatus.SHIPPED"

    def test_member_value_with_not_equal_is_reported(self, corpus_ir):
        finding = _one(corpus_ir, "ne_member_value")

        assert (
            f"(line {_line_of(catalog.Order, 'ne_member_value')})" in finding["message"]
        )
        assert finding["suggestion"] == "self.status != OrderStatus.SHIPPED"

    def test_member_value_names_the_member(self, corpus_ir):
        finding = _one(corpus_ir, "eq_member_value")

        assert "`OrderStatus.SHIPPED`" in finding["message"]

    def test_reversed_operands_are_reported(self, corpus_ir):
        assert _one(corpus_ir, "reversed_operands")["field"] == "status"

    def test_membership_test_gives_one_finding_naming_each_member(self, corpus_ir):
        finding = _one(corpus_ir, "in_tuple")

        assert "`OrderStatus.SHIPPED`" in finding["message"]
        assert "`OrderStatus.PLACED`" in finding["message"]
        assert finding["suggestion"] == (
            "self.status in (OrderStatus.SHIPPED, OrderStatus.PLACED)"
        )

    def test_one_item_list_suggests_a_one_item_tuple(self, corpus_ir):
        finding = _one(corpus_ir, "not_in_list")

        assert finding["suggestion"] == "self.status not in (OrderStatus.DRAFT,)"

    def test_mixed_membership_names_the_member_and_the_unheld_text(self, corpus_ir):

        finding = _one(corpus_ir, "in_set_mixed")
        message = finding["message"]

        assert "`OrderStatus.SHIPPED`" in message
        assert 'no member of `OrderStatus` holds `"lost"`' in message
        assert (
            "The members of `OrderStatus` are `OrderStatus.DRAFT`, "
            "`OrderStatus.PLACED`, `OrderStatus.SHIPPED`." in message
        )
        assert finding["suggestion"] == REGISTRY[CODE].fix

    def test_optional_enum_field_is_reported(self, corpus_ir):
        assert _one(corpus_ir, "optional_field")["field"] == "previous_status"

    def test_unheld_text_lists_the_members(self, corpus_ir):
        finding = _one(corpus_ir, "unheld_text")

        assert 'no member of `OrderStatus` holds `"lost"`' in finding["message"]
        assert (
            "`OrderStatus.DRAFT`, `OrderStatus.PLACED`, `OrderStatus.SHIPPED`"
            in finding["message"]
        )
        # No member to suggest, so the registry's fix stands.
        assert finding["suggestion"] == REGISTRY[CODE].fix

    def test_str_enum_is_reported_at_warning_level(self, corpus_ir):
        finding = _one(corpus_ir, "str_enum")

        assert finding["level"] == "warning"
        assert "`Channel.WEB`" in finding["message"]

    def test_int_enum_membership_names_each_member(self, corpus_ir):
        message = _one(corpus_ir, "int_enum_in")["message"]

        assert "`Size.SMALL`" in message
        assert "`Size.LARGE`" in message

    def test_int_literal_names_the_member_that_holds_it(self, corpus_ir):
        assert "`Priority.HIGH`" in _one(corpus_ir, "int_held")["message"]

    def test_int_literal_on_the_left_is_reported(self, corpus_ir):
        assert "`Priority.HIGH`" in _one(corpus_ir, "int_reversed")["message"]

    def test_unheld_int_states_no_member_holds_it(self, corpus_ir):
        message = _one(corpus_ir, "int_unheld")["message"]

        assert "no member of `Priority` holds `7`" in message
        assert "`Priority.LOW`, `Priority.HIGH`" in message

    def test_text_never_matches_an_int_member(self, corpus_ir):
        message = _one(corpus_ir, "text_on_int_enum")["message"]

        assert 'no member of `Priority` holds `"2"`' in message

    def test_negative_int_literal_names_the_member_that_holds_it(self, corpus_ir):
        finding = _one(corpus_ir, "int_negative")

        assert "`-1` is the value of `Priority.UNSET`" in finding["message"]
        assert finding["suggestion"] == "self.priority == Priority.UNSET"

    @pytest.mark.parametrize("method", ["in_member_and_text", "in_text_and_name"])
    def test_membership_with_an_unrecognized_item_gives_no_suggestion(
        self, corpus_ir, method
    ):
        """A suggestion rebuilt from the recognized items alone would drop the rest."""
        finding = _one(corpus_ir, method)

        assert "`OrderStatus.SHIPPED`" in finding["message"]
        assert finding["suggestion"] == REGISTRY[CODE].fix

    def test_a_repeated_value_is_named_once(self, corpus_ir):
        finding = _one(corpus_ir, "in_repeated_text")

        assert finding["message"].count("`OrderStatus.SHIPPED`") == 1
        assert finding["suggestion"] == "self.status in (OrderStatus.SHIPPED,)"

    def test_nested_enum_is_named_by_its_class_path(self, corpus_ir):
        finding = _one(corpus_ir, "nested_enum")

        assert "`Shelving.Shelf.TOP`" in finding["message"]
        assert finding["suggestion"] == "self.shelf == Shelving.Shelf.TOP"

    def test_non_ascii_text_is_shown_as_written(self, corpus_ir):
        message = _one(corpus_ir, "non_ascii_text")["message"]

        assert 'no member of `OrderStatus` holds `"café"`' in message

    @pytest.mark.parametrize(
        ("method", "member"),
        [("flag_zero", "Access.NONE"), ("flag_composite", "Access.ALL")],
    )
    def test_zero_and_composite_flag_members_are_named(self, corpus_ir, method, member):
        finding = _one(corpus_ir, method)

        assert f"is the value of `{member}`" in finding["message"]
        assert finding["suggestion"] == f"self.access == {member}"

    def test_unheld_flag_value_lists_every_member_without_aliases(self, corpus_ir):
        message = _one(corpus_ir, "flag_unheld")["message"]

        assert "no member of `Access` holds `8`" in message
        assert (
            "The members of `Access` are `Access.NONE`, `Access.READ`, "
            "`Access.WRITE`, `Access.ALL`." in message
        )

    def test_inherited_field_in_a_subclass_method_is_reported(self, corpus_ir):
        finding = _one(corpus_ir, "inherited_field", cls="SpecialOrder")

        assert finding["element"] == f"{catalog.__name__}.SpecialOrder"

    def test_entity_field_is_reported(self, corpus_ir):
        assert _one(corpus_ir, "entity_compared", cls="LineItem")["field"] == "status"

    def test_value_object_field_is_reported(self, corpus_ir):
        finding = _one(corpus_ir, "value_object_compared", cls="Address")

        assert finding["field"] == "kind"


class TestComparisonsNotReported:
    @pytest.mark.parametrize(
        "method",
        [
            "own_value",
            "str_field",
            "int_field",
            "property_compared",
            "no_member_value",
            "value_through_an_instance",
            "value_from_a_module_not_imported",
            "local_construction",
            "member_compared",
            "nested_function",
            "raising_metaclass",
            "raising_module_getattr",
            "date_member_value",
            "container_on_the_left",
            "enum_name_is_a_parameter",
            "enum_name_is_assigned",
            "self_is_a_comprehension_target",
            "self_is_assigned",
            "self_in_a_static_method",
            "self_second_in_a_static_method",
            "self_is_a_later_parameter",
            "self_in_a_class_method",
        ],
    )
    def test_order_method_is_not_reported(self, corpus_ir, method):
        assert ("Order", method) not in _by_method(corpus_ir)

    @pytest.mark.parametrize("method", ["status_field", "choices_field"])
    def test_text_field_declared_with_an_enum_is_not_reported(self, corpus_ir, method):
        assert ("TextOrder", method) not in _by_method(corpus_ir)

    def test_generated_id_of_several_types_is_not_reported(self, corpus_ir):
        """The generated ``id`` is typed ``str | int | UUID``, a union with no Enum."""
        assert ("TextOrder", "generated_id") not in _by_method(corpus_ir)

    @pytest.mark.parametrize(
        "cls", ["OrderCommandHandler", "OrderRepository", "ShipOrder"]
    )
    def test_element_without_enum_fields_is_not_reported(self, corpus_ir, cls):
        assert not [key for key in _by_method(corpus_ir) if key[0] == cls]

    def test_every_finding_is_an_expected_one(self, corpus_ir):
        """No finding comes from a method outside the reported set."""
        assert set(_by_method(corpus_ir)) == {
            ("Order", method)
            for method in (
                "eq_text",
                "ne_member_value",
                "reversed_operands",
                "in_tuple",
                "not_in_list",
                "in_set_mixed",
                "optional_field",
                "unheld_text",
                "eq_member_value",
                "str_enum",
                "int_enum_in",
                "int_held",
                "int_unheld",
                "int_reversed",
                "text_on_int_enum",
                "int_negative",
                "in_member_and_text",
                "in_text_and_name",
                "in_repeated_text",
                "nested_enum",
                "non_ascii_text",
                "flag_zero",
                "flag_composite",
                "flag_unheld",
            )
        } | {
            ("SpecialOrder", "inherited_field"),
            ("LineItem", "entity_compared"),
            ("Address", "value_object_compared"),
        }


class TestSuppression:
    def test_suppress_checks_removes_the_finding(self):
        control = _build("EnumControl", catalog.Order)
        assert ("Order", "eq_text") in _by_method(control)

        ir = _build("EnumSuppressed", catalog.SuppressedOrder)

        assert _flagged(ir) == []

    def test_lint_suppressions_remove_the_findings(self):
        control = _build("EnumAllowListControl", catalog.Order)
        assert _flagged(control) != []

        ir = _build(
            "EnumAllowList",
            catalog.Order,
            lint={"suppressions": {"ENUM_COMPARED_WITH_RAW_VALUE": 100}},
        )

        assert _flagged(ir) == []


class TestIRUnchanged:
    def test_field_entry_is_the_same_without_the_comparison(self):
        """The rule adds nothing to the field's IR entry.

        The rule writes no IR data today. The test guards against a later
        change that does.
        """
        with_comparison = _build("EnumWith", catalog.Order)
        assert ("Order", "eq_text") in _by_method(with_comparison)
        without = _build("EnumWithout", catalog.PlainOrder)

        def status_entry(ir: dict) -> dict:
            (cluster,) = ir["clusters"].values()
            return cluster["aggregate"]["fields"]["status"]

        assert status_entry(with_comparison) == status_entry(without)
