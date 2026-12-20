"""Find repository writes that one normal run of a method can make together."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from protean.ir.analysis.symbols import NESTED_SCOPES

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
    """Writes and unordered write pairs that may precede one program point."""

    writes: frozenset[int] = frozenset()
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
    method: FunctionNode, writes_by_call: dict[ast.Call, int]
) -> tuple[tuple[int, int], ...]:
    """Return source-index pairs that can occur before a normal method exit."""
    try:
        flow = _RunWalker(writes_by_call).walk(method)
    except (_AnalysisLimit, RecursionError):
        return ()
    normal = _join_states(flow.normal, flow.returned)
    return () if normal is None else tuple(sorted(normal.pairs))


class _RunWalker:
    """Perform a forward may-analysis of one method body."""

    def __init__(self, writes_by_call: dict[ast.Call, int]) -> None:
        self._writes_by_call = writes_by_call
        self._depth = 0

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
            return _Flow(normal=state)
        return self._walk_simple_statement(statement, state)

    def _walk_simple_statement(self, statement: ast.stmt, state: _State) -> _Flow:
        if isinstance(statement, ast.Assign):
            return self._walk_expressions((statement.value, *statement.targets), state)
        if isinstance(statement, ast.AnnAssign):
            # Python does not evaluate annotations on local variables.
            return self._walk_expressions((statement.value, statement.target), state)
        if isinstance(statement, ast.AugAssign):
            return self._walk_expressions((statement.target, statement.value), state)
        if isinstance(statement, ast.Delete):
            return self._walk_expressions(statement.targets, state)
        if isinstance(statement, ast.Assert):
            return self._walk_assert(statement, state)
        if isinstance(statement, ast.Expr):
            return self._walk_expressions((statement.value,), state)
        expressions = (
            child
            for child in ast.iter_child_nodes(statement)
            if isinstance(child, ast.expr)
        )
        return self._walk_expressions(expressions, state)

    def _walk_assert(self, statement: ast.Assert, state: _State) -> _Flow:
        test = self._walk_expression(statement.test, state)
        if statement.msg is None:
            return test
        message = self._walk_expression(statement.msg, cast("_State", test.normal))
        return _Flow(
            normal=_join_states(test.normal, message.normal),
            exception=_join_states(test.exception, message.exception),
        )

    def _walk_if(self, statement: ast.If, state: _State) -> _Flow:
        test = self._walk_expression(statement.test, state)
        result = _Flow(exception=test.exception)
        test_state = cast("_State", test.normal)
        taken = self._walk_block(statement.body, test_state)
        skipped = (
            self._walk_block(statement.orelse, test_state)
            if statement.orelse
            else _Flow(normal=test_state)
        )
        return _merge_flows(result, taken, skipped)

    def _walk_match(self, statement: ast.Match, state: _State) -> _Flow:
        subject = self._walk_expression(statement.subject, state)
        result = _Flow(normal=subject.normal, exception=subject.exception)
        subject_state = cast("_State", subject.normal)
        for case in statement.cases:
            guard = (
                self._walk_expression(case.guard, subject_state)
                if case.guard is not None
                else _Flow(normal=subject_state)
            )
            # A false guard skips the body. A true guard enters it.
            skipped = _Flow(normal=guard.normal) if case.guard is not None else _Flow()
            body = self._walk_block(case.body, cast("_State", guard.normal))
            result = _merge_flows(
                result, skipped, body, _Flow(exception=guard.exception)
            )
        return result

    def _walk_with(self, statement: ast.With | ast.AsyncWith, state: _State) -> _Flow:
        contexts = self._walk_expressions(
            (item.context_expr for item in statement.items), state
        )
        body = self._walk_block(statement.body, cast("_State", contexts.normal))
        return _merge_flows(body, _Flow(exception=contexts.exception))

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
                test = self._walk_expression(statement.test, head)
                exceptions = _join_states(exceptions, test.exception)
                body_entry = cast("_State", test.normal)
                exhausted = _join_states(exhausted, body_entry)
            else:
                exhausted = _join_states(exhausted, head)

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
            self._walk_block(statement.orelse, cast("_State", exhausted))
            if statement.orelse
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
        # An exception can match no handler. Handler exceptions bypass siblings.
        result = _merge_flows(result, handlers, _Flow(exception=body.exception))
        if statement.finalbody:
            return self._walk_finally(statement.finalbody, result)
        return result

    def _walk_handlers(
        self, handlers: list[ast.ExceptHandler], exception: _State | None
    ) -> _Flow:
        result = _Flow()
        for handler in handlers:
            typed = self._walk_expressions((handler.type,), exception)
            body = (
                self._walk_block(handler.body, typed.normal)
                if typed.normal is not None
                else _Flow()
            )
            result = _merge_flows(result, body, _Flow(exception=typed.exception))
        return result

    def _walk_try_star_handlers(
        self, handlers: list[ast.ExceptHandler], exception: _State | None
    ) -> _Flow:
        # ``unhandled`` has matched no handler yet. ``handled`` has run at least
        # one handler and can run later handlers too.
        unhandled = exception
        handled = None
        exits = _Flow()
        for handler in handlers:
            new_unhandled = unhandled
            new_handled = handled
            for source, was_handled in ((unhandled, False), (handled, True)):
                if source is None:
                    continue
                typed = self._walk_expressions((handler.type,), source)
                exits = _merge_flows(exits, _Flow(exception=typed.exception))
                if was_handled:
                    new_handled = _join_states(new_handled, typed.normal)
                else:
                    new_unhandled = _join_states(new_unhandled, typed.normal)
                body = (
                    self._walk_block(handler.body, typed.normal)
                    if typed.normal is not None
                    else _Flow()
                )
                exits = _merge_flows(exits, _without_normal(body))
                new_handled = _join_states(new_handled, body.normal)
            unhandled = new_unhandled
            handled = new_handled
        return _merge_flows(exits, _Flow(normal=handled, exception=unhandled))

    def _walk_finally(self, body: list[ast.stmt], incoming: _Flow) -> _Flow:
        result = _Flow()
        for kind in ("normal", "returned", "break_", "continue_", "exception"):
            state = getattr(incoming, kind)
            if state is None:
                continue
            final = self._walk_block(body, state)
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
            return self._step_expression(expression, state)
        finally:
            self._depth -= 1

    def _step_expression(self, expression: ast.expr, state: _State) -> _Flow:
        if isinstance(expression, ast.Call):
            return self._walk_call(expression, state)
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
            return _Flow(normal=state)
        if isinstance(expression, ast.NamedExpr):
            return self._walk_expression(expression.value, state)
        if isinstance(expression, ast.Dict):
            items: list[ast.expr | None] = []
            for key, value in zip(expression.keys, expression.values, strict=True):
                items.extend((key, value))
            return self._walk_expressions(items, state)
        children = (
            child
            for child in ast.iter_child_nodes(expression)
            if isinstance(child, ast.expr)
        )
        return self._walk_expressions(children, state)

    def _walk_call(self, call: ast.Call, state: _State) -> _Flow:
        flow = self._walk_expressions(
            (
                call.func,
                *call.args,
                *(keyword.value for keyword in call.keywords),
            ),
            state,
        )
        normal = self._apply_write(cast("_State", flow.normal), call)
        # A repository write counts once its ``add`` is called, even when that
        # call raises and an enclosing handler catches the exception.
        return _Flow(normal=normal, exception=_join_states(flow.exception, normal))

    def _apply_write(self, state: _State, call: ast.Call) -> _State:
        write = self._writes_by_call.get(call)
        if write is None:
            return state
        pairs = set(state.pairs)
        for earlier in state.writes:
            if earlier != write:
                pairs.add((min(earlier, write), max(earlier, write)))
        return _State(state.writes | {write}, frozenset(pairs))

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
        return _Flow(normal=_join_states(finished, current), exception=exception)

    def _walk_if_expression(self, expression: ast.IfExp, state: _State) -> _Flow:
        test = self._walk_expression(expression.test, state)
        test_state = cast("_State", test.normal)
        body = self._walk_expression(expression.body, test_state)
        otherwise = self._walk_expression(expression.orelse, test_state)
        return _merge_flows(_Flow(exception=test.exception), body, otherwise)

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
        current = state
        skipped: _State | None = None
        exception: _State | None = None
        for condition in generator.ifs:
            walked = self._walk_expression(condition, current)
            current = cast("_State", walked.normal)
            exception = _join_states(exception, walked.exception)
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


def _without_normal(flow: _Flow) -> _Flow:
    return _Flow(
        returned=flow.returned,
        break_=flow.break_,
        continue_=flow.continue_,
        exception=flow.exception,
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
        writes=frozenset().union(*(state.writes for state in present)),
        pairs=frozenset().union(*(state.pairs for state in present)),
    )
