import pytest

from protean import Aggregate, Domain
from protean.fields import field
from protean.ir.builder import IRBuilder
from tests.ir.diagnostics._helpers import (
    _FIXTURES,
    _build_five_finding_domain,
)


class Widget(Aggregate):
    label: str | None = field(max_length=50, default=None)


class TestSuppressionAllowList:
    def _handler_gap_elements(self, ir: dict) -> list[str]:
        return sorted(
            d["element"]
            for d in ir["diagnostics"]
            if d["code"] == "AGGREGATE_WITHOUT_COMMAND_HANDLER"
        )

    def test_survivors_are_the_deterministic_tail(self):
        """The allow list exempts the first N findings in (code, element, field, message) order."""
        domain = _build_five_finding_domain({"AGGREGATE_WITHOUT_COMMAND_HANDLER": 2})
        ir = IRBuilder(domain).build()

        all_elements = sorted(
            fqn
            for fqn in {
                d["element"]
                for d in IRBuilder(_build_five_finding_domain()).build()["diagnostics"]
                if d["code"] == "AGGREGATE_WITHOUT_COMMAND_HANDLER"
            }
        )
        assert len(all_elements) == 5
        expected_survivors = all_elements[2:]
        assert self._handler_gap_elements(ir) == expected_survivors

    def test_build_is_deterministic(self):
        domain = _build_five_finding_domain({"AGGREGATE_WITHOUT_COMMAND_HANDLER": 2})
        first = IRBuilder(domain).build()["diagnostics"]
        second = IRBuilder(domain).build()["diagnostics"]
        assert first == second

    @pytest.mark.parametrize(
        "suppressions",
        [None, {"AGGREGATE_WITHOUT_COMMAND_HANDLER": 0}],
        ids=["no-suppressions-key", "zero-count"],
    )
    def test_no_count_or_zero_count_keeps_every_finding(self, suppressions):
        domain = _build_five_finding_domain(suppressions)
        ir = IRBuilder(domain).build()
        assert len(self._handler_gap_elements(ir)) == 5

    def test_custom_rule_findings_are_subject_to_allow_list(self):
        domain = Domain(name="CustomAllowList", root_path=".")
        try:
            domain.config["lint"] = {
                "rules": [f"{_FIXTURES}.repeated_code_rule"],
                "suppressions": {"REPEATED": 1},
            }

            domain.register(Widget)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            repeated = [d for d in ir["diagnostics"] if d["code"] == "REPEATED"]
            # The allow list exempts the first of the three findings the rule emits.
            assert len(repeated) == 2
            assert all(d["category"] == "custom" for d in repeated)
        finally:
            domain.close()

    def test_grandfathered_set_follows_sort_not_emission_order(self):
        """The rule emits findings in the order z, a, q, b, k.

        The allow list exempts ``a`` and ``b``, the first two in sorted order.
        With ``survivors.sort(...)`` replaced by a no-op, the allow list would
        exempt ``z`` and ``a``, and the test would fail.
        """
        domain = Domain(name="ScrambledAllowList", root_path=".")
        try:
            domain.config["lint"] = {
                "rules": [f"{_FIXTURES}.scrambled_code_rule"],
                "suppressions": {"SCRAMBLED": 2},
            }

            domain.register(Widget)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            survivors = sorted(
                d["element"] for d in ir["diagnostics"] if d["code"] == "SCRAMBLED"
            )
            assert survivors == ["test.k", "test.q", "test.z"]
        finally:
            domain.close()
