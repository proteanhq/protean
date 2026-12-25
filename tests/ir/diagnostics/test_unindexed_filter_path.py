"""Test the rule against the sample domain in :mod:`tests.ir.support.unindexed_filter_domain.catalog`.

The rule reads method bodies through the static analysis in
``protean.ir.analysis``, which needs real, importable source.
"""

import re
from pathlib import Path

import pytest

from protean import Domain
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from tests.ir.support import unindexed_filter_domain as _pkg
from tests.ir.support.unindexed_filter_domain import catalog

CORPUS_ROOT = str(Path(_pkg.__file__).parent)

_CALLSITE_RE = re.compile(r"filtered by `(?P<fqn>[\w.]+)\.(?P<method>\w+), line (\d+)`")


def _flagged(ir: dict) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == "UNINDEXED_FILTER_PATH"]


def _method_of(finding: dict) -> str:
    match = _CALLSITE_RE.search(finding["message"])
    assert match, f"message names no call-site: {finding['message']}"
    return match.group("method")


def _flagged_methods(ir: dict) -> list[str]:
    return [_method_of(d) for d in _flagged(ir)]


@pytest.fixture(scope="module")
def flagged_ir() -> dict:
    """Return the IR of the whole corpus, built once per module.

    ``Account`` carries no index and a ``unique`` email. The repositories and the
    application service filter on every field, so one build holds every indexed
    and every flagged case.
    """
    domain = Domain(name="UnindexedFilterPath", root_path=CORPUS_ROOT)
    domain.register(catalog.Order)
    domain.register(catalog.Account)
    domain.register(catalog.OrderRepository)
    domain.register(catalog.AccountRepository)
    domain.register(catalog.OrderService)
    domain.init(traverse=False)
    ir = IRBuilder(domain).build()
    domain.close()
    return ir


class TestUnindexedFilterPath:
    def test_indexed_field_not_flagged(self, flagged_ir):
        assert "filter_indexed" not in _flagged_methods(flagged_ir)

    def test_leading_composite_column_not_flagged(self, flagged_ir):
        assert "filter_leading_composite" not in _flagged_methods(flagged_ir)

    def test_identity_get_not_flagged(self, flagged_ir):
        """Every backend indexes the primary key."""
        assert "get_identity" not in _flagged_methods(flagged_ir)

    def test_unique_field_not_flagged(self, flagged_ir):
        """The unique constraint covers a ``unique`` field."""
        assert "filter_unique" not in _flagged_methods(flagged_ir)

    def test_plain_field_flagged(self, flagged_ir):
        findings = [d for d in _flagged(flagged_ir) if _method_of(d) == "filter_plain"]
        # Both repositories define ``filter_plain``, on Order.name and
        # Account.city, so the test picks the Order one.
        order = [d for d in findings if d["element"] == fqn(catalog.Order)]
        assert len(order) == 1, order
        finding = order[0]
        assert finding["field"] == "name"
        assert finding["category"] == "persistence"
        assert finding["level"] == "warning"
        assert "Order" in finding["message"]
        assert "name" in finding["message"]
        assert finding["rule"]["rationale"]
        assert finding["rule"]["fix"]
        assert "name" in finding["suggestion"]

    def test_nonleading_composite_column_flagged(self, flagged_ir):
        """A composite index serves a filter on its leading column only."""
        findings = [
            d
            for d in _flagged(flagged_ir)
            if _method_of(d) == "filter_nonleading_composite"
        ]
        assert len(findings) == 1, findings
        assert findings[0]["field"] == "region"
        assert findings[0]["element"] == fqn(catalog.Order)

    def test_get_on_plain_field_flagged(self, flagged_ir):
        findings = [d for d in _flagged(flagged_ir) if _method_of(d) == "get_plain"]
        assert len(findings) == 1, findings
        assert findings[0]["field"] == "name"

    def test_operator_lookup_filters_the_base_field(self, flagged_ir):
        """The rule strips the ``__<lookup>`` suffix from ``name__contains``, so the suggested ``Index`` names the column ``name``."""
        findings = [
            d for d in _flagged(flagged_ir) if _method_of(d) == "filter_operator_lookup"
        ]
        assert len(findings) == 1, findings
        assert findings[0]["field"] == "name"
        assert "name" in findings[0]["suggestion"]

    def test_operator_lookup_on_indexed_base_not_flagged(self, flagged_ir):
        assert "filter_indexed_operator_lookup" not in _flagged_methods(flagged_ir)

    def test_second_aggregate_attributed(self, flagged_ir):
        account = [
            d for d in _flagged(flagged_ir) if d["element"] == fqn(catalog.Account)
        ]
        assert len(account) == 1, account
        assert account[0]["field"] == "city"
        assert _method_of(account[0]) == "filter_plain"

    def test_application_service_filter_path_found(self, flagged_ir):
        findings = [
            d for d in _flagged(flagged_ir) if _method_of(d) == "by_plain_field"
        ]
        assert len(findings) == 1, findings
        finding = findings[0]
        assert finding["element"] == fqn(catalog.Order)
        assert finding["field"] == "name"
        match = _CALLSITE_RE.search(finding["message"])
        assert match, finding["message"]
        assert match.group("fqn") == fqn(catalog.OrderService)
        assert match.group("method") == "by_plain_field"
        assert int(match.group(3)) > 0
        assert "/" not in finding["message"], "no absolute path in the message"

    def test_one_finding_per_call_site(self, flagged_ir):
        """UNBOUNDED_INDEXED_STRING also reports each occurrence."""
        findings = [d for d in _flagged(flagged_ir) if _method_of(d) == "filter_twice"]
        assert len(findings) == 2, findings
        assert all(d["field"] == "name" for d in findings)

    def test_dynamic_filter_not_flagged(self, flagged_ir):
        """``filter(**kwargs)`` names no field."""
        assert "filter_dynamic" not in _flagged_methods(flagged_ir)

    def test_variable_receiver_not_flagged(self, flagged_ir):
        """A ``.filter`` on a plain parameter has receiver role UNKNOWN, so the rule skips it."""
        assert "filter_variable" not in _flagged_methods(flagged_ir)

    def test_application_service_variable_receiver_not_flagged(self, flagged_ir):
        assert "by_variable" not in _flagged_methods(flagged_ir)

    def test_no_message_carries_an_absolute_path(self, flagged_ir):
        """The IR carries a content checksum.

        An absolute source path in a message would make a committed baseline
        differ per machine. That difference would break the staleness check
        across machines.
        """
        findings = _flagged(flagged_ir)
        assert len(findings) > 0
        for finding in findings:
            assert CORPUS_ROOT not in finding["message"], finding["message"]
            assert ".py" not in finding["message"], finding["message"]

    def test_total_finding_count_is_exact(self, flagged_ir):
        """The rule reports each uncovered call site in the sample domain once.

        The sites are ``filter_plain`` on each repository,
        ``filter_nonleading_composite``, ``get_plain``, both ``filter_twice``
        calls, ``by_plain_field`` and ``filter_operator_lookup``.
        """
        assert len(_flagged(flagged_ir)) == 8

    def test_determinism_same_domain_same_findings(self):
        def build() -> list[dict]:
            domain = Domain(name="UnindexedFilterPathDet", root_path=CORPUS_ROOT)
            domain.register(catalog.Order)
            domain.register(catalog.OrderRepository)
            domain.init(traverse=False)
            flagged = _flagged(IRBuilder(domain).build())
            domain.close()
            return flagged

        first, second = build(), build()
        assert [d["message"] for d in first] == [d["message"] for d in second]
        assert len(first) > 0


class TestUnindexedFilterPathSuppression:
    """All three suppression layers silence a UNINDEXED_FILTER_PATH finding."""

    def _order_with_plain_filter(
        self,
        name: str,
        order: type = catalog.Order,
        repository: type = catalog.OrderRepository,
    ) -> dict:
        domain = Domain(name=name, root_path=CORPUS_ROOT)
        domain.register(order)
        domain.register(repository)
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
        domain.close()
        return ir

    def test_control_domain_has_the_finding(self):
        """The suppression tests in this class compare against this finding."""
        ir = self._order_with_plain_filter("SuppressControl")
        assert any(d["field"] == "name" for d in _flagged(ir))

    def test_suppress_checks_on_aggregate_removes_finding(self):
        """The rule keys the finding on the aggregate, because the ``Index()`` fix goes there."""
        ir = self._order_with_plain_filter(
            "SuppressAgg",
            catalog.OrderWithSuppressChecks,
            catalog.OrderWithSuppressChecksRepository,
        )
        assert _flagged(ir) == []

    def test_lint_suppressions_allow_list_grandfathers(self):
        domain = Domain(name="SuppressAllowList", root_path=CORPUS_ROOT)
        domain.config["lint"] = {"suppressions": {"UNINDEXED_FILTER_PATH": 100}}
        domain.register(catalog.Order)
        domain.register(catalog.OrderRepository)
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
        domain.close()
        assert _flagged(ir) == []


@pytest.fixture(scope="module")
def receiver_ir() -> dict:
    """Return the IR of a service that filters through a repository class (case 1) and an event class (case 4)."""
    domain = Domain(name="ReceiverCases", root_path=CORPUS_ROOT)
    domain.register(catalog.Order)
    domain.register(catalog.OrderRepository)
    domain.register(catalog.OrderPlaced)
    domain.register(catalog.ReceiverCaseService)
    domain.init(traverse=False)
    ir = IRBuilder(domain).build()
    domain.close()
    return ir


class TestUnindexedFilterPathReceiverResolution:
    """The rule resolves the target of a filter in four cases.

    1. The receiver resolves to a repository.
    2. The receiver resolves to an aggregate.
    3. A repository query is rooted at ``self``.
    4. The receiver resolves to another element.
    """

    def test_receiver_resolving_to_a_repository_joins_case_1(self, receiver_ir):
        """``OrderRepository.filter(...)`` resolves to the registered repository, so the target is its aggregate."""
        findings = [
            d for d in _flagged(receiver_ir) if _method_of(d) == "via_repository_class"
        ]
        assert len(findings) == 1, findings
        assert findings[0]["element"] == fqn(catalog.Order)
        assert findings[0]["field"] == "name"

    def test_receiver_resolving_to_a_non_repository_element_is_skipped_case_4(
        self, receiver_ir
    ):
        """The receiver resolves to an event.

        An event is neither a repository nor an aggregate, so the filter has no
        join target.
        """
        assert "via_event_class" not in _flagged_methods(receiver_ir)


class TestUnindexedFilterPathBoundary:
    """The rule misses these cases by design, as its documentation states."""

    def test_abstract_aggregate_target_not_flagged(self):
        """An abstract aggregate emits no table.

        UNBOUNDED_INDEXED_STRING skips an abstract aggregate the same way.
        """
        domain = Domain(name="AbstractTarget", root_path=CORPUS_ROOT)
        domain.register(catalog.Order, abstract=True)
        domain.register(catalog.OrderRepository)
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
        domain.close()
        assert _flagged(ir) == []

    def test_raw_index_on_a_database_model_does_not_cover_a_filtered_field(self):
        """The rule reads an aggregate's own indexes, never a database model's raw indexes."""
        domain = Domain(name="RawIndexTarget", root_path=CORPUS_ROOT)
        domain.register(catalog.OrderWithRawIndex)
        domain.register(catalog.OrderWithRawIndexModel)
        domain.register(catalog.OrderWithRawIndexRepository)
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
        domain.close()
        assert any(
            _method_of(d) == "filter_plain" and d["field"] == "name"
            for d in _flagged(ir)
        )


@pytest.fixture(scope="module")
def scalar_scope_ir() -> dict:
    """Return the IR of ``Customer``, whose repository filters on ``address``, ``vendor`` and ``name``.

    ``address`` is a value object, ``vendor`` references ``Vendor`` and ``name`` is
    plain. No index is declared, so only the scalar filter can fire.
    """
    domain = Domain(name="ScalarScope", root_path=CORPUS_ROOT)
    domain.register(catalog.Address)
    domain.register(catalog.Vendor)
    domain.register(catalog.Customer)
    domain.register(catalog.CustomerRepository)
    domain.init(traverse=False)
    ir = IRBuilder(domain).build()
    domain.close()
    return ir


class TestUnindexedFilterPathScalarScope:
    """The rule skips a filter on a value object or an association, because no single column takes that field's name."""

    def test_scalar_filter_is_the_positive_control(self, scalar_scope_ir):
        """The scalar filter fires, so the skips in this class exclude real findings."""
        findings = [
            d for d in _flagged(scalar_scope_ir) if _method_of(d) == "filter_scalar"
        ]
        assert len(findings) == 1, findings
        assert findings[0]["field"] == "name"

    def test_value_object_filter_is_not_flagged(self, scalar_scope_ir):
        """A value object expands into several columns, none of which takes the field's name."""
        assert "filter_value_object" not in _flagged_methods(scalar_scope_ir)

    def test_reference_filter_is_not_flagged(self, scalar_scope_ir):
        """The persisted foreign key column takes the shadow name ``vendor_id``.

        No column takes the declared name ``vendor``.
        """
        assert "filter_reference" not in _flagged_methods(scalar_scope_ir)


class TestUnindexedFilterPathFieldNamedAsALookup:
    def test_a_field_whose_name_holds_two_underscores_is_flagged_by_its_name(self):
        """The rule reads a whole key as a field name first, as a query does."""
        domain = Domain(name="FieldNamedAsLookup", root_path=CORPUS_ROOT)
        domain.register(catalog.Gauge)
        domain.register(catalog.GaugeRepository)
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()
        domain.close()
        assert sorted((_method_of(d), d["field"]) for d in _flagged(ir)) == [
            ("filter_field_named_as_a_lookup", "level__in"),
            ("filter_lookup_on_that_field", "level__in"),
        ]
