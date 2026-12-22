import pytest

from protean import Aggregate, Domain, ValueObject
from protean.fields import Dict, List
from protean.fields import ValueObject as ValueObjectField
from protean.fields.simple import Float, String
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from tests.ir.diagnostics._helpers import (
    _codes_for,
)


class Order(Aggregate):
    total = Float()


class Money(ValueObject, part_of=Order):
    amount = Float()
    currency = String()


class BaseOrder(Aggregate):
    """Registered ``abstract`` by the test that reads it."""

    total = Float()


class ShippingLabel(ValueObject, part_of=BaseOrder):
    carrier = String()
    tags = List()


class ShippingLabelWithSuppressChecks(
    ValueObject,
    part_of=Order,
    suppress_checks=["VALUE_OBJECT_MUTABLE_FIELD"],
):
    carrier = String()
    tags = List()


class ShippingLabelWithListTags(ValueObject, part_of=Order):
    carrier = String()
    tags = List()


class ShippingLabelWithDictTags(ValueObject, part_of=Order):
    carrier = String()
    tags = Dict()


class Stamp(ValueObject):
    code = String()


class Bundle(ValueObject, part_of=Order):
    ref: str
    lines: list[str]
    labels: set[str]
    stamps: dict[str, Stamp]
    stamp_list: list[Stamp]
    stamp_set: set[Stamp]


class LegacyBundle(ValueObject, part_of=Order):
    ref = String()
    stamps = List(content_type=ValueObjectField(Stamp))


class Manifest(ValueObject, part_of=Order):
    ref = String()
    items = List()


# A ``list`` or ``dict`` field gives a value object mutable state, which breaks
# equality by value.
class TestValueObjectMutableField:
    @pytest.mark.parametrize(
        "label",
        [ShippingLabelWithListTags, ShippingLabelWithDictTags],
        ids=["list", "dict"],
    )
    def test_mutable_field_flagged(self, label):
        domain = Domain(name="VOMutable", root_path=".")
        try:
            domain.register(Order)
            domain.register(label)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            diags = [
                d
                for d in ir["diagnostics"]
                if d["code"] == "VALUE_OBJECT_MUTABLE_FIELD"
            ]
            assert len(diags) == 1
            d = diags[0]
            assert d["element"] == fqn(label)
            assert d["field"] == "tags"
            assert d["level"] == "warning"
            assert d["category"] == "aggregate_design"
            assert d["rule"]["rationale"]
            assert d["rule"]["fix"]
            assert d["suggestion"] == d["rule"]["fix"]
        finally:
            domain.close()

    def test_each_annotated_collection_is_flagged(self):
        domain = Domain(name="VOCollections", root_path=".")
        try:
            domain.register(Order)
            domain.register(Stamp, part_of=Order)
            domain.register(Bundle)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            messages = {
                d["field"]: d["message"]
                for d in ir["diagnostics"]
                if d["code"] == "VALUE_OBJECT_MUTABLE_FIELD"
                and d["element"] == fqn(Bundle)
            }
            assert set(messages) == {
                "lines",
                "labels",
                "stamps",
                "stamp_list",
                "stamp_set",
            }
            assert "(`List`)" in messages["lines"]
            assert "(`Set`)" in messages["labels"]
            assert "(`value_object_dict`)" in messages["stamps"]
            assert "(`value_object_list`)" in messages["stamp_list"]
            assert "(`value_object_set`)" in messages["stamp_set"]
        finally:
            domain.close()

    def test_a_list_of_value_objects_field_function_is_flagged(self):
        domain = Domain(name="VOLegacyList", root_path=".")
        try:
            domain.register(Order)
            domain.register(Stamp, part_of=Order)
            domain.register(LegacyBundle)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            messages = [
                d["message"]
                for d in ir["diagnostics"]
                if d["code"] == "VALUE_OBJECT_MUTABLE_FIELD"
                and d["element"] == fqn(LegacyBundle)
            ]
            assert len(messages) == 1, messages
            assert "`stamps` (`value_object_list`)" in messages[0]
        finally:
            domain.close()

    def test_scalar_only_vo_not_flagged(self):
        domain = Domain(name="VOScalar", root_path=".")
        try:
            domain.register(Order)

            domain.register(Money)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "VALUE_OBJECT_MUTABLE_FIELD" not in codes
        finally:
            domain.close()

    def test_abstract_aggregate_vo_not_flagged(self):
        # An abstract aggregate cannot be instantiated, so the rule checks no
        # element of its cluster.
        domain = Domain(name="VOAbstract", root_path=".")
        try:
            domain.register(BaseOrder, abstract=True)
            domain.register(ShippingLabel)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "VALUE_OBJECT_MUTABLE_FIELD" not in codes
        finally:
            domain.close()

    def test_suppress_checks_drops_code(self):
        domain = Domain(name="VOSuppress", root_path=".")
        try:
            domain.register(Order)

            domain.register(ShippingLabelWithSuppressChecks)

            domain.register(Manifest)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            # Manifest has the same shape, a ``String`` and a ``List``, with no
            # suppression. Manifest still gets a warning, so the rule is active
            # and suppression applies to one element only.
            assert "VALUE_OBJECT_MUTABLE_FIELD" not in _codes_for(ir, "ShippingLabel")
            assert "VALUE_OBJECT_MUTABLE_FIELD" in _codes_for(ir, "Manifest")
        finally:
            domain.close()
