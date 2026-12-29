import pytest

from protean import Aggregate, Domain
from protean.fields import field
from protean.ir.builder import IRBuilder
from tests.ir.diagnostics._helpers import (
    _assert_naming_diagnostic_shape,
)
from tests.ir.support.type_namespace import field_namespace


class OrderProcessing(Aggregate):
    reference: str | None = field(max_length=50, default=None)


class Notify(Aggregate):
    reference: str | None = field(max_length=50, default=None)


class Recursive(Aggregate):
    reference: str | None = field(max_length=50, default=None)


class Cancelable(Aggregate):
    reference: str | None = field(max_length=50, default=None)


class TestAggregateNotNoun:
    def test_verb_gerund_and_adjective_aggregates_flagged(self):
        domain = Domain(name="AggNaming", root_path=".")
        try:
            domain.register(OrderProcessing)

            domain.register(Notify)

            domain.register(Recursive)

            domain.register(Cancelable)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            findings = [
                d for d in ir["diagnostics"] if d["code"] == "AGGREGATE_NOT_NOUN"
            ]
            assert len(findings) == 4
            flagged = {d["element"] for d in findings}
            assert any("OrderProcessing" in f for f in flagged)
            assert any("Notify" in f for f in flagged)
            assert any("Recursive" in f for f in flagged)
            assert any("Cancelable" in f for f in flagged)
            for diag in findings:
                _assert_naming_diagnostic_shape(diag)
        finally:
            domain.close()

    @pytest.mark.parametrize(
        "names",
        [
            ["Customer", "User", "Supplier", "Auditor"],
            ["Order", "Invoice", "Vendor"],
            ["State", "Certificate", "Template", "Estimate"],
            ["Able"],
        ],
        ids=[
            "agent-nouns-ending-in-er-or-or",
            "plain-nouns",
            "nouns-ending-in-ate",
            "name-equal-to-a-suffix",
        ],
    )
    def test_noun_aggregates_are_not_flagged(self, names):
        # ``NON_NOUN_AGGREGATE_SUFFIXES`` holds no ``-er``, ``-or`` or ``-ate``
        # ending, and adding one fails this test. ``Able`` passes because a name
        # must be longer than a matching suffix.
        domain = Domain(name="AggNamingNouns", root_path=".")
        try:
            for name in names:
                domain.register(
                    type(
                        name,
                        (Aggregate,),
                        field_namespace(
                            {
                                "reference": (
                                    str | None,
                                    field(max_length=50, default=None),
                                )
                            }
                        ),
                    )
                )

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
        finally:
            domain.close()
        findings = [d for d in ir["diagnostics"] if d["code"] == "AGGREGATE_NOT_NOUN"]
        assert findings == []
