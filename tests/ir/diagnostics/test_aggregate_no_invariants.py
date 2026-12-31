import pytest

from protean import Aggregate, Domain
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from tests.ir.diagnostics._helpers import (
    _codes_for,
)


class Order(Aggregate):
    total: float | None = None


class BaseThing(Aggregate, abstract=True):
    total: float | None = None


class Thing(BaseThing):
    pass


class OrderWithSuppressChecks(Aggregate, suppress_checks=["AGGREGATE_NO_INVARIANTS"]):
    total: float | None = None


class Shipment(Aggregate):
    weight: float | None = None


class OrderWithPreInvariant(Aggregate):
    total: float | None = None

    @invariant.pre
    def total_is_non_negative(self):
        if self.total is not None and self.total < 0:
            raise ValidationError({"total": ["must be non-negative"]})


class OrderWithPostInvariant(Aggregate):
    total: float | None = None

    @invariant.post
    def total_is_non_negative(self):
        if self.total is not None and self.total < 0:
            raise ValidationError({"total": ["must be non-negative"]})


class TestAggregateNoInvariants:
    def test_aggregate_without_invariants_flagged(self):
        domain = Domain(name="NoInvariants", root_path=".")
        try:
            domain.register(Order)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            diags = [
                d for d in ir["diagnostics"] if d["code"] == "AGGREGATE_NO_INVARIANTS"
            ]
            assert len(diags) == 1
            d = diags[0]
            assert d["element"] == fqn(Order)
            assert d["level"] == "info"
            assert d["category"] == "aggregate_design"
            assert d["rule"]["rationale"]
            assert d["rule"]["fix"]
            assert d["suggestion"] == d["rule"]["fix"]
            # This checks a real domain built through IRBuilder, beyond
            # build_diagnostic alone. The protean-overview skill declares
            # AGGREGATE_NO_INVARIANTS. Another skill that declares the code later
            # joins the sorted list, and these assertions still pass.
            assert "protean-overview" in d["teaching_skills"]
            assert d["teaching_skills"] == sorted(d["teaching_skills"])
        finally:
            domain.close()

    @pytest.mark.parametrize(
        "order", [OrderWithPreInvariant, OrderWithPostInvariant], ids=["pre", "post"]
    )
    def test_aggregate_with_invariant_not_flagged(self, order):
        domain = Domain(name="WithInvariant", root_path=".")
        try:
            domain.register(order)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "AGGREGATE_NO_INVARIANTS" not in codes
        finally:
            domain.close()

    def test_only_the_concrete_subclass_of_an_abstract_aggregate_is_flagged(self):
        domain = Domain(name="AbstractAgg", root_path=".")
        try:
            domain.register(Thing)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            flagged = [
                d["element"]
                for d in ir["diagnostics"]
                if d["code"] == "AGGREGATE_NO_INVARIANTS"
            ]
            assert flagged == [fqn(Thing)]
        finally:
            domain.close()

    def test_suppress_checks_drops_code(self):
        domain = Domain(name="NoInvariantsSuppress", root_path=".")
        try:
            domain.register(OrderWithSuppressChecks)

            domain.register(Shipment)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            # Shipment has the same shape as Order and carries no suppression.
            assert "AGGREGATE_NO_INVARIANTS" not in _codes_for(ir, "Order")
            assert "AGGREGATE_NO_INVARIANTS" in _codes_for(ir, "Shipment")
        finally:
            domain.close()
