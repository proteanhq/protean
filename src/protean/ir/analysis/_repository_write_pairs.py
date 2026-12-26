"""Find the calls that one run of a method can make together, and their order.

A run is one path through the method body.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from protean.ir.analysis.symbols import NESTED_SCOPES, definition_expressions

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from protean.ir.analysis.element_index import FunctionNode

# The source provider already bounds what Python can parse. This second bound
# keeps hand-built or unusually deep trees from exhausting the interpreter stack.
_MAX_DEPTH = 200


class _AnalysisLimit(Exception):
    """Stop analyzing a body whose nesting exceeds the walk's bound."""


@dataclass(frozen=True, slots=True)
class _State:
    """Calls and ``(earlier, later)`` call pairs that may precede one program point."""

    calls: frozenset[int] = frozenset()
    pairs: frozenset[tuple[int, int]] = frozenset()


@dataclass(frozen=True, slots=True)
class _Flow:
    """The states with which a statement or expression can finish."""

    normal: _State | None = None
    returned: _State | None = None
    break_: _State | None = None
    continue_: _State | None = None
    exception: _State | None = None


def find_write_pairs(
    method: FunctionNode,
    writes_by_call: dict[ast.Call, int],
    suppressing_calls: frozenset[ast.Call] = frozenset(),
) -> tuple[tuple[int, int], ...]:
    """Return source-index pairs that can occur before a normal method exit.

    ``suppressing_calls`` holds the ``contextlib.suppress(...)`` calls of the method.
    """
    try:
        flow = _RunWalker(writes_by_call, suppressing_calls).walk(method)
    except (_AnalysisLimit, RecursionError):
        writes = sorted(set(writes_by_call.values()))
        return tuple(
            (first, second)
            for index, first in enumerate(writes)
            for second in writes[index + 1 :]
        )
    normal = _join_states(flow.normal, flow.returned)
    if normal is None:
        return ()
    # A loop makes two writes in both orders, and callers want each pair once.
    return tuple(sorted({(min(pair), max(pair)) for pair in normal.pairs}))


def find_calls_after(
    method: FunctionNode,
    first_calls: Sequence[ast.Call],
    later_calls: Sequence[ast.Call],
    suppressing_calls: frozenset[ast.Call] = frozenset(),
) -> tuple[ast.Call, ...]:
    """Return the ``later_calls`` that some run reaches after one of ``first_calls``.

    A run counts however it ends. It also counts when it never ends, as in a
    ``finally`` block that loops forever. The result keeps the order of
    ``later_calls``. It is empty when nesting exceeds the walk's bound or the
    interpreter stack. ``suppressing_calls`` holds the
    ``contextlib.suppress(...)`` calls of the method.
    """
    calls = (*first_calls, *later_calls)
    index_by_call = {call: index for index, call in enumerate(calls)}
    first_later = len(first_calls)
    walker = _RunWalker(
        index_by_call, suppressing_calls, earlier_calls=frozenset(range(first_later))
    )
    try:
        walker.walk(method)
    except (_AnalysisLimit, RecursionError):
        return ()
    reached = {later for _, later in walker.reached_pairs if later >= first_later}
    return tuple(calls[index] for index in sorted(reached))


class _RunWalker:
    """Perform a forward may-analysis of one method body.

    ``earlier_calls`` limits the calls that can come first in a pair. ``None``
    allows every call.
    """

    def __init__(
        self,
        index_by_call: dict[ast.Call, int],
        suppressing_calls: frozenset[ast.Call] = frozenset(),
        earlier_calls: frozenset[int] | None = None,
    ) -> None:
        self._index_by_call = index_by_call
        self._suppressing_calls = suppressing_calls
        self._earlier_calls = earlier_calls
        self._depth = 0
        #: Every pair a run makes, including a run that never leaves the method.
        self.reached_pairs: set[tuple[int, int]] = set()
        self._reached_calls: set[int] = set()
        #: Block summaries by the ``id`` of the statement list. The tree outlives
        #: the walk, so an ``id`` stays unique.
        self._summaries: dict[int, tuple[_Flow, _State]] = {}

    def walk(self, method: FunctionNode) -> _Flow:
        return self._walk_block(method.body, _State())

    def _enter(self) -> None:
        if self._depth >= _MAX_DEPTH:
            raise _AnalysisLimit
        self._depth += 1

    def _walk_block(self, statements: Sequence[ast.stmt], state: _State) -> _Flow:
        flow = _Flow(normal=state)
        for statement in statements:
            if flow.normal is None:
                break
            stepped = self._walk_statement(statement, flow.normal)
            flow = _Flow(
                normal=stepped.normal,
                returned=_join_states(flow.returned, stepped.returned),
                break_=_join_states(flow.break_, stepped.break_),
                continue_=_join_states(flow.continue_, stepped.continue_),
                exception=_join_states(flow.exception, stepped.exception),
            )
        return flow

    def _walk_statement(self, statement: ast.stmt, state: _State) -> _Flow:
        self._enter()
        try:
            return self._step_statement(statement, state)
        finally:
            self._depth -= 1

    def _step_statement(self, statement: ast.stmt, state: _State) -> _Flow:
        if isinstance(statement, ast.If):
            return self._walk_if(statement, state)
        if isinstance(statement, (ast.For, ast.AsyncFor, ast.While)):
            return self._walk_loop(statement, state)
        if isinstance(statement, (ast.Try, ast.TryStar)):
            return self._walk_try(statement, state)
        if isinstance(statement, ast.Match):
            return self._walk_match(statement, state)
        if isinstance(statement, (ast.With, ast.AsyncWith)):
            return self._walk_with(statement, state)
        if isinstance(statement, ast.Return):
            value = self._walk_expressions((statement.value,), state)
            return _Flow(returned=value.normal, exception=value.exception)
        if isinstance(statement, ast.Raise):
            raised = self._walk_expressions((statement.exc, statement.cause), state)
            return _Flow(exception=_join_states(raised.normal, raised.exception))
        if isinstance(statement, ast.Break):
            return _Flow(break_=state)
        if isinstance(statement, ast.Continue):
            return _Flow(continue_=state)
        if isinstance(statement, NESTED_SCOPES):
            return self._walk_definition(statement, state)
        return self._walk_simple_statement(statement, state)

    def _walk_definition(
        self,
        statement: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
        state: _State,
    ) -> _Flow:
        flow = self._walk_expressions(definition_expressions(statement), state)
        if isinstance(statement, ast.ClassDef):
            body = self._walk_block(statement.body, cast("_State", flow.normal))
            if statement.bases or statement.keywords:
                # A base class or a metaclass can raise while it creates the class.
                flow = _with_implicit_exception(flow)
            flow = _Flow(
                normal=body.normal,
                exception=_join_states(flow.exception, body.exception),
            )
        return _with_implicit_exception(flow) if statement.decorator_list else flow

    def _walk_simple_statement(self, statement: ast.stmt, state: _State) -> _Flow:
        if isinstance(statement, ast.Assign):
            return self._walk_expressions((statement.value, *statement.targets), state)
        if isinstance(statement, ast.AnnAssign):
            # Python does not evaluate annotations on local variables.
            return self._walk_expressions((statement.value, statement.target), state)
        if isinstance(statement, ast.AugAssign):
            return _with_implicit_exception(
                self._walk_expressions((statement.target, statement.value), state)
            )
        if isinstance(statement, ast.Delete):
            return self._walk_expressions(statement.targets, state)
        if isinstance(statement, ast.Assert):
            return self._walk_assert(statement, state)
        if isinstance(statement, ast.Expr):
            return self._walk_expressions((statement.value,), state)
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            return _Flow(normal=state, exception=state)
        expressions = (
            child
            for child in ast.iter_child_nodes(statement)
            if isinstance(child, ast.expr)
        )
        return self._walk_expressions(expressions, state)

    def _walk_assert(self, statement: ast.Assert, state: _State) -> _Flow:
        test = self._walk_expression(statement.test, state)
        exception = _join_states(test.exception, test.normal)
        if statement.msg is None:
            return _Flow(normal=test.normal, exception=exception)
        message = self._walk_expression(statement.msg, cast("_State", test.normal))
        return _Flow(
            normal=test.normal,
            exception=_join_states(exception, message.normal, message.exception),
        )

    def _walk_if(self, statement: ast.If, state: _State) -> _Flow:
        # Python nests each ``elif`` in the ``orelse`` of the one before. The loop
        # keeps a long chain at one level of the depth bound.
        result = _Flow()
        remaining = state
        while True:
            test = self._walk_expression(statement.test, remaining)
            remaining = cast("_State", test.normal)
            result = _merge_flows(
                result,
                _Flow(exception=_join_states(test.exception, remaining)),
                self._walk_block(statement.body, remaining),
            )
            match statement.orelse:
                case [ast.If() as statement]:
                    continue
                case orelse:
                    return _merge_flows(result, self._walk_block(orelse, remaining))

    def _walk_match(self, statement: ast.Match, state: _State) -> _Flow:
        subject = self._walk_expression(statement.subject, state)
        result = _Flow(exception=subject.exception)
        remaining = cast("_State", subject.normal)
        for case in statement.cases:
            if _compares_subject(case.pattern):
                # The comparison can raise.
                result = _merge_flows(result, _Flow(exception=remaining))
            guard = (
                self._walk_expression(case.guard, remaining)
                if case.guard is not None
                else _Flow(normal=remaining)
            )
            guard_exception = guard.exception
            if case.guard is not None:
                # A false guard reaches later cases with its calls already made.
                guard_exception = _join_states(guard.exception, guard.normal)
                remaining = cast("_State", _join_states(remaining, guard.normal))
            body = self._walk_block(case.body, cast("_State", guard.normal))
            result = _merge_flows(result, body, _Flow(exception=guard_exception))
            if case.guard is None and _matches_everything(case.pattern):
                return result
        return _merge_flows(result, _Flow(normal=remaining))

    def _walk_with(self, statement: ast.With | ast.AsyncWith, state: _State) -> _Flow:
        return self._walk_with_items(statement.items, statement.body, state)

    def _walk_with_items(
        self, items: list[ast.withitem], body: list[ast.stmt], state: _State
    ) -> _Flow:
        if not items:
            return self._walk_block(body, state)
        item, *inner_items = items
        context = self._walk_expression(item.context_expr, state)
        entered = cast("_State", context.normal)
        target = self._walk_expressions((item.optional_vars,), entered)
        inner = _merge_flows(
            self._walk_with_items(inner_items, body, cast("_State", target.normal)),
            _Flow(exception=target.exception),
        )
        entry = _Flow(exception=_join_states(context.exception, entered))
        if item.context_expr in self._suppressing_calls:
            # An exception that ``suppress`` stops continues after the block.
            return _merge_flows(entry, inner, _Flow(normal=inner.exception))
        # The context manager's exit can raise however the body finishes.
        exit_exception = _join_states(
            inner.normal, inner.returned, inner.break_, inner.continue_
        )
        return _merge_flows(entry, inner, _Flow(exception=exit_exception))

    def _walk_loop(
        self, statement: ast.For | ast.AsyncFor | ast.While, state: _State
    ) -> _Flow:
        head = state
        exceptions: _State | None = None
        if not isinstance(statement, ast.While):
            iterable = self._walk_expression(statement.iter, state)
            head = cast("_State", iterable.normal)
            exceptions = iterable.exception

        exhausted: _State | None = None
        breaks: _State | None = None
        returned: _State | None = None
        while True:
            body_entry = head
            if isinstance(statement, ast.While):
                if not _is_true_constant(statement.test):
                    test = self._walk_expression(statement.test, head)
                    exceptions = _join_states(exceptions, test.exception, test.normal)
                    body_entry = cast("_State", test.normal)
                    exhausted = _join_states(exhausted, body_entry)
            else:
                exhausted = _join_states(exhausted, head)
                exceptions = _join_states(exceptions, head)
                target = self._walk_expression(statement.target, head)
                body_entry = cast("_State", target.normal)
                exceptions = _join_states(exceptions, target.exception)

            body = self._walk_block(statement.body, body_entry)
            returned = _join_states(returned, body.returned)
            exceptions = _join_states(exceptions, body.exception)
            breaks = _join_states(breaks, body.break_)
            next_head = _join_states(body.normal, body.continue_)
            new_head = _join_states(head, next_head)
            if new_head == head:
                break
            head = cast("_State", new_head)

        after_else = (
            self._walk_block(statement.orelse, exhausted)
            if statement.orelse and exhausted is not None
            else _Flow(normal=exhausted)
        )
        return _Flow(
            normal=_join_states(after_else.normal, breaks),
            returned=_join_states(returned, after_else.returned),
            break_=after_else.break_,
            continue_=after_else.continue_,
            exception=_join_states(exceptions, after_else.exception),
        )

    def _walk_try(self, statement: ast.Try | ast.TryStar, state: _State) -> _Flow:
        body = self._walk_block(statement.body, state)
        after_else = (
            self._walk_block(statement.orelse, body.normal)
            if statement.orelse and body.normal is not None
            else _Flow(normal=body.normal)
        )
        result = _merge_flows(
            _Flow(
                returned=body.returned,
                break_=body.break_,
                continue_=body.continue_,
            ),
            after_else,
        )
        if isinstance(statement, ast.TryStar):
            handlers = self._walk_try_star_handlers(statement.handlers, body.exception)
        else:
            handlers = self._walk_handlers(statement.handlers, body.exception)
        result = _merge_flows(result, handlers)
        if statement.finalbody:
            return self._walk_finally(statement.finalbody, result)
        return result

    def _walk_handlers(
        self, handlers: list[ast.ExceptHandler], exception: _State | None
    ) -> _Flow:
        # Python evaluates handler types in order until one matches. A handler's
        # own exceptions bypass its siblings.
        unmatched = exception
        result = _Flow()
        for handler in handlers:
            typed = self._walk_expressions((handler.type,), unmatched)
            body = (
                self._walk_block(handler.body, typed.normal)
                if typed.normal is not None
                else _Flow()
            )
            result = _merge_flows(result, body, _Flow(exception=typed.exception))
            # A bare handler catches every exception that reaches it.
            unmatched = None if handler.type is None else typed.normal
        return _merge_flows(result, _Flow(exception=unmatched))

    def _walk_try_star_handlers(
        self, handlers: list[ast.ExceptHandler], exception: _State | None
    ) -> _Flow:
        # Later handlers also run after an earlier handler raises. Keep that
        # exceptional provenance separate from handlers that fell through.
        unmatched = exception
        handled_normal = None
        handled_exception = None
        exits = _Flow()
        for handler in handlers:
            # A handler that matches nothing still evaluates its type.
            typed_unmatched, typed_normal, typed_exception = (
                self._walk_expressions((handler.type,), source)
                for source in (unmatched, handled_normal, handled_exception)
            )
            unmatched = typed_unmatched.normal
            new_normal = typed_normal.normal
            new_exception = typed_exception.normal
            if new_exception is None and new_normal is None and unmatched is None:
                # No run reaches the handler, so its calls make no pairs.
                continue
            summary, block_calls = self._summarize_block(handler.body)
            for typed, was_exception in (
                (typed_unmatched, False),
                (typed_normal, False),
                (typed_exception, True),
            ):
                if typed.normal is None:
                    continue
                exits = _merge_flows(exits, _Flow(exception=typed.exception))
                body = self._replay_block(summary, block_calls, typed.normal)
                exits = _merge_flows(
                    exits,
                    _Flow(
                        returned=body.returned,
                        break_=body.break_,
                        continue_=body.continue_,
                    ),
                )
                if was_exception:
                    new_exception = _join_states(
                        new_exception, body.normal, body.exception
                    )
                else:
                    new_normal = _join_states(new_normal, body.normal)
                    new_exception = _join_states(new_exception, body.exception)
            handled_normal = new_normal
            handled_exception = new_exception
        return _merge_flows(
            exits,
            _Flow(
                normal=handled_normal,
                # The rest of a group can leave after a handler finishes.
                exception=_join_states(unmatched, handled_normal, handled_exception),
            ),
        )

    def _walk_finally(self, body: list[ast.stmt], incoming: _Flow) -> _Flow:
        if incoming == _Flow():
            # The ``try`` never finishes, so no run reaches the block.
            return incoming
        # Replay the summary for each exit kind to preserve their separation.
        summary, block_calls = self._summarize_block(body)
        result = _Flow()
        for kind in ("normal", "returned", "break_", "continue_", "exception"):
            state = getattr(incoming, kind)
            if state is None:
                continue
            final = self._replay_block(summary, block_calls, state)
            result = _merge_flows(result, _continue_exit(final, kind))
        return result

    def _walk_expressions(
        self, expressions: Iterable[ast.expr | None], state: _State | None
    ) -> _Flow:
        if state is None:
            return _Flow()
        current = state
        exception = None
        for expression in expressions:
            if expression is None:
                continue
            walked = self._walk_expression(expression, current)
            current = cast("_State", walked.normal)
            exception = _join_states(exception, walked.exception)
        return _Flow(normal=current, exception=exception)

    def _walk_expression(self, expression: ast.expr, state: _State) -> _Flow:
        self._enter()
        try:
            # A call chain and a long ``+`` nest in their first operand. The loop
            # keeps them at one level of the depth bound.
            outer: list[ast.expr] = []
            while (operand := _first_operand(expression)) is not None:
                outer.append(expression)
                expression = operand
            flow = self._step_expression(expression, state)
            while outer:
                flow = self._finish_expression(outer.pop(), flow)
            return flow
        finally:
            self._depth -= 1

    def _step_expression(self, expression: ast.expr, state: _State) -> _Flow:
        if isinstance(expression, ast.Constant) or (
            isinstance(expression, ast.Name) and isinstance(expression.ctx, ast.Store)
        ):
            return _Flow(normal=state)
        if isinstance(expression, ast.BoolOp):
            return self._walk_short_circuit(
                expression.values[0], expression.values[1:], state
            )
        if isinstance(expression, ast.Compare):
            return self._walk_short_circuit(
                expression.left, expression.comparators, state
            )
        if isinstance(expression, ast.IfExp):
            return self._walk_if_expression(expression, state)
        if isinstance(
            expression, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
        ):
            return self._walk_comprehension_level(expression, 0, state)
        if isinstance(expression, ast.Lambda):
            return self._walk_expressions(definition_expressions(expression), state)
        if isinstance(expression, ast.NamedExpr):
            return self._walk_expression(expression.value, state)
        if isinstance(expression, ast.Dict):
            items: list[ast.expr | None] = []
            for key, value in zip(expression.keys, expression.values, strict=True):
                items.extend((key, value))
            return _with_implicit_exception(self._walk_expressions(items, state))
        children = (
            child
            for child in ast.iter_child_nodes(expression)
            if isinstance(child, ast.expr)
        )
        return _with_implicit_exception(self._walk_expressions(children, state))

    def _finish_expression(self, expression: ast.expr, first: _Flow) -> _Flow:
        """Walk the rest of an expression whose first operand ended with ``first``."""
        rest = self._walk_expressions(_later_operands(expression), first.normal)
        flow = _Flow(
            normal=rest.normal,
            exception=_join_states(first.exception, rest.exception),
        )
        if isinstance(expression, ast.Call):
            flow = _Flow(
                normal=self._apply_call(cast("_State", flow.normal), expression),
                exception=flow.exception,
            )
        # A call counts once it is made, even when it raises and an enclosing
        # handler catches the exception.
        return _with_implicit_exception(flow)

    def _apply_call(self, state: _State, call: ast.Call) -> _State:
        later = self._index_by_call.get(call)
        if later is None:
            return state
        self._reached_calls.add(later)
        return self._extend_state(state, _State(calls=frozenset({later})))

    def _extend_state(self, state: _State, following: _State) -> _State:
        """Return ``state`` after the calls of ``following`` run."""
        earlier_calls = state.calls
        if self._earlier_calls is not None:
            earlier_calls &= self._earlier_calls
        pairs = {
            (earlier, later)
            for earlier in earlier_calls
            for later in following.calls
            if earlier != later
        }
        self.reached_pairs |= pairs
        return _State(
            state.calls | following.calls, state.pairs | following.pairs | pairs
        )

    def _summarize_block(self, body: list[ast.stmt]) -> tuple[_Flow, _State]:
        """Return the block's flow from an empty state and every call it reaches.

        Adds the block's own pairs to ``reached_pairs``, so call it only for a
        block that some run reaches.
        """
        summary = self._summaries.get(id(body))
        if summary is None:
            # The block's internal calls and pairs do not depend on its input, so
            # one walk serves every pass of an enclosing loop.
            reached_before = self._reached_calls
            self._reached_calls = set()
            flow = self._walk_block(body, _State())
            summary = (flow, _State(calls=frozenset(self._reached_calls)))
            self._reached_calls = reached_before
            self._summaries[id(body)] = summary
        self._reached_calls |= summary[1].calls
        return summary

    def _replay_block(
        self, summary: _Flow, block_calls: _State, initial: _State
    ) -> _Flow:
        """Return the flow of a summarized block that starts from ``initial``.

        Adds a pair to ``reached_pairs`` for each call in ``block_calls`` that
        follows a call in ``initial``, including on runs that never leave the block.
        """
        # ``summary`` leaves out the calls of a run that never leaves the block, so
        # their pairs come from ``block_calls``.
        self._extend_state(initial, block_calls)

        def replay(state: _State | None) -> _State | None:
            return None if state is None else self._extend_state(initial, state)

        return _Flow(
            normal=replay(summary.normal),
            returned=replay(summary.returned),
            break_=replay(summary.break_),
            continue_=replay(summary.continue_),
            exception=replay(summary.exception),
        )

    def _walk_short_circuit(
        self, first: ast.expr, rest: Sequence[ast.expr], state: _State
    ) -> _Flow:
        flow = self._walk_expression(first, state)
        current = cast("_State", flow.normal)
        finished = None
        exception = flow.exception
        for expression in rest:
            finished = _join_states(finished, current)
            walked = self._walk_expression(expression, current)
            current = cast("_State", walked.normal)
            exception = _join_states(exception, walked.exception)
        return _with_implicit_exception(
            _Flow(normal=_join_states(finished, current), exception=exception)
        )

    def _walk_if_expression(self, expression: ast.IfExp, state: _State) -> _Flow:
        test = self._walk_expression(expression.test, state)
        test_state = cast("_State", test.normal)
        body = self._walk_expression(expression.body, test_state)
        otherwise = self._walk_expression(expression.orelse, test_state)
        return _merge_flows(
            _Flow(exception=_join_states(test.exception, test.normal)),
            body,
            otherwise,
        )

    def _walk_comprehension_level(
        self,
        expression: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp,
        index: int,
        state: _State,
    ) -> _Flow:
        self._enter()
        try:
            return self._comprehension_level(expression, index, state)
        finally:
            self._depth -= 1

    def _comprehension_level(
        self,
        expression: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp,
        index: int,
        state: _State,
    ) -> _Flow:
        generator = expression.generators[index]
        iterable = self._walk_expression(generator.iter, state)
        head = cast("_State", iterable.normal)
        exhausted = None
        exception = iterable.exception
        while True:
            exhausted = _join_states(exhausted, head)
            taken, skipped, walked_exception = self._comprehension_iteration(
                expression, index, head
            )
            exception = _join_states(exception, walked_exception)
            new_head = _join_states(head, taken, skipped)
            if new_head == head:
                break
            head = cast("_State", new_head)
        return _Flow(normal=exhausted, exception=exception)

    def _comprehension_iteration(
        self,
        expression: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp,
        index: int,
        state: _State,
    ) -> tuple[_State | None, _State | None, _State | None]:
        generator = expression.generators[index]
        target = self._walk_expression(generator.target, state)
        current = cast("_State", target.normal)
        skipped: _State | None = None
        exception = _join_states(state, target.exception)
        for condition in generator.ifs:
            walked = self._walk_expression(condition, current)
            current = cast("_State", walked.normal)
            exception = _join_states(exception, walked.exception, walked.normal)
            skipped = _join_states(skipped, current)

        if index + 1 < len(expression.generators):
            body = self._walk_comprehension_level(expression, index + 1, current)
        else:
            elements = (
                (expression.key, expression.value)
                if isinstance(expression, ast.DictComp)
                else (expression.elt,)
            )
            body = self._walk_expressions(elements, current)
        return body.normal, skipped, _join_states(exception, body.exception)


def _first_operand(expression: ast.expr) -> ast.expr | None:
    """Return the operand that a call, attribute, subscript or binary operation runs first."""
    match expression:
        case ast.Call(func=operand):
            return operand
        case ast.Attribute(value=operand) | ast.Subscript(value=operand):
            return operand
        case ast.BinOp(left=operand):
            return operand
        case _:
            return None


def _later_operands(expression: ast.expr) -> tuple[ast.expr, ...]:
    """Return the operands that run after :func:`_first_operand`, in order."""
    match expression:
        case ast.Call(args=args, keywords=keywords):
            return (*args, *(keyword.value for keyword in keywords))
        case ast.Subscript(slice=index):
            return (index,)
        case ast.BinOp(right=right):
            return (right,)
        case _:
            return ()


def _is_true_constant(test: ast.expr) -> bool:
    return isinstance(test, ast.Constant) and bool(test.value)


def _matches_everything(pattern: ast.pattern) -> bool:
    """Return whether a pattern matches every subject, as ``_`` and a name do."""
    if isinstance(pattern, ast.MatchAs):
        return pattern.pattern is None or _matches_everything(pattern.pattern)
    if isinstance(pattern, ast.MatchOr):
        return any(_matches_everything(option) for option in pattern.patterns)
    return False


def _compares_subject(pattern: ast.pattern) -> bool:
    """Return whether a pattern does more than bind the subject to a name.

    ``Color.RED | _`` matches every subject, and still compares it first.
    """
    return any(
        isinstance(node, ast.pattern) and not isinstance(node, ast.MatchAs)
        for node in ast.walk(pattern)
    )


def _with_implicit_exception(flow: _Flow) -> _Flow:
    """Add the exception edge of an operation after its operands run."""
    return _Flow(
        normal=flow.normal,
        exception=_join_states(flow.exception, flow.normal),
    )


def _continue_exit(flow: _Flow, kind: str) -> _Flow:
    """Route a finally block's fall-through back to its incoming exit kind."""
    if kind == "normal":
        return flow
    return _Flow(
        returned=(
            _join_states(flow.returned, flow.normal)
            if kind == "returned"
            else flow.returned
        ),
        break_=(
            _join_states(flow.break_, flow.normal) if kind == "break_" else flow.break_
        ),
        continue_=(
            _join_states(flow.continue_, flow.normal)
            if kind == "continue_"
            else flow.continue_
        ),
        exception=(
            _join_states(flow.exception, flow.normal)
            if kind == "exception"
            else flow.exception
        ),
    )


def _merge_flows(*flows: _Flow) -> _Flow:
    return _Flow(
        normal=_join_states(*(flow.normal for flow in flows)),
        returned=_join_states(*(flow.returned for flow in flows)),
        break_=_join_states(*(flow.break_ for flow in flows)),
        continue_=_join_states(*(flow.continue_ for flow in flows)),
        exception=_join_states(*(flow.exception for flow in flows)),
    )


def _join_states(*states: _State | None) -> _State | None:
    present = [state for state in states if state is not None]
    if not present:
        return None
    return _State(
        calls=frozenset().union(*(state.calls for state in present)),
        pairs=frozenset().union(*(state.pairs for state in present)),
    )
