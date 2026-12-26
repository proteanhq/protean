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
    ExternalCall,
    FilterCallSite,
    ReceiverRole,
    SourceProvider,
)
from protean.ir.analysis._repository_write_pairs import (
    _RunWalker,
    find_calls_after,
    find_write_pairs,
)
from protean.ir.analysis.dataflow import MethodFlow
from protean.ir.builder import IRBuilder
from tests.ir.support import behavioral_domain
from tests.ir.support import es_mixed_write_domain as mixed
from tests.ir.support import handler_io_domain as handler_io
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
        mixed.NonCallExceptionMixHandler,
        mixed.ExceptStarReraiseMixHandler,
        mixed.FailedMatchGuardMixHandler,
        mixed.AssertMessageDoesNotMixHandler,
        mixed.BareExceptHandler,
        mixed.AugmentedAssignmentMixHandler,
        mixed.HandlerTypeMixHandler,
        mixed.SuppressMixHandler,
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
            mixed.AssertMessageDoesNotMixHandler,
            mixed.BareExceptHandler,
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
            "assert-message-is-exception-only",
            "bare-except-stops-the-exception",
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
            mixed.NonCallExceptionMixHandler,
            mixed.ExceptStarReraiseMixHandler,
            mixed.FailedMatchGuardMixHandler,
            mixed.AugmentedAssignmentMixHandler,
            mixed.HandlerTypeMixHandler,
            mixed.SuppressMixHandler,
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
            "non-call-exception",
            "except-star-handler-reraises",
            "failed-match-guard",
            "augmented-assignment",
            "earlier-handler-type",
            "suppressed-exception",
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
            "match_can_skip_all_cases",
            "except_star_starts_with_try_write",
            "return_from_loop",
            "loop_body_exception",
            "with_context_exception",
            "if_test_exception",
            "handler_type_exception",
            "bare_handler_reraises",
            "named_handler_misses",
            "handler_type_raises_before_bare_handler",
            "else_raises_after_bare_handler",
            "base_exception_handler_misses",
            "bare_handler_writes",
            "augmented_assignment_exception",
            "nested_function_exception",
            "nested_class_exception",
            "lambda_default_exception",
            "match_pattern_exception",
            "with_exit_exception",
            "with_exit_exception_after_return",
            "augmented_attribute_exception",
            "augmented_subscript_exception",
            "bare_handler_after_type_write",
            "except_star_type_write",
            "guarded_wildcard_falls_through",
            "endless_loop_breaks",
            "function_default_exception",
            "function_decorator_exception",
            "value_or_wildcard_pattern_exception",
            "function_default_write",
            "lambda_default_write",
            "class_keyword_write",
            "class_base_exception",
            "class_decorator_exception",
            "suppress_through_module",
            "suppress_stops_inner_exit",
            "suppress_imported_in_method",
            "except_star_leaves_rest_of_group",
            "for_target_write",
            "with_target_write",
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
            "sibling_handlers_stay_exclusive",
            "exception_through_finally",
            "break_through_finally",
            "except_star_reraise_escapes",
            "bare_handler_with_finally",
            "bare_handler_with_else",
            "augmented_assignment_in_exclusive_branch",
            "exclusive_handler_bodies",
            "handler_type_after_match",
            "wildcard_case_returns",
            "capture_case_returns",
            "endless_loop_raises",
            "endless_loop_skips_else",
            "wildcard_pattern_cannot_raise",
            "plain_function_cannot_raise",
            "literal_default_cannot_raise",
            "lambda_body_write",
            "plain_class_cannot_raise",
            "annotation_write",
            "suppress_inside_other_manager",
            "other_manager_lets_exception_out",
            "shadowed_suppress",
            "suppress_of_nothing",
            "endless_loop_test_cannot_raise",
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

    def test_an_overdeep_expression_falls_back_to_all_pairs(self):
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

        assert find_write_pairs(method, {first: 0, second: 1}) == ((0, 1),)

    def test_an_add_counts_when_it_raises(self):
        method = ast.parse(
            "def handle():\n"
            "    try:\n"
            "        add(customer)\n"
            "    except SomeError:\n"
            "        add(account)\n"
        ).body[0]
        calls = sorted(
            (
                node
                for node in ast.walk(method)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "add"
            ),
            key=lambda node: node.lineno,
        )
        assert len(calls) == 2

        assert find_write_pairs(method, {calls[0]: 0, calls[1]: 1}) == ((0, 1),)

    def test_an_import_can_raise_after_an_earlier_write(self):
        method = ast.parse(
            "def handle():\n"
            "    add(customer)\n"
            "    try:\n"
            "        import missing\n"
            "    except SomeError:\n"
            "        add(account)\n"
        ).body[0]
        calls = sorted(
            (
                node
                for node in ast.walk(method)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "add"
            ),
            key=lambda node: node.lineno,
        )
        assert len(calls) == 2

        assert find_write_pairs(method, {calls[0]: 0, calls[1]: 1}) == ((0, 1),)

    def test_a_comparison_can_raise_after_an_earlier_write(self):
        method = ast.parse(
            "def handle():\n"
            "    add(customer)\n"
            "    try:\n"
            '        1 < "a"\n'
            "    except TypeError:\n"
            "        add(account)\n"
        ).body[0]
        calls = sorted(
            (
                node
                for node in ast.walk(method)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "add"
            ),
            key=lambda node: node.lineno,
        )
        assert len(calls) == 2

        assert find_write_pairs(method, {calls[0]: 0, calls[1]: 1}) == ((0, 1),)

    @pytest.mark.parametrize(
        ("statement", "expected"),
        [("del cache", ((0, 1),)), ("cache = 1", ())],
        ids=["deleted-name", "assigned-name"],
    )
    def test_a_deleted_name_can_raise_and_an_assigned_name_cannot(
        self, statement, expected
    ):
        method = ast.parse(
            "def handle():\n"
            "    add(customer)\n"
            "    try:\n"
            f"        {statement}\n"
            "    except UnboundLocalError:\n"
            "        add(account)\n"
        ).body[0]
        first = method.body[0].value
        second = method.body[1].handlers[0].body[0].value

        assert find_write_pairs(method, {first: 0, second: 1}) == expected

    def test_the_run_continues_after_a_deleted_name(self):
        method = ast.parse(
            "def handle():\n    add(customer)\n    del cache\n    add(account)\n"
        ).body[0]
        first, second = method.body[0].value, method.body[2].value

        assert find_write_pairs(method, {first: 0, second: 1}) == ((0, 1),)

    def test_nested_finally_blocks_reuse_the_block_summary(self):
        depth = 12
        body = "add(customer)"
        for _ in range(depth):
            indented = "\n    ".join(body.splitlines())
            body = f"try:\n    flag.strip()\nfinally:\n    {indented}"
        indented = "\n    ".join(body.splitlines())
        method = ast.parse(f"def handle():\n    add(account)\n    {indented}\n").body[0]
        calls = sorted(
            (
                node
                for node in ast.walk(method)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "add"
            ),
            key=lambda node: node.lineno,
        )
        assert len(calls) == 2

        class CountingWalker(_RunWalker):
            def _walk_block(self, statements, state):
                self.block_count += 1
                return super()._walk_block(statements, state)

        walker = CountingWalker({calls[0]: 0, calls[1]: 1})
        walker.block_count = 0
        flow = walker.walk(method)

        assert flow.normal is not None
        assert flow.normal.pairs == frozenset({(0, 1)})
        # A visit count checks the cost bound without a timing assertion.
        assert walker.block_count <= 2 * depth + 1

    @pytest.mark.parametrize(
        ("level", "walks_per_level", "walks_outside"),
        [
            (
                (
                    "try:\n    flag.strip()\n"
                    "except* ValueError:\n    pass\n"
                    "except* TypeError:\n    {body}"
                ),
                3,
                1,
            ),
            (
                (
                    "while flag:\n    try:\n        flag.strip()\n"
                    "    except* ValueError:\n        {body}"
                ),
                5,
                3,
            ),
            (
                (
                    "for item in items:\n    try:\n        flag.strip()\n"
                    "    except* ValueError:\n        pass\n"
                    "    except* TypeError:\n        {body}"
                ),
                6,
                3,
            ),
            (
                (
                    "while flag:\n    try:\n        flag.strip()\n"
                    "    finally:\n        {body}"
                ),
                5,
                3,
            ),
        ],
        ids=["except-star", "while-except-star", "for-except-star", "while-finally"],
    )
    def test_nested_blocks_reuse_the_block_summary(
        self, level, walks_per_level, walks_outside
    ):
        depth = 12
        body = "add(account)\nadd(order)"
        for _ in range(depth):
            [body_line] = [line for line in level.splitlines() if "{body}" in line]
            indent = body_line.removesuffix("{body}")
            body = level.format(body=f"\n{indent}".join(body.splitlines()))
        indented = "\n    ".join(body.splitlines())
        source = f"def handle():\n    add(customer)\n    {indented}\n"
        method = ast.parse(source).body[0]
        calls = sorted(
            (
                node
                for node in ast.walk(method)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "add"
            ),
            key=lambda node: node.lineno,
        )
        assert len(calls) == 3

        class CountingWalker(_RunWalker):
            def _walk_block(self, statements, state):
                self.block_count += 1
                return super()._walk_block(statements, state)

        walker = CountingWalker({call: index for index, call in enumerate(calls)})
        walker.block_count = 0
        flow = walker.walk(method)

        assert flow.normal is not None
        assert {(0, 1), (0, 2), (1, 2)} <= flow.normal.pairs
        # A visit count checks the cost bound without a timing assertion.
        assert walker.block_count <= walks_per_level * depth + walks_outside

    def test_two_except_star_handlers_can_both_run(self):
        method = ast.parse(
            "def handle():\n"
            "    try:\n"
            "        flag.strip()\n"
            "    except* ValueError:\n"
            "        add(customer)\n"
            "    except* TypeError:\n"
            "        add(account)\n"
        ).body[0]
        first, second = (handler.body[0].value for handler in method.body[0].handlers)

        assert find_write_pairs(method, {first: 0, second: 1}) == ((0, 1),)

    def test_a_loop_reports_a_pair_once_in_source_order(self):
        method = ast.parse(
            "def handle():\n"
            "    for item in items:\n"
            "        add(customer)\n"
            "        add(account)\n"
        ).body[0]
        first, second = (statement.value for statement in method.body[0].body)

        assert find_write_pairs(method, {first: 0, second: 1}) == ((0, 1),)


class TestExternalCallsAfterPersist:
    def test_only_the_calls_after_a_persist_are_returned(self, view):
        cls = handler_io.CallsOutBeforeAndAfterPersisting
        entry = view.element_class_entry(cls)
        after = entry.method("on_placed").node.body[2]

        calls = view.external_calls_after_persist(cls)

        assert list(calls) == ["on_placed"]
        [call] = calls["on_placed"]
        assert isinstance(call, ExternalCall)
        assert (call.method_name, call.callee_fqn) == ("on_placed", "httpx.post")
        assert call.location.line == after.lineno
        assert call.location.path == handler_io.__file__
        assert repr(call) == "<ExternalCall on_placed httpx.post>"

    @pytest.mark.parametrize(
        "cls",
        [
            handler_io.OnlyPersists,
            handler_io.OnlyCallsOut,
            handler_io.CallsOutBeforePersisting,
        ],
        ids=lambda cls: cls.__name__,
    )
    def test_a_method_with_no_call_after_a_persist_is_absent(self, view, cls):
        assert len(view.element_methods(cls)) == 1

        assert view.external_calls_after_persist(cls) == {}

    def test_calls_keep_the_order_they_are_given_in(self):
        method = ast.parse(
            "def handle():\n    persist()\n    send(1)\n    send(2)\n"
        ).body[0]
        persist, first, second = (statement.value for statement in method.body)

        assert find_calls_after(method, [persist], [first, second]) == (first, second)

    @pytest.mark.parametrize(
        "last_clause",
        ["except:\n            pass", "finally:\n            continue"],
        ids=["bare-except", "finally-continue"],
    )
    def test_a_loop_that_never_ends_still_reaches_its_calls(self, last_clause):
        method = ast.parse(
            "def handle():\n"
            "    while True:\n"
            "        try:\n"
            "            persist()\n"
            "            send()\n"
            f"        {last_clause}\n"
        ).body[0]
        persist, send = (statement.value for statement in method.body[0].body[0].body)

        assert find_calls_after(method, [persist], [send]) == (send,)

    def test_a_finally_block_that_never_ends_still_reaches_its_calls(self):
        method = ast.parse(
            "def handle():\n"
            "    try:\n"
            "        persist()\n"
            "    finally:\n"
            "        try:\n"
            "            send()\n"
            "        except:\n"
            "            pass\n"
            "        while True:\n"
            "            pass\n"
        ).body[0]
        statement = method.body[0]
        persist = statement.body[0].value
        send = statement.finalbody[0].body[0].value

        assert find_calls_after(method, [persist], [send]) == (send,)
        assert find_calls_after(method, [send], [persist]) == ()

    def test_nested_finally_blocks_that_never_end_still_reach_their_calls(self):
        method = ast.parse(
            "def handle():\n"
            "    try:\n"
            "        persist()\n"
            "    finally:\n"
            "        try:\n"
            "            send(1)\n"
            "        finally:\n"
            "            while True:\n"
            "                try:\n"
            "                    send(2)\n"
            "                except:\n"
            "                    pass\n"
        ).body[0]
        outer = method.body[0]
        inner = outer.finalbody[0]
        persist, first = outer.body[0].value, inner.body[0].value
        second = inner.finalbody[0].body[0].body[0].value

        assert find_calls_after(method, [persist], [first, second]) == (first, second)

    def test_a_finally_block_after_an_endless_loop_is_never_reached(self):
        method = ast.parse(
            "def handle():\n"
            "    try:\n"
            "        while True:\n"
            "            pass\n"
            "    finally:\n"
            "        persist()\n"
            "        send()\n"
        ).body[0]
        persist, send = (statement.value for statement in method.body[0].finalbody)

        assert find_calls_after(method, [persist], [send]) == ()

    def test_an_except_star_handler_that_never_ends_still_reaches_its_calls(self):
        method = ast.parse(
            "def handle():\n"
            "    try:\n"
            "        flag.strip()\n"
            "    except* ValueError:\n"
            "        persist()\n"
            "    except* TypeError:\n"
            "        while True:\n"
            "            try:\n"
            "                send()\n"
            "            except:\n"
            "                pass\n"
        ).body[0]
        first, second = method.body[0].handlers
        persist = first.body[0].value
        send = second.body[0].body[0].body[0].value

        assert find_calls_after(method, [persist], [send]) == (send,)
        assert find_calls_after(method, [send], [persist]) == ()

    def test_an_except_star_handler_after_an_endless_loop_is_never_reached(self):
        method = ast.parse(
            "def handle():\n"
            "    try:\n"
            "        while True:\n"
            "            pass\n"
            "    except* ValueError:\n"
            "        persist()\n"
            "        send()\n"
        ).body[0]
        persist, send = (
            statement.value for statement in method.body[0].handlers[0].body
        )

        assert find_calls_after(method, [persist], [send]) == ()

    @pytest.mark.parametrize("clause", ["except* ValueError", "finally"])
    def test_a_block_with_no_calls_does_not_repeat_the_calls_before_it(self, clause):
        method = ast.parse(
            "def handle():\n"
            "    send()\n"
            "    persist()\n"
            "    try:\n"
            "        flag.strip()\n"
            f"    {clause}:\n"
            "        pass\n"
        ).body[0]
        send, persist = (statement.value for statement in method.body[:2])

        assert find_calls_after(method, [persist], [send]) == ()
        assert find_calls_after(method, [send], [persist]) == (persist,)

    def test_a_generator_expression_runs_where_it_appears(self):
        """The walk does not follow the generator to the statement that iterates it."""
        method = ast.parse(
            "def handle():\n"
            "    requests = (send(item) for item in items)\n"
            "    persist()\n"
            "    list(requests)\n"
        ).body[0]
        send = method.body[0].value.elt
        persist = method.body[1].value

        assert find_calls_after(method, [persist], [send]) == ()
        assert find_calls_after(method, [send], [persist]) == (persist,)

    def test_an_exhausted_interpreter_stack_returns_no_calls(self, monkeypatch):
        def exhaust_the_stack(walker, method):
            raise RecursionError

        method = ast.parse("def handle():\n    persist()\n    send()\n").body[0]
        persist, send = (statement.value for statement in method.body)
        assert find_calls_after(method, [persist], [send]) == (send,)

        monkeypatch.setattr(_RunWalker, "walk", exhaust_the_stack)

        assert find_calls_after(method, [persist], [send]) == ()

    def test_only_a_first_call_starts_a_pair(self):
        """Pairs of two later calls would grow with the square of their number."""
        method = ast.parse(
            "def handle():\n    send(1)\n    persist()\n    send(2)\n"
        ).body[0]
        before, persist, after = (statement.value for statement in method.body)
        walker = _RunWalker(
            {persist: 0, before: 1, after: 2}, earlier_calls=frozenset({0})
        )

        walker.walk(method)

        assert walker.reached_pairs == {(0, 2)}

    def test_an_overdeep_expression_returns_no_calls(self):
        """The walk stops at its bound, and a guess could report a call before the persist."""
        shallow = ast.parse("def handle():\n    persist()\n    send()\n").body[0]
        persist, send = (statement.value for statement in shallow.body)
        assert find_calls_after(shallow, [persist], [send]) == (send,)

        for _ in range(201):
            shallow.body[1].value = ast.UnaryOp(
                op=ast.Not(), operand=shallow.body[1].value
            )

        assert find_calls_after(shallow, [persist], [send]) == ()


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
        assert view.external_calls_after_persist(ghost) == {}


class TestInternalSurface:
    def test_the_view_is_not_re_exported_from_protean(self):
        assert "BehavioralView" not in getattr(protean, "__all__", [])
        assert not hasattr(protean, "BehavioralView")
        assert not hasattr(protean.ir, "BehavioralView")
