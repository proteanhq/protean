"""Analyze the dataflow inside a single method body.

:class:`DataflowAnalyzer` reads one method body through the parsed trees of
:class:`~protean.ir.analysis.source_provider.SourceProvider`, the class index of
:class:`~protean.ir.analysis.element_index.ElementIndex` and the name resolver
:class:`~protean.ir.analysis.symbols.SymbolResolver`. It answers three
questions, and a ``protean check`` rule uses the answers to link facts across
statements:

- Statement order. Every statement in the body has an index in document order.
  A rule can then ask whether a use comes after an assignment.
- Def-use inside the method. For a load of a local name, the analyzer returns
  the assignments in the same body that could have bound the name at that point.
  These are the reaching definitions.
- Block coverage. For a statement, the analyzer returns the enclosing ``with``
  context managers and the enclosing ``for`` and ``while`` loops, outermost
  first. The shared resolver resolves each context manager to an FQN.

Nothing here is re-exported from ``protean`` or ``protean.ir``.

As in the resolver, each answer has a single "unknown" value: an empty reaching
tuple, an ``fqn`` of ``None`` on a context, or a missing order. A load that
cannot be tied to a definition gets the empty tuple. The analyzer never binds it
to a plausible wrong definition. A wrong definition causes a false positive
downstream, and a miss causes none.

The reaching-definition analysis is a may analysis. It reports a definition when
the definition could reach the use on some path. A name assigned in both arms of
an ``if`` therefore resolves to both assignments. Straight-line code resolves to
exactly one, the last write in source order. The analysis over-approximates on
purpose. An extra candidate is safe, and a dropped true assignment would later
hide a lost write.

- The analyzer walks each loop body twice, so it finds a use fed by an
  assignment in a prior iteration.
- It merges a loop's ``break`` states into the loop's exit. A definition on the
  break path then survives an ``else``.
- A ``try`` handler and a ``finally`` block see the union of the entry state and
  every intermediate state of the body. An exception can propagate from any
  point in the body.
- ``del`` unbinds its name. So do the binding forms the analysis cannot value:
  an ``except ... as`` name, a ``match`` capture and an import inside the body.
  A use of the name then resolves to the empty tuple and never to a stale
  earlier definition.

These forms bind a local name: ``ast.Assign``, ``ast.AnnAssign`` with a value,
``ast.AugAssign`` (a use and a def of its target), ``for`` and ``with ... as``
targets, and walrus (``:=``) targets. Tuple, list and starred unpacking in a
target binds each name in it. An attribute or subscript target (``self.x = ...``,
``a[i] = ...``) binds no local name. It is an attribute write, and a later layer
records attribute writes. Each parameter is a binding visible from the top of
the body. A parameter definition stands for it, distinct from an unresolved
name.

The analysis never descends into a nested ``def``, ``async def``, ``lambda``,
comprehension or ``class``. Each of these is a separate scope with its own names.
A walrus inside a comprehension stays out of the outer body's def-use. The outer
body's names do not resolve inside a nested scope. A comprehension's outermost
iterable is the exception. Python evaluates it in the enclosing scope, so its
names resolve as any other load in the body does. The analysis covers ``async
def`` bodies, ``async with`` and ``async for``. Protean handlers are often
``async``, and a walk that matches only the sync nodes would return empty answers
for them. Some uses are written in a nested scope's header and evaluated in this
scope: a decorator or default argument on a nested ``def``, a default argument
on a ``lambda``, and a base class. Each such use is a conservative miss and
resolves to the empty tuple.

- A body that cannot be analyzed yields an empty :class:`MethodFlow` and never
  an exception. A body is unparseable here only through a bug. An interpreter
  limit gives the same empty result. A diagnostics pass must not stop on one
  method.
- Result objects wrap nodes that the provider's cached trees own. Rules must not
  mutate them.
- Reaching tuples and coverage tuples are in a stable order (document order,
  then position). Two runs over the same source agree.
- One analyzer serves one build and shares that build's provider and resolver.
  Give each thread its own analyzer, as with the other layers.
"""

from __future__ import annotations

import ast
import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, override

from protean.ir.analysis.source_provider import SourceProvider
from protean.ir.analysis.symbols import COMPREHENSIONS, SymbolResolver

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from protean.domain import Domain

logger = logging.getLogger(__name__)

#: A method node, sync or async. Protean handlers are often ``async def``, and a
#: walk that matches only ``ast.FunctionDef`` returns empty answers for them.
FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef

#: A loop that can enclose a statement in its coverage.
LoopNode = ast.For | ast.AsyncFor | ast.While

#: Map from each name to the definitions that may reach the current point. The
#: values are frozensets, so a merge is a union and a copy can be shallow.
_State = dict[str, "frozenset[Definition]"]


class DefKind(StrEnum):
    """How a definition binds its name.

    A rule that inspects a reaching definition often needs the shape of the
    binding. A plain assignment has a right-hand side to inspect, and a parameter
    has none. The analyzer therefore reports the kind with the node.
    """

    ASSIGN = "ASSIGN"
    ANN_ASSIGN = "ANN_ASSIGN"
    AUG_ASSIGN = "AUG_ASSIGN"
    FOR_TARGET = "FOR_TARGET"
    WITH_TARGET = "WITH_TARGET"
    WALRUS = "WALRUS"
    PARAMETER = "PARAMETER"


@dataclass(frozen=True, slots=True)
class Definition:
    """One binding of a local name within a method body."""

    name: str
    kind: DefKind
    #: The binding statement, or the ``ast.arg`` for a parameter. It is a node of
    #: the provider's cached tree, so do not mutate it.
    node: ast.AST
    #: The ``ast.Name`` in Store context that the name was bound at, or ``None``
    #: for a parameter.
    target: ast.expr | None
    #: Right-hand side the name was bound to, when the source shows one
    #: expression: an ``Assign``, ``AnnAssign`` or ``AugAssign`` value, a
    #: ``with`` context expression, or a walrus value. ``None`` for a parameter,
    #: a ``for`` target and an unpacking target, where no single value belongs to
    #: one name. A receiver-role rule reads this field. For example,
    #: ``repo = current_domain.repository_for(Order)`` binds ``repo`` with
    #: ``value`` set to the ``repository_for(...)`` call.
    value: ast.expr | None
    #: Document-order index of the binding statement. A parameter has ``-1``,
    #: because it is bound before the first statement of the body.
    order: int

    @override
    def __repr__(self) -> str:
        return f"<Definition {self.name} {self.kind} order {self.order}>"


@dataclass(frozen=True, slots=True)
class WithContext:
    """One ``with`` context manager enclosing a statement."""

    #: FQN of the context expression from the shared resolver, or ``None`` when
    #: it does not resolve to exactly one name. For a call such as
    #: ``with UnitOfWork():`` the resolver resolves the callee, so it recognizes
    #: both import spellings of ``UnitOfWork``.
    fqn: str | None
    #: The context expression (``item.context_expr``). It is a node of the cached
    #: tree, so do not mutate it.
    node: ast.expr

    @override
    def __repr__(self) -> str:
        return f"<WithContext {self.fqn}>"


@dataclass(frozen=True, slots=True)
class BlockCoverage:
    """The ``with`` and loop blocks that enclose one statement."""

    #: Enclosing ``with`` items, outermost first. A single ``with a, b:`` yields
    #: two, in written order.
    contexts: tuple[WithContext, ...]
    #: Enclosing ``for`` and ``while`` loops, outermost first. The length is the
    #: loop-nesting depth of the statement.
    loops: tuple[LoopNode, ...]


@dataclass(frozen=True, slots=True)
class MethodFlow:
    """Dataflow facts of one analyzed method body.

    Each lookup returns the single "unknown" value for its kind: ``None`` for an
    absent order, the empty reaching tuple for an unrecorded load, and empty
    coverage for an unindexed statement. No lookup raises.
    """

    module: str
    node: FunctionNode
    #: Parameters of the body in declaration order, as parameter definitions. A
    #: use of a parameter resolves to one of these, distinct from the empty tuple
    #: of an unbound name.
    parameters: tuple[Definition, ...]
    _order: dict[int, int]
    _reaching: dict[int, tuple[Definition, ...]]
    _coverage: dict[int, BlockCoverage]
    _statements: tuple[ast.stmt, ...]

    def statements(self) -> tuple[ast.stmt, ...]:
        """Return every statement of the body in document order.

        The tuple holds the statements at every nesting depth of this body.
        Statements inside a nested ``def``, ``class`` or ``lambda`` belong to that
        scope and are absent.
        """
        return self._statements

    def order_of(self, stmt: ast.stmt) -> int | None:
        """Return the document-order index of ``stmt``, or ``None`` outside the body.

        A smaller index means the statement is written earlier. A statement in a
        nested scope of this body also returns ``None``.
        """
        return self._order.get(id(stmt))

    def reaching(self, use: ast.expr) -> tuple[Definition, ...]:
        """Return the definitions that may reach the local-name load ``use``.

        ``use`` is an ``ast.Name`` in Load context inside the body. The result
        holds every definition that could have bound the name on some path to
        this point, in document order. It is empty when the name is free (never
        bound in the body and not a parameter). It is also empty when ``use`` is
        not a recorded load of this body, or when only a walrus in the same
        expression binds the name and ``use`` may run without it.
        """
        return self._reaching.get(id(use), ())

    def coverage(self, stmt: ast.stmt) -> BlockCoverage:
        """Return the ``with`` and loop blocks enclosing ``stmt``.

        The coverage is empty for a statement at the top level of the body and for
        a statement outside the body.
        """
        return self._coverage.get(id(stmt), _EMPTY_COVERAGE)

    def covered_by(self, stmt: ast.stmt, fqns: Iterable[str]) -> bool:
        """Return whether ``stmt`` is inside a ``with`` whose context is in ``fqns``.

        The caller names the context managers it accepts, such as the
        ``UnitOfWork`` FQNs. The analyzer then needs no knowledge of them. A
        context that resolved to ``None`` matches nothing.
        """
        accepted = frozenset(fqns)
        return any(
            context.fqn is not None and context.fqn in accepted
            for context in self.coverage(stmt).contexts
        )


#: Returned for every statement with no enclosing block.
_EMPTY_COVERAGE = BlockCoverage((), ())


class DataflowAnalyzer:
    """Answer def-use, order and block-coverage questions about a method body.

    The analyzer analyzes each body once, on the first :meth:`analyze` call for
    that node. It keeps the result for its own lifetime.

    Args:
        domain: Domain whose sources the analyzer reads.
        provider: Source provider shared with the
            :class:`~protean.ir.builder.IRBuilder`, so a module a rule already
            read is not parsed again. Defaults to a new provider for ``domain``.
        symbols: Symbol resolver shared with the ``IRBuilder``, so the resolver
            builds each module's symbol table once. Defaults to a new resolver
            over ``provider``.
    """

    def __init__(
        self,
        domain: Domain,
        provider: SourceProvider | None = None,
        symbols: SymbolResolver | None = None,
    ) -> None:
        self._domain = domain
        self._provider = provider if provider is not None else SourceProvider(domain)
        self._symbols = (
            symbols if symbols is not None else SymbolResolver(domain, self._provider)
        )
        # Keyed by ``(module, id(node))``. A node belongs to one module, and the
        # element index can still name one file under two module names. The
        # module is in the key, so an analysis under the second name misses the
        # cache entry of the first.
        self._cache: dict[tuple[str, int], MethodFlow] = {}

    def analyze(self, module: str, node: FunctionNode) -> MethodFlow:
        """Return the dataflow facts of ``node``'s body, built once and cached.

        ``module`` is the module name the shared resolver uses for the body.
        That module's symbol table resolves the body's ``with`` context managers.
        A body that cannot be analyzed yields an empty :class:`MethodFlow`. No
        input makes this method raise.
        """
        key = (module, id(node))
        cached = self._cache.get(key)
        if cached is None:
            cached = self._build(module, node)
            self._cache[key] = cached
        return cached

    def _build(self, module: str, node: FunctionNode) -> MethodFlow:
        try:
            return _FlowBuilder(self._symbols).build(module, node)
        # One body that cannot be analyzed must not stop a diagnostics pass. An
        # interpreter limit such as deep nesting counts as a body that cannot be
        # analyzed.
        except Exception as exc:  # noqa: BLE001 - logged; the body counts as unanalyzable
            logger.debug("Cannot analyze a body in module %s: %r", module, exc)
            return MethodFlow(module, node, (), {}, {}, {}, ())


class _FlowBuilder:
    """Analyze one body for :meth:`DataflowAnalyzer.analyze`.

    Each body gets a new builder, so its scratch maps never cross bodies. The
    analyzer holds no per-build state. A re-entrant or concurrent call therefore
    cannot corrupt a build in progress.
    """

    def __init__(self, symbols: SymbolResolver) -> None:
        self._symbols = symbols
        self._module = ""
        self._order: dict[int, int] = {}
        self._reaching: dict[int, tuple[Definition, ...]] = {}
        self._coverage: dict[int, BlockCoverage] = {}
        self._statements: list[ast.stmt] = []
        #: One frame of break states per enclosing loop. A ``break`` records the
        #: current state on the top frame. The loop then merges every break exit
        #: past its ``else``.
        self._break_states: list[list[_State]] = []
        #: One frame of continue states per enclosing loop. A ``continue``
        #: records the current state on the top frame. The next iteration's entry
        #: and a ``while`` loop's re-evaluated ``test`` then see a definition made
        #: before the ``continue``.
        self._continue_states: list[list[_State]] = []

    def build(self, module: str, node: FunctionNode) -> MethodFlow:
        self._module = module
        self._walk_structure(node.body, (), ())
        parameters, state = self._seed_parameters(node)
        self._run(node.body, state)
        return MethodFlow(
            module,
            node,
            parameters,
            self._order,
            self._reaching,
            self._coverage,
            tuple(self._statements),
        )

    def _walk_structure(
        self,
        stmts: list[ast.stmt],
        contexts: tuple[WithContext, ...],
        loops: tuple[LoopNode, ...],
    ) -> None:
        """Index statements and record their enclosing ``with`` and loop blocks.

        The walk descends into every compound statement of the body. It skips a
        nested ``def`` or ``class``, whose statements belong to another scope.
        """
        for stmt in stmts:
            self._order[id(stmt)] = len(self._statements)
            self._statements.append(stmt)
            self._coverage[id(stmt)] = BlockCoverage(contexts, loops)
            self._walk_nested_blocks(stmt, contexts, loops)

    def _walk_nested_blocks(
        self,
        stmt: ast.stmt,
        contexts: tuple[WithContext, ...],
        loops: tuple[LoopNode, ...],
    ) -> None:
        """Index the blocks one compound statement holds, in written order."""
        if isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
            self._walk_structure(stmt.body, contexts, (*loops, stmt))
            # ``else`` runs after the loop finishes, so its statements are
            # outside the loop's coverage.
            self._walk_structure(stmt.orelse, contexts, loops)
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            added = tuple(
                WithContext(self._resolve_context(item.context_expr), item.context_expr)
                for item in stmt.items
            )
            self._walk_structure(stmt.body, (*contexts, *added), loops)
        elif isinstance(stmt, ast.If):
            self._walk_structure(stmt.body, contexts, loops)
            self._walk_structure(stmt.orelse, contexts, loops)
        elif isinstance(stmt, (ast.Try, ast.TryStar)):
            self._walk_structure(stmt.body, contexts, loops)
            for handler in stmt.handlers:
                self._walk_structure(handler.body, contexts, loops)
            self._walk_structure(stmt.orelse, contexts, loops)
            self._walk_structure(stmt.finalbody, contexts, loops)
        elif isinstance(stmt, ast.Match):
            for case in stmt.cases:
                self._walk_structure(case.body, contexts, loops)

    def _resolve_context(self, context_expr: ast.expr) -> str | None:
        """Return the FQN a ``with`` context expression names, or ``None``.

        For a call such as ``with UnitOfWork():``, the resolver recognizes the
        manager under any import spelling. An expression that does not resolve to
        one name gives ``None`` and never a wrong FQN.
        """
        target = (
            context_expr.func if isinstance(context_expr, ast.Call) else context_expr
        )
        return self._symbols.resolve(self._module, target)

    def _seed_parameters(
        self, node: FunctionNode
    ) -> tuple[tuple[Definition, ...], _State]:
        """Return the body's parameters and the entry state they seed.

        Every parameter is a binding visible from the top of the body. A use of
        one resolves to its parameter definition and never to the empty tuple.
        """
        args = node.args
        arguments = [
            *args.posonlyargs,
            *args.args,
            *args.kwonlyargs,
        ]
        if args.vararg is not None:
            arguments.append(args.vararg)
        if args.kwarg is not None:
            arguments.append(args.kwarg)

        parameters: list[Definition] = []
        state: _State = {}
        for argument in arguments:
            definition = Definition(
                argument.arg, DefKind.PARAMETER, argument, None, None, -1
            )
            parameters.append(definition)
            state[argument.arg] = frozenset({definition})
        return tuple(parameters), state

    def _run(self, stmts: list[ast.stmt], state: _State) -> _State | None:
        """Pass ``state`` through a straight-line block of statements.

        ``None`` means the block never falls through, because every path exited
        early via ``break`` or ``continue``. Nothing after that point in the
        block is reachable, and the walk skips the remaining statements.
        """
        for stmt in stmts:
            result = self._step(stmt, state)
            if result is None:
                return None
            state = result
        return state

    def _step(self, stmt: ast.stmt, state: _State) -> _State | None:
        """Advance the reaching state across one statement and record its uses.

        Returns ``None`` for a statement that never falls through to the next
        statement in its block: ``break``, ``continue``, or a compound statement
        whose every path does the same.
        """
        order = self._order.get(id(stmt), -1)

        if isinstance(stmt, ast.If):
            return self._step_if(stmt, state, order)

        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            return self._step_for(stmt, state, order)

        if isinstance(stmt, ast.While):
            return self._step_while(stmt, state, order)

        if isinstance(stmt, ast.Break):
            self._record_break(state)
            return None

        if isinstance(stmt, ast.Continue):
            self._record_continue(state)
            return None

        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            return self._step_with(stmt, state, order)

        if isinstance(stmt, (ast.Try, ast.TryStar)):
            return self._step_try(stmt, state, order)

        if isinstance(stmt, ast.Match):
            return self._step_match(stmt, state, order)

        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            # A nested definition is a separate scope. Its body is not this
            # body's, and its own name is not tracked as a data value.
            return state

        return self._step_simple(stmt, state, order)

    def _step_if(self, stmt: ast.If, state: _State, order: int) -> _State | None:
        self._record_uses(stmt.test, state, order)
        taken = self._run(stmt.body, _copy(state))
        skipped = self._run(stmt.orelse, _copy(state)) if stmt.orelse else _copy(state)
        return _merge_optional(taken, skipped)

    def _step_for(
        self, stmt: ast.For | ast.AsyncFor, state: _State, order: int
    ) -> _State | None:
        self._record_uses(stmt.iter, state, order)
        entry = _copy(state)
        self._bind(stmt.target, stmt, None, DefKind.FOR_TARGET, entry)
        self._break_states.append([])
        self._continue_states.append([])
        after = self._run_loop_body(stmt.body, entry, state)
        self._continue_states.pop()
        return self._after_loop(after, self._break_states.pop(), stmt.orelse)

    def _step_while(self, stmt: ast.While, state: _State, order: int) -> _State | None:
        """Advance across a ``while`` loop, whose test reads the loop-head state."""
        self._break_states.append([])
        self._continue_states.append([])
        after = self._run_loop_body(
            stmt.body,
            _copy(state),
            state,
            on_test=lambda invariant: self._record_uses(stmt.test, invariant, order),
        )
        self._continue_states.pop()
        return self._after_loop(after, self._break_states.pop(), stmt.orelse)

    def _record_break(self, state: _State) -> None:
        """Record a ``break`` exit for the innermost loop."""
        # A break exits the loop and skips its ``else``. Nothing after it in the
        # block runs. The enclosing loop merges this state into its exit.
        if self._break_states:
            self._break_states[-1].append(_copy(state))

    def _record_continue(self, state: _State) -> None:
        """Record a ``continue`` exit for the innermost loop."""
        # A continue jumps back to the loop head. Nothing after it in the block
        # runs. Its state feeds the next iteration's entry and a ``while`` loop's
        # re-evaluated ``test``.
        if self._continue_states:
            self._continue_states[-1].append(_copy(state))

    def _step_with(
        self, stmt: ast.With | ast.AsyncWith, state: _State, order: int
    ) -> _State | None:
        """Advance across a ``with``, binding each ``as`` target before the body."""
        new = _copy(state)
        for item in stmt.items:
            self._record_uses(item.context_expr, new, order)
            if item.optional_vars is not None:
                self._bind(
                    item.optional_vars,
                    stmt,
                    item.context_expr,
                    DefKind.WITH_TARGET,
                    new,
                )
        return self._run(stmt.body, new)

    def _run_loop_body(
        self,
        body: list[ast.stmt],
        entry: _State,
        before: _State,
        on_test: Callable[[_State], None] | None = None,
    ) -> _State:
        """Analyze a loop body twice and return the state after the loop.

        The first pass finds what the body binds. The second pass runs the body
        from the merge of the entry state and the first-pass state. It records a
        use fed by an assignment in a prior iteration. A ``continue`` never
        reaches the end of the body, so each pass folds in the continue states
        apart from the body's return value. The loop may run zero times, so the
        state after it merges the state before the loop with the body's state.
        When ``on_test`` is given, it records a ``while`` test's uses against the
        state that the second and later iterations see. A definition the body
        makes then reaches the re-evaluated test.
        """
        first_run = self._run(body, _copy(entry))
        first = _merge(entry, first_run) if first_run is not None else entry
        first = self._fold_continues(first)
        if on_test is not None:
            on_test(first)
        second_run = self._run(body, _copy(first))
        second = second_run if second_run is not None else first
        second = self._fold_continues(second)
        return _merge(before, second)

    def _fold_continues(self, state: _State) -> _State:
        """Merge every ``continue`` exit recorded so far for the innermost loop.

        A ``continue`` jumps back to the loop head and never reaches the end of
        the body. Its state therefore never appears in a pass's return value.
        """
        result = state
        for continue_state in self._continue_states[-1]:
            result = _merge(result, continue_state)
        return result

    def _after_loop(
        self, after: _State, breaks: list[_State], orelse: list[ast.stmt]
    ) -> _State | None:
        """Merge a loop's exits, running ``else`` only on normal completion.

        ``else`` runs only when the loop finished without a ``break``, including
        after zero iterations. It continues from the normal-completion state. Each
        ``break`` is a separate exit that bypasses ``else``. The method merges
        each one in as a may-reach exit, so it keeps a definition on the break
        path. Returns ``None`` only when ``else`` never falls through (it hits an
        outer loop's ``break`` or ``continue``) and the loop has no ``break``
        exit.
        """
        result: _State | None = self._run(orelse, after) if orelse else after
        for break_state in breaks:
            result = _merge_optional(result, break_state)
        return result

    def _step_try(
        self, stmt: ast.Try | ast.TryStar, state: _State, order: int
    ) -> _State | None:
        """Advance across a ``try``, assuming any statement in the body can raise.

        A handler or the ``finally`` can start after any prefix of the body ran.
        It therefore sees the union of the entry state and every intermediate
        state, besides the state after the whole body. A missed intermediate
        state would drop a true assignment and later hide a lost write, which the
        module contract forbids. ``else`` runs only when the body succeeds.
        ``finally`` runs on every path, so it also runs last from the handler
        entry state. A ``break`` or ``continue`` partway through the body,
        directly or in a nested block, ends the body early. Nothing after it in
        the body runs or raises, so ``handler_entry`` stops growing there too.
        """
        handler_entry, after_body = self._run_try_body(stmt.body, state)

        result: _State | None = (
            self._run(stmt.orelse, _copy(after_body))
            if stmt.orelse and after_body is not None
            else after_body
        )
        for handler in stmt.handlers:
            if handler.type is not None:
                self._record_uses(handler.type, handler_entry, order)
            handler_state = _copy(handler_entry)
            if handler.name is not None:
                # ``except ... as e`` binds ``e`` to the caught exception in the
                # handler body. Unbinding it here makes a use resolve to the
                # empty tuple and never to a stale outer ``e``.
                handler_state[handler.name] = frozenset()
            result = _merge_optional(result, self._run(handler.body, handler_state))

        if stmt.finalbody:
            # ``finally`` runs however the body and handlers exited, so its entry
            # always has a state. ``handler_entry`` is never ``None``.
            finally_entry = (
                handler_entry if result is None else _merge(result, handler_entry)
            )
            return self._run(stmt.finalbody, finally_entry)
        return result

    def _run_try_body(
        self, body: list[ast.stmt], state: _State
    ) -> tuple[_State, _State | None]:
        """Return the handler entry state and the state after a ``try`` body.

        The handler entry state is the union of ``state`` and the state after each
        statement that ran. The state after the body is ``None`` when the body
        exits early.
        """
        handler_entry = _copy(state)
        after_body: _State | None = _copy(state)
        for body_stmt in body:
            if after_body is None:
                break
            after_body = self._step(body_stmt, after_body)
            if after_body is not None:
                handler_entry = _merge(handler_entry, after_body)
        return handler_entry, after_body

    def _step_match(self, stmt: ast.Match, state: _State, order: int) -> _State:
        """Advance across a ``match``, treating each case as a branch.

        The subject is used once. Each case runs from the entry state with its
        capture names unbound. A use of a captured name, in the guard or the body,
        then resolves to the empty tuple and never to a stale outer definition
        that the capture shadows. The subject may match no case, so the entry
        state is merged into the result too. A case whose body always exits early
        via ``break`` or ``continue`` adds nothing here. The enclosing loop's exit
        handling already holds its state.
        """
        self._record_uses(stmt.subject, state, order)
        result = _copy(state)
        for case in stmt.cases:
            case_state = _copy(state)
            for name in _pattern_names(case.pattern):
                case_state[name] = frozenset()
            if case.guard is not None:
                self._record_uses(case.guard, case_state, order)
            case_result = self._run(case.body, case_state)
            if case_result is not None:
                result = _merge(result, case_result)
        return result

    def _step_simple(self, stmt: ast.stmt, state: _State, order: int) -> _State:
        """Advance across a non-compound statement and record its uses."""
        if isinstance(stmt, ast.Assign):
            return self._step_assign(stmt, state, order)

        if isinstance(stmt, ast.AnnAssign):
            return self._step_ann_assign(stmt, state, order)

        if isinstance(stmt, ast.Delete):
            return self._step_delete(stmt, state, order)

        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            return _step_import(stmt, state)

        if isinstance(stmt, ast.AugAssign):
            return self._step_aug_assign(stmt, state, order)

        for child in ast.iter_child_nodes(stmt):
            if isinstance(child, ast.expr):
                self._record_uses(child, state, order)
        return state

    def _step_assign(self, stmt: ast.Assign, state: _State, order: int) -> _State:
        """Advance across ``a = b = value``, binding every target."""
        self._record_uses(stmt.value, state, order)
        for target in stmt.targets:
            self._record_uses(target, state, order)
        new = _copy(state)
        for target in stmt.targets:
            self._bind(target, stmt, stmt.value, DefKind.ASSIGN, new)
        return new

    def _step_ann_assign(
        self, stmt: ast.AnnAssign, state: _State, order: int
    ) -> _State:
        """Advance across ``x: T = value``. A bare ``x: T`` binds nothing."""
        self._record_uses(stmt.annotation, state, order)
        self._record_uses(stmt.target, state, order)
        if stmt.value is None:
            return state
        self._record_uses(stmt.value, state, order)
        new = _copy(state)
        self._bind(stmt.target, stmt, stmt.value, DefKind.ANN_ASSIGN, new)
        return new

    def _step_delete(self, stmt: ast.Delete, state: _State, order: int) -> _State:
        """Advance across a ``del``, unbinding every plain-name target."""
        new = _copy(state)
        for target in stmt.targets:
            # ``del a[i]`` reads ``a`` and ``i``. A plain ``del x`` reads
            # nothing, because its target is in Del context.
            self._record_uses(target, state, order)
            self._kill(target, new)
        return new

    def _step_aug_assign(
        self, stmt: ast.AugAssign, state: _State, order: int
    ) -> _State:
        """Advance across ``x += value``, which reads ``x`` before writing it."""
        self._record_uses(stmt.value, state, order)
        # The target is in Store context, so it is recorded as a use here.
        if isinstance(stmt.target, ast.Name):
            self._record_name(stmt.target, state)
        else:
            self._record_uses(stmt.target, state, order)
        new = _copy(state)
        self._bind(stmt.target, stmt, stmt.value, DefKind.AUG_ASSIGN, new)
        return new

    def _record_uses(self, expr: ast.expr, state: _State, order: int) -> None:
        """Record every local-name load in ``expr`` against ``state``.

        The walk stops at a nested scope, so a name in a lambda is not read as
        this body's. Of a comprehension, it reads only the outermost iterable. A
        walrus binding found on the way is applied to ``state``, so later
        statements see it. A load of the same name in ``expr`` can run before or
        after the walrus, so it gets the definitions of both. When the load may
        run without the walrus and no earlier definition is known, the load gets
        none, because the name may hold a value the analysis cannot see.
        """
        loads, walruses = _loads_and_walruses(expr)
        before = _copy(state)
        assigned: _State = {}
        for walrus in walruses:
            if isinstance(walrus.target, ast.Name):
                name = walrus.target.id
                definition = Definition(
                    name, DefKind.WALRUS, walrus, walrus.target, walrus.value, order
                )
                state[name] = frozenset({definition})
                assigned[name] = assigned.get(name, frozenset()) | {definition}
        after_walrus: set[int] = set()
        if assigned:
            _collect_loads_after_walrus(expr, set(), after_walrus)
        both = _merge(before, assigned)
        # A loop's second pass sees this expression's own walrus as an earlier
        # definition, so it does not count as one.
        unknown = {
            name: frozenset[Definition]()
            for name, definitions in assigned.items()
            if not before.get(name, frozenset()) - definitions
        }
        for load in loads:
            uncertain = load.id in unknown and id(load) not in after_walrus
            self._record_name(load, unknown if uncertain else both)

    def _record_name(self, name: ast.Name, state: _State) -> None:
        """Record the reaching definitions of one name read, in document order."""
        definitions = state.get(name.id)
        self._reaching[id(name)] = (
            _ordered(definitions) if definitions is not None else ()
        )

    def _bind(
        self,
        target: ast.expr,
        node: ast.stmt,
        value: ast.expr | None,
        kind: DefKind,
        state: _State,
    ) -> None:
        """Bind the local names a target introduces, replacing earlier definitions.

        Each plain name inside a tuple, list or starred target binds with no
        single value. An attribute or subscript target binds no local name.
        """
        if isinstance(target, ast.Name):
            definition = Definition(
                target.id, kind, node, target, value, self._order.get(id(node), -1)
            )
            state[target.id] = frozenset({definition})
        elif isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                self._bind(element, node, None, kind, state)
        elif isinstance(target, ast.Starred):
            self._bind(target.value, node, None, kind, state)

    def _kill(self, target: ast.expr, state: _State) -> None:
        """Unbind the local names a ``del`` target removes.

        A later use of a deleted name resolves to the empty tuple and never to the
        deleted definition. An attribute or subscript target removes no local
        name.
        """
        if isinstance(target, ast.Name):
            state[target.id] = frozenset()
        elif isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                self._kill(element, state)
        elif isinstance(target, ast.Starred):
            self._kill(target.value, state)


def _loads_and_walruses(
    expr: ast.expr,
) -> tuple[list[ast.Name], list[ast.NamedExpr]]:
    """Return the name loads and walruses of ``expr`` that run in the body's scope."""
    loads: list[ast.Name] = []
    walruses: list[ast.NamedExpr] = []
    stack: list[ast.AST] = [expr]
    while stack:
        current = stack.pop()
        if isinstance(current, ast.Lambda):
            # A nested scope has its own bindings and reads.
            continue
        if isinstance(current, COMPREHENSIONS):
            # Python evaluates only this part in the enclosing scope.
            stack.append(current.generators[0].iter)
            continue
        if isinstance(current, ast.Name):
            if isinstance(current.ctx, ast.Load):
                loads.append(current)
            continue
        if isinstance(current, ast.NamedExpr):
            walruses.append(current)
        stack.extend(ast.iter_child_nodes(current))
    return loads, walruses


def _collect_loads_after_walrus(
    node: ast.AST, assigned: set[str], found: set[int]
) -> None:
    """Add to ``found`` the id of each load that always runs after a walrus on its name.

    ``assigned`` holds the names a walrus has bound by the time ``node`` runs. The
    function adds the names that ``node`` always binds.
    """
    if isinstance(node, ast.Name):
        if node.id in assigned:
            found.add(id(node))
        return
    if isinstance(node, ast.NamedExpr):
        _collect_loads_after_walrus(node.value, assigned, found)
        assigned.add(node.target.id)
        return
    always, branches = _evaluation_order(node)
    for part in always:
        _collect_loads_after_walrus(part, assigned, found)
    for branch in branches:
        branch_assigned = set(assigned)
        for part in branch:
            _collect_loads_after_walrus(part, branch_assigned, found)


def _evaluation_order(
    node: ast.AST,
) -> tuple[list[ast.AST], list[list[ast.AST]]]:
    """Return the parts of ``node`` that always run, then each branch that may run.

    Every list is in the order Python evaluates it. In a branch, a part runs only
    after the parts before it. A nested scope's body is left out.
    """
    if isinstance(node, ast.Lambda):
        return [], []
    if isinstance(node, COMPREHENSIONS):
        return [node.generators[0].iter], []
    if isinstance(node, ast.BoolOp):
        return [node.values[0]], [[*node.values[1:]]]
    if isinstance(node, ast.Compare):
        # A chained comparison stops at the first false link.
        return [node.left, node.comparators[0]], [[*node.comparators[1:]]]
    if isinstance(node, ast.IfExp):
        return [node.test], [[node.body], [node.orelse]]
    if isinstance(node, ast.Dict):
        pairs = zip(node.keys, node.values, strict=True)
        return [part for pair in pairs for part in pair if part is not None], []
    return list(ast.iter_child_nodes(node)), []


def _step_import(stmt: ast.Import | ast.ImportFrom, state: _State) -> _State:
    """Advance across an import in the body, unbinding every name it binds."""
    # The analysis cannot value an imported module or object. Unbinding the
    # name makes a use resolve to the empty tuple and never to an earlier
    # definition that the import shadows.
    new = _copy(state)
    for alias in stmt.names:
        bound = alias.asname or alias.name.split(".", 1)[0]
        if bound != "*":
            new[bound] = frozenset()
    return new


def _pattern_names(pattern: ast.pattern) -> set[str]:
    """Return the names a ``match`` case pattern captures.

    Capture (``case x``), star (``case [*rest]``) and mapping-rest
    (``case {**rest}``) patterns bind names. The function collects them across the
    whole pattern, so a case body can unbind them. The analysis cannot value a
    captured binding.
    """
    names: set[str] = set()
    for node in ast.walk(pattern):
        if isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name is not None:
            names.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest is not None:
            names.add(node.rest)
    return names


def _copy(state: _State) -> _State:
    """Copy a state.

    A shallow copy is enough, because the frozenset values are immutable.
    """
    return dict(state)


def _merge(left: _State, right: _State) -> _State:
    """Return the may-reach union of two states, uniting the sets for each name.

    A name bound on only one side keeps that side's set, because the other path
    leaves it unbound and an unbound name adds no candidate.
    """
    merged = dict(left)
    for name, definitions in right.items():
        existing = merged.get(name)
        merged[name] = definitions if existing is None else existing | definitions
    return merged


def _merge_optional(left: _State | None, right: _State | None) -> _State | None:
    """Return the may-reach union of two flows, either of which may have exited early.

    ``None`` means that side never falls through here, because every path on it
    broke, continued, or returned. That side adds nothing and is dropped. When
    both sides are ``None``, the result is ``None``, because neither side reaches
    this point.
    """
    if left is None:
        return right
    if right is None:
        return left
    return _merge(left, right)


def _ordered(definitions: Iterable[Definition]) -> tuple[Definition, ...]:
    """Return definitions in a stable order: document order, then source position."""
    return tuple(sorted(definitions, key=_sort_key))


def _sort_key(definition: Definition) -> tuple[int, int, int, str]:
    anchor: ast.AST = (
        definition.target if definition.target is not None else definition.node
    )
    lineno = getattr(anchor, "lineno", 0)
    col_offset = getattr(anchor, "col_offset", 0)
    return (definition.order, lineno, col_offset, definition.name)
