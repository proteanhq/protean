"""The tests register the behavior corpus as a real domain, as the fact-catalog tests do.

The registry then resolves a construction and recognizes a repository query.
"""

import ast
from pathlib import Path

import pytest

import protean
import protean.ir
from protean import Domain
from protean.ir.analysis import (
    BehavioralView,
    ElementIndex,
    FilterCallSite,
    ReceiverRole,
    SourceProvider,
)
from protean.ir.analysis._repository_write_pairs import find_write_pairs
from protean.ir.analysis.dataflow import MethodFlow
from protean.ir.builder import IRBuilder
from tests.ir.support import behavioral_domain
from tests.ir.support import es_mixed_write_domain as mixed
from tests.ir.support.behavioral_domain import behavior

pytestmark = pytest.mark.no_test_domain

# The registry records FQNs under Python's module name, which differs from a walk's name.
BEHAVIOR_MODULE = behavior.__name__

PACKAGE_ROOT = str(Path(behavioral_domain.__file__).parent)


@pytest.fixture(scope="module")
def order_domain():
    domain = Domain(name="ViewBehavioral", root_path=PACKAGE_ROOT)
    domain.register(behavior.Order)
    domain.register(behavior.OrderShipped)
    domain.register(behavior.OrderRepository)
    domain.init(traverse=False)
    yield domain
    domain.close()


@pytest.fixture(scope="module")
def view(order_domain):
    return IRBuilder(order_domain).view


@pytest.fixture(scope="module")
def mixed_view():
    domain = Domain(name="ViewMixedWrites", root_path=".")
    for element in (
        mixed.Account,
        mixed.Ledger,
        mixed.Customer,
        mixed.AccountSummary,
        mixed.AccountOpened,
    ):
        domain.register(element)
    handlers = (
        mixed.ExclusiveBranchesHandler,
        mixed.ExclusiveElifHandler,
        mixed.ExclusiveMatchCasesHandler,
        mixed.ConditionalExpressionHandler,
        mixed.EarlyReturnHandler,
        mixed.RaiseAfterMixHandler,
        mixed.ReraisedMixHandler,
        mixed.FinallyCallBeforeLaterWriteHandler,
        mixed.LoopReturnsHandler,
        mixed.WriteAfterBranchHandler,
        mixed.BranchAfterWriteHandler,
        mixed.LoopMixHandler,
        mixed.CaughtExceptionMixHandler,
        mixed.FinallyMixHandler,
        mixed.SequentialOppositeConditionsHandler,
        mixed.ExceptStarMixHandler,
        mixed.ParticipatingWritesHandler,
        mixed.FlowCoverageHandler,
    )
    for handler in handlers:
        domain.register(handler)
    domain.init(traverse=False)
    yield IRBuilder(domain).view
    domain.close()


def _pair_element_names(view, handler, method="on_opened"):
    pairs = view.repository_write_pairs(handler)
    assert method in pairs
    return {
        frozenset(write.element_fqn.rsplit(".", 1)[-1] for write in pair)
        for pair in pairs[method]
    }


class TestElementsToMethods:
    def test_element_methods_returns_the_written_methods(self, view):
        methods = view.element_methods(behavior.OrderRepository)

        assert len(methods) > 0, "OrderRepository must have indexed methods"
        names = {method.name for method in methods}
        assert {"active", "by_reference", "dynamic", "seed"} <= names

    def test_element_class_entry_is_the_indexed_class(self, view):
        entry = view.element_class_entry(behavior.OrderRepository)

        assert entry is not None
        assert entry.qualname == "OrderRepository"
        assert entry.module == BEHAVIOR_MODULE


class TestPerMethodFacts:
    def test_element_facts_maps_names_to_facts(self, view):
        facts = view.element_facts(behavior.OrderRepository)

        assert set(facts) >= {"active", "by_reference", "dynamic"}
        query = next(c for c in facts["active"].calls if c.method == "filter")
        assert query.receiver_role is ReceiverRole.REPOSITORY_QUERY
        assert query.field_names == ("status",)

    def test_method_facts_by_node_returns_that_bodys_facts(self, view):
        """The test asserts the values ``method_facts`` computes for ``between``.

        ``element_facts`` returns the same cached object by construction, so a
        comparison with it would match under any regression.
        """
        entry = view.element_class_entry(behavior.OrderRepository)
        node = entry.method("between").node

        facts = view.method_facts(entry.module, node)

        filters = [c for c in facts.calls if c.method == "filter"]
        assert [c.field_names for c in filters] == [
            ("status", "channel"),
            ("reference",),
        ]
        assert all(c.receiver_role is ReceiverRole.REPOSITORY_QUERY for c in filters)


class TestFilterCallSites:
    def test_filter_call_sites_reports_each_site_and_its_fields_in_order(self, view):
        sites = view.filter_call_sites(behavior.OrderRepository)

        assert len(sites) > 0, "OrderRepository has filter call-sites"
        for site in sites:
            assert isinstance(site, FilterCallSite)
        # ``between`` filters twice, on ``status`` and ``channel`` and then on
        # ``reference``. That pins both the field-name order and the call-site
        # order within a method. ``dynamic`` is written first but sorts last,
        # which pins the name order across methods. It filters on ``**filters``
        # and so names no field. ``by_reference`` calls ``find``, so it has no
        # filter call site.
        pairs = [(site.method_name, site.field_names) for site in sites]
        assert pairs == [
            ("active", ("status",)),
            ("between", ("status", "channel")),
            ("between", ("reference",)),
            ("dynamic", ()),
        ]

    def test_filter_call_sites_carry_a_location(self, view):
        """Each site names where it is, so a rule can report the finding there."""
        sites = view.filter_call_sites(behavior.OrderRepository)
        active = next(s for s in sites if s.method_name == "active")

        assert active.location.line > 0
        assert active.location.path is not None
        assert active.location.path.endswith("behavior.py")

    def test_a_non_repository_filter_is_not_reported_as_a_filter_site(self, view):
        """``stale`` calls ``rows.filter(...)`` on a parameter, so its receiver role is ``UNKNOWN``.

        The test guards the ``receiver_role is REPOSITORY_QUERY`` half of the
        predicate. Without it, the view would report a plain-object ``.filter``
        as a repository filter site.
        """
        # The call is a ``filter`` fact, so the exclusion depends on the receiver
        # role alone.
        stale_call = next(
            c
            for c in view.element_facts(behavior.OrderRepository)["stale"].calls
            if c.method == "filter"
        )
        assert stale_call.receiver_role is ReceiverRole.UNKNOWN

        sites = view.filter_call_sites(behavior.OrderRepository)

        assert "stale" not in {site.method_name for site in sites}

    def test_a_filter_call_site_names_its_method_and_line(self, view):
        sites = view.filter_call_sites(behavior.OrderRepository)
        active = next(s for s in sites if s.method_name == "active")

        assert repr(active) == f"<FilterCallSite active line {active.location.line}>"


class TestRepositoryWritePairs:
    @pytest.mark.parametrize(
        "handler",
        [
            mixed.ExclusiveBranchesHandler,
            mixed.ExclusiveElifHandler,
            mixed.ExclusiveMatchCasesHandler,
            mixed.ConditionalExpressionHandler,
            mixed.EarlyReturnHandler,
            mixed.RaiseAfterMixHandler,
            mixed.ReraisedMixHandler,
            mixed.FinallyCallBeforeLaterWriteHandler,
            mixed.LoopReturnsHandler,
        ],
        ids=[
            "if-else",
            "if-elif",
            "match-cases",
            "conditional-expression",
            "early-return",
            "uncaught-raise",
            "handler-re-raises",
            "finally-keeps-return-separate",
            "loop-paths-return",
        ],
    )
    def test_separate_runs_have_no_pair(self, mixed_view, handler):
        assert _pair_element_names(mixed_view, handler) == set()

    @pytest.mark.parametrize(
        "handler",
        [
            mixed.WriteAfterBranchHandler,
            mixed.BranchAfterWriteHandler,
            mixed.LoopMixHandler,
            mixed.CaughtExceptionMixHandler,
            mixed.FinallyMixHandler,
            mixed.SequentialOppositeConditionsHandler,
            mixed.ExceptStarMixHandler,
            mixed.ParticipatingWritesHandler,
        ],
        ids=[
            "write-after-branch",
            "branch-after-write",
            "loop-iterations",
            "caught-exception",
            "finally-after-return",
            "opposite-conditions",
            "except-star-handlers",
            "only-participating-writes",
        ],
    )
    def test_one_normal_run_has_the_mixed_pair(self, mixed_view, handler):
        assert _pair_element_names(mixed_view, handler) == {
            frozenset({"Account", "Customer"})
        }

    @pytest.mark.parametrize(
        "method",
        [
            "boolean_operands",
            "while_else_writes",
            "return_from_finally",
            "with_writes",
            "comprehension_writes",
            "nested_comprehension_writes",
            "guarded_match_writes",
            "try_else_writes",
            "continue_pairs_across_iterations",
            "finally_preserves_break",
            "call_after_write",
            "assignment_writes",
            "dictionary_writes",
            "walrus_writes",
            "assert_without_message",
            "comparison_writes",
            "return_write",
        ],
    )
    def test_additional_shapes_have_a_mixed_pair(self, mixed_view, method):
        pairs = _pair_element_names(mixed_view, mixed.FlowCoverageHandler, method)

        assert frozenset({"Account", "Customer"}) in pairs

    @pytest.mark.parametrize(
        "method",
        [
            "break_skips_later_write",
            "raise_after_both",
            "dead_write",
            "lambda_write_is_skipped",
            "exceptionless_try",
            "annotation_write_is_skipped",
        ],
    )
    def test_additional_shapes_have_no_mixed_pair(self, mixed_view, method):
        assert (
            _pair_element_names(mixed_view, mixed.FlowCoverageHandler, method) == set()
        )

    def test_two_writes_on_one_line_map_by_column(self, mixed_view):
        pairs = mixed_view.repository_write_pairs(mixed.FlowCoverageHandler)[
            "same_line_writes"
        ]

        assert len(pairs) == 1
        first, second = pairs[0]
        assert first.location.line == second.location.line
        assert first.location.col < second.location.col
        assert {first.element_fqn, second.element_fqn} == {
            f"{mixed.Account.__module__}.Account",
            f"{mixed.Customer.__module__}.Customer",
        }

    def test_methods_without_writes_are_absent(self, mixed_view):
        pairs = mixed_view.repository_write_pairs(mixed.FlowCoverageHandler)

        assert pairs
        assert "on_opened" not in pairs

    def test_an_overdeep_expression_fails_open(self):
        first = ast.Call(func=ast.Name(id="add"), args=[], keywords=[])
        second = ast.Call(func=ast.Name(id="add"), args=[], keywords=[])
        expression = ast.Tuple(elts=[first, second], ctx=ast.Load())
        for _ in range(201):
            expression = ast.UnaryOp(op=ast.Not(), operand=expression)
        method = ast.FunctionDef(
            name="deep",
            args=ast.arguments(
                posonlyargs=[], args=[], kwonlyargs=[], kw_defaults=[], defaults=[]
            ),
            body=[ast.Expr(value=expression)],
            decorator_list=[],
        )

        assert find_write_pairs(method, {first: 0, second: 1}) == ()


class TestDataflowSurface:
    def test_method_flow_surfaces_dataflow_for_a_body(self, view):
        entry = view.element_class_entry(behavior.OrderRepository)
        node = entry.method("by_reference").node

        flow = view.method_flow(entry.module, node)

        assert isinstance(flow, MethodFlow)
        assert len(flow.statements()) > 0
        # The parameters of ``by_reference(self, reference)`` are bindings of the
        # dataflow layer, which the view passes through without reimplementing.
        assert "reference" in {param.name for param in flow.parameters}


class TestSharedProviderAndIndex:
    def test_the_view_is_cached_and_reuses_the_builders_provider_and_index(
        self, order_domain
    ):
        """A view that built its own provider would parse a module twice.

        The "one parse per run" contract holds only while the view shares the
        builder's provider and index.
        """
        builder = IRBuilder(order_domain)

        first = builder.view
        assert builder.view is first, "the view is built once and cached"
        assert first._provider is builder.source, "shares the builder's provider"
        assert first._index is builder.index, "shares the builder's index"

    def test_the_facts_and_dataflow_share_the_one_provider(self, order_domain):
        builder = IRBuilder(order_domain)
        view = builder.view

        assert view._facts._provider is builder.source
        assert view._dataflow._provider is builder.source
        assert view._facts._index is builder.index

    def test_a_standalone_view_builds_its_own_provider_and_index(self, order_domain):
        view = BehavioralView(order_domain)

        assert isinstance(view._provider, SourceProvider)
        assert isinstance(view._index, ElementIndex)
        assert view.filter_call_sites(behavior.OrderRepository) != ()


class TestFailOpen:
    def test_a_class_with_no_source_yields_empty_from_every_query(self, view):
        ghost = type("Ghost", (), {})

        assert view.element_class_entry(ghost) is None
        assert view.element_methods(ghost) == ()
        assert view.element_facts(ghost) == {}
        assert view.filter_call_sites(ghost) == ()
        assert view.repository_write_pairs(ghost) == {}


class TestInternalSurface:
    def test_the_view_is_not_re_exported_from_protean(self):
        assert "BehavioralView" not in getattr(protean, "__all__", [])
        assert not hasattr(protean, "BehavioralView")
        assert not hasattr(protean.ir, "BehavioralView")
