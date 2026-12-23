"""``protean check`` reports nothing for a value object's list, dict and set fields."""

from typing import Any

import pytest

from protean import Aggregate, Domain, ValueObject
from protean.fields import List, String
from protean.fields import ValueObject as ValueObjectField
from protean.ir.builder import IRBuilder
from protean.ir.diagnostics import DiagnosticCode
from protean.utils import fqn

REMOVED_CODE = "VALUE_OBJECT_MUTABLE_FIELD"


class Shipment(Aggregate):
    carrier = String(max_length=50)


class Stamp(ValueObject):
    code: str


class ShippingLabel(ValueObject, part_of=Shipment):
    tags: list[str]
    attributes: dict[str, Any]
    zones: set[str]


class UnplacedLabel(ValueObject):
    tags: list[str]
    attributes: dict[str, Any]
    zones: set[str]


class StampSheet(ValueObject, part_of=Shipment):
    stamps: list[Stamp]
    stamps_by_code: dict[str, Stamp]
    distinct_stamps: set[Stamp]
    legacy_stamps = List(content_type=ValueObjectField(Stamp))


class SuppressingLabel(ValueObject, part_of=Shipment, suppress_checks=[REMOVED_CODE]):
    tags: list[str]


def _build_ir(*elements: type, lint: dict[str, Any] | None = None) -> dict[str, Any]:
    domain = Domain(name="ValueObjectCollections", root_path=".")
    if lint is not None:
        domain.config["lint"] = lint
    try:
        for element in elements:
            domain.register(element)
        domain.init(traverse=False)
        return IRBuilder(domain).build()
    finally:
        domain.close()


def _codes_on(ir: dict[str, Any], element: type) -> list[str]:
    return [d["code"] for d in ir["diagnostics"] if d.get("element") == fqn(element)]


@pytest.mark.no_test_domain
class TestCollectionFieldsGetNoFinding:
    @pytest.mark.parametrize("label", [ShippingLabel, StampSheet])
    def test_on_a_value_object_in_a_cluster(self, label):
        ir = _build_ir(Shipment, Stamp, label)

        cluster = ir["clusters"][fqn(Shipment)]
        assert fqn(label) in cluster["value_objects"]
        # The aggregate's finding shows that the rules ran.
        assert "AGGREGATE_WITHOUT_COMMAND_HANDLER" in _codes_on(ir, Shipment)
        assert _codes_on(ir, label) == []

    def test_on_a_value_object_outside_every_cluster(self):
        ir = _build_ir(Shipment, UnplacedLabel)

        assert fqn(UnplacedLabel) in ir["value_objects"]
        assert "AGGREGATE_WITHOUT_COMMAND_HANDLER" in _codes_on(ir, Shipment)
        assert _codes_on(ir, UnplacedLabel) == []


@pytest.mark.no_test_domain
class TestSuppressionOfTheRemovedCode:
    def test_the_code_is_not_registered(self):
        assert "VALUE_OBJECT_INVARIANT_FAILED" in DiagnosticCode.__members__
        assert REMOVED_CODE not in DiagnosticCode.__members__

    def test_suppress_checks_naming_the_code_still_builds(self):
        ir = _build_ir(Shipment, SuppressingLabel)

        assert list(SuppressingLabel.meta_.suppress_checks) == [REMOVED_CODE]
        assert _codes_on(ir, SuppressingLabel) == []

    def test_lint_suppressions_naming_the_code_hides_no_other_finding(self):
        elements = (Shipment, ShippingLabel)

        ir = _build_ir(*elements, lint={"suppressions": {REMOVED_CODE: 1}})

        assert "AGGREGATE_WITHOUT_COMMAND_HANDLER" in _codes_on(ir, Shipment)
        assert ir["diagnostics"] == _build_ir(*elements)["diagnostics"]
