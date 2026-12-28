"""Behavioral view that the ``protean check`` diagnostic rules query."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, override

from protean.ir.analysis._repository_write_pairs import (
    find_calls_after,
    find_write_pairs,
)
from protean.ir.analysis.dataflow import DataflowAnalyzer
from protean.ir.analysis.element_index import ElementIndex
from protean.ir.analysis.facts import FactCatalog, ReceiverRole, SourceLocation
from protean.ir.analysis.source_provider import SourceProvider
from protean.ir.analysis.symbols import (
    NESTED_SCOPES,
    MethodScope,
    SymbolResolver,
    definition_expressions,
)
from protean.ir.constants import is_external_io_call, is_persistence_call

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from protean.domain import Domain
    from protean.ir.analysis.dataflow import MethodFlow
    from protean.ir.analysis.element_index import ClassEntry, FunctionNode, MethodEntry
    from protean.ir.analysis.facts import MethodFacts

#: The repository query method whose call sites
#: :meth:`~BehavioralView.filter_call_sites` reports. Of the ``QuerySet``
#: methods, only ``filter`` shows which fields an element filters on. The catalog
#: also recognizes ``find``, ``get`` and the other query methods. They are no
#: filters.
_FILTER_METHOD = "filter"

#: The import paths of ``current_domain``. ``protean`` re-exports the proxy
#: that ``protean.utils.globals`` defines, and the resolver keeps the path the
#: source imports it from.
_CURRENT_DOMAIN_FQNS = (
    "protean.current_domain",
    "protean.utils.globals.current_domain",
)

#: Callees of ``current_domain.repository_for(...)``, through either import path.
_REPOSITORY_FOR_FQNS = frozenset(
    f"{root}.repository_for" for root in _CURRENT_DOMAIN_FQNS
)

#: Callees of ``current_domain.process(...)``, through either import path.
_PROCESS_FQNS = frozenset(f"{root}.process" for root in _CURRENT_DOMAIN_FQNS)

#: The repository method that writes an aggregate or a projection. The read
#: methods (``get``, ``find_by`` and the rest) write nothing.
_WRITE_METHOD = "add"

#: The context manager that stops an exception of its ``with`` block.
_SUPPRESS_FQN = "contextlib.suppress"

#: The ``process()`` parameter that chooses when the handler runs, and its
#: position after the command.
_ASYNCHRONOUS = "asynchronous"
_ASYNCHRONOUS_POSITION = 1


@dataclass(frozen=True, slots=True)
class FilterCallSite:
    """One repository ``filter`` call inside an element's method.

    :meth:`BehavioralView.filter_call_sites` builds it from the element's
    per-method facts. A rule then gets the enclosing method, the filtered fields
    and the call's location without touching the catalog.
    """

    #: The name of the element method the ``filter`` call is written in.
    method_name: str
    #: The keyword field names the ``filter`` passes, in source order, plus any
    #: names from an inline ``Q(field=...)``. A ``**kwargs`` star contributes
    #: none, so this is empty for a purely dynamic ``filter(**kwargs)``. The names
    #: come unchanged from the underlying
    #: :class:`~protean.ir.analysis.facts.CallFact`.
    field_names: tuple[str, ...]
    location: SourceLocation

    @override
    def __repr__(self) -> str:
        return f"<FilterCallSite {self.method_name} line {self.location.line}>"


@dataclass(frozen=True, slots=True)
class RepositoryWrite:
    """One ``add`` call on a repository that ``current_domain.repository_for`` returns.

    :meth:`BehavioralView.repository_writes` builds it. The receiver of the
    ``add`` is either the ``repository_for(...)`` call itself or a local name
    whose one reaching definition is that call.
    """

    #: The name of the element method the ``add`` call is written in.
    method_name: str
    #: The FQN of the registered element passed to ``repository_for``.
    element_fqn: str
    location: SourceLocation

    @override
    def __repr__(self) -> str:
        return f"<RepositoryWrite {self.method_name} {self.element_fqn}>"


@dataclass(frozen=True, slots=True)
class ExternalCall:
    """One call into a known I/O library inside an element's method.

    :meth:`BehavioralView.external_calls_after_persist` builds it.
    """

    #: The name of the element method the call is written in.
    method_name: str
    #: The FQN the callee resolves to, such as ``httpx.post``.
    callee_fqn: str
    location: SourceLocation

    @override
    def __repr__(self) -> str:
        return f"<ExternalCall {self.method_name} {self.callee_fqn}>"


class AsynchronousArgument(StrEnum):
    """What a ``process()`` call passes for ``asynchronous``.

    Only a literal ``True`` or ``False`` counts as a value. A literal ``None``
    is :attr:`ABSENT`, because ``process()`` then reads ``command_processing``
    as it does when the argument is left out. Any other expression is
    :attr:`UNKNOWN`, because the analysis cannot tell what it holds.
    """

    TRUE = "TRUE"
    FALSE = "FALSE"
    ABSENT = "ABSENT"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class ProcessCall:
    """One ``current_domain.process()`` call whose command class resolves.

    :meth:`BehavioralView.process_calls` builds it. The command is the first
    positional argument: a construction of a registered element, or a local
    name whose one reaching definition is such a construction.
    """

    #: The name of the element method the ``process()`` call is written in.
    method_name: str
    #: The FQN of the command class the call constructs.
    command_fqn: str
    asynchronous: AsynchronousArgument
    location: SourceLocation

    @override
    def __repr__(self) -> str:
        return f"<ProcessCall {self.method_name} {self.command_fqn}>"


class BehavioralView:
    """Read-only facade over the behavioral analysis layers, for diagnostic rules.

    The view is the sixth and top layer of the ``protean check`` behavioral
    analysis. The five below it turn a domain into parsed trees
    (:class:`~protean.ir.analysis.source_provider.SourceProvider`), a class and
    method index (:class:`~protean.ir.analysis.element_index.ElementIndex`), a name
    resolver (:class:`~protean.ir.analysis.symbols.SymbolResolver`), per-method
    behavioral facts (:class:`~protean.ir.analysis.facts.FactCatalog`) and
    intra-procedural dataflow
    (:class:`~protean.ir.analysis.dataflow.DataflowAnalyzer`). The view passes
    each query on to these layers. A ``_diagnose_*`` rule asks the view, so the
    rule never wires the five layers together itself. It is internal API, and
    neither ``protean`` nor ``protean.ir`` re-exports it.

    There is one view per :class:`~protean.ir.builder.IRBuilder`. The view owns
    one resolver, one catalog and one analyzer. It builds all three over the
    provider and index it is given. When the builder constructs the view, those
    are the builder's. Facts and dataflow then reuse each module that a rule
    already read through the index, with no second parse. Each layer computes on
    first request and caches the result. When no rule in a build asks the view,
    the layers compute nothing.

    Every query keeps these contracts:

    - Fail open. For an element with no source, the queries return empty
      methods, empty facts, empty call lists and an empty :class:`MethodFlow`.
      They never raise. Most queries delegate to a layer that fails open.
      :meth:`repository_writes`, :meth:`repository_write_pairs`,
      :meth:`external_calls_after_persist` and :meth:`process_calls` also walk
      the method AST in the view. They read a file path only through the
      provider's ``origin``, which fails open too.
    - Deterministic. A query that delegates to a layer keeps that layer's order.
      Methods and facts come in name order. Facts within a method come in
      ``(line, col)`` order. :meth:`filter_call_sites` returns methods in name
      order and the call sites within a method in source order.
      :meth:`repository_writes`, :meth:`repository_write_pairs`,
      :meth:`external_calls_after_persist` and :meth:`process_calls` read the
      method bodies themselves. They return
      methods in name order and sort the calls within a method into
      ``(line, col)`` order. Pairs follow the same source order.
    - Read-only. The view returns nodes and facts that belong to the provider's
      cached trees and the layers' caches. A rule must treat them as immutable,
      as it must with the layers directly.
    - Single-threaded. Give each thread its own view, as with every layer below
      it.

    Args:
        domain: The domain whose behavior the view reports.
        provider: The source provider to share. Passing the builder's provider
            guarantees one parse per run. ``None`` builds a fresh one, which is
            right only for a standalone view with no builder to share with.
        index: The element index to share, on the same terms as ``provider``.
    """

    def __init__(
        self,
        domain: Domain,
        provider: SourceProvider | None = None,
        index: ElementIndex | None = None,
    ) -> None:
        self._domain = domain
        self._provider = provider if provider is not None else SourceProvider(domain)
        self._index = (
            index if index is not None else ElementIndex(domain, self._provider)
        )
        # One resolver, shared by the catalog and the analyzer, so a module's
        # symbol table is built once for both.
        self._resolver = SymbolResolver(domain, self._provider)
        self._facts = FactCatalog(domain, self._provider, self._index, self._resolver)
        self._dataflow = DataflowAnalyzer(domain, self._provider, self._resolver)

    def element_class_entry(self, cls: type) -> ClassEntry | None:
        """Return the indexed class for ``cls``, or ``None``.

        The method returns ``None`` when the class has no source or no resolvable
        module. It also returns ``None`` when the index cannot match the qualname
        to exactly one class.
        """
        return self._index.element_class_entry(cls)

    def element_methods(self, cls: type) -> tuple[MethodEntry, ...]:
        """Return the methods of ``cls`` as written, sorted by name.

        The result is empty for a class the index cannot resolve, so a rule may
        loop over it without a guard.
        """
        return self._index.element_methods(cls)

    def element_facts(self, cls: type) -> dict[str, MethodFacts]:
        """Return the :class:`MethodFacts` of each method of ``cls``, keyed by name.

        The dict is in method-name order, and empty for an element the index
        cannot resolve. The shared catalog caches the facts. A rule that asks again
        reads them from the cache.
        """
        return self._facts.element_facts(cls)

    def method_facts(self, module: str, method: FunctionNode) -> MethodFacts:
        """Return the facts of one method body, given its module name and node.

        A rule that holds a method node uses this method for that one body's
        facts, without the whole element map. The node comes from
        :meth:`element_methods` or the index.
        """
        return self._facts.method_facts(module, method)

    def method_flow(self, module: str, method: FunctionNode) -> MethodFlow:
        """Return the intra-procedural dataflow of one method body.

        For names inside the body of ``method``, the :class:`MethodFlow` answers
        def-use and statement order. It also answers ``with`` and loop coverage.
        The method returns an empty flow, and never raises, for a body that cannot
        be analysed.
        """
        return self._dataflow.analyze(module, method)

    def method_scope(self, module: str, method: FunctionNode) -> MethodScope:
        """Return the scope that resolves the names one method body uses."""
        return self._resolver.method_scope(module, method)

    def resolve_in_module(self, module: str, node: ast.expr) -> str | None:
        """Return the FQN that ``node`` names at the top level of ``module``, or ``None``.

        A rule uses this for an expression outside every method body, such as a
        parameter's annotation.
        """
        return self._resolver.resolve(module, node)

    def filter_call_sites(self, cls: type) -> tuple[FilterCallSite, ...]:
        """Return every repository ``filter`` call written in the methods of ``cls``.

        The calls come method by method, in method-name order. The method returns
        the ``filter`` calls whose receiver the catalog recognized as a repository
        query (:attr:`ReceiverRole.REPOSITORY_QUERY`). Each call carries the
        fields it filters on. The result is empty for an element with no such call
        site or no source. The view builds the result from the index and the
        catalog. A rule reads the filter fields from this result. It never walks
        :class:`MethodFacts` itself. It never touches the internals of
        :class:`FactCatalog` or :class:`ElementIndex` either.
        """
        return tuple(
            FilterCallSite(method_name, call.field_names, call.location)
            for method_name, facts in self.element_facts(cls).items()
            for call in facts.calls
            if call.method == _FILTER_METHOD
            and call.receiver_role is ReceiverRole.REPOSITORY_QUERY
        )

    def repository_writes(self, cls: type) -> tuple[RepositoryWrite, ...]:
        """Return every repository ``add`` call written in the methods of ``cls``.

        The method returns an ``add`` call only when its receiver is
        ``current_domain.repository_for(X)``, written inline or held in a local
        name with that one reaching definition, and ``X`` resolves to a
        registered element. A call the analysis cannot tie to one element is
        left out. A call in a helper method, or in the body of a nested function
        or class, belongs to that scope and is read there, if at all.
        """
        writes: list[RepositoryWrite] = []
        for module, method, scope, flow, call in self._method_calls(cls):
            if not (
                isinstance(call.func, ast.Attribute) and call.func.attr == _WRITE_METHOD
            ):
                continue
            repository_for = _single_value(flow, call.func.value)
            element_fqn = self._repository_for_element(scope, repository_for)
            if element_fqn is not None:
                writes.append(
                    RepositoryWrite(
                        method.name, element_fqn, self._location(module, call)
                    )
                )
        return tuple(writes)

    def repository_write_pairs(
        self, cls: type
    ) -> dict[str, tuple[tuple[RepositoryWrite, RepositoryWrite], ...]]:
        """Return write pairs that one normal run of each method can make.

        A normal run ends at the method's end or at a ``return``. Each pair is
        unordered and holds two distinct writes. Methods with repository writes
        but no pair have an empty tuple, and methods without writes are absent.
        When nesting exceeds the analysis bound or the interpreter stack, the
        result contains every pair of distinct writes in that method.
        """
        grouped: dict[str, list[RepositoryWrite]] = {}
        for write in self.repository_writes(cls):
            grouped.setdefault(write.method_name, []).append(write)

        entry = self._index.element_class_entry(cls)
        if entry is None:
            return {}
        result: dict[str, tuple[tuple[RepositoryWrite, RepositoryWrite], ...]] = {}
        for method in entry.methods:
            writes = tuple(grouped.get(method.name, ()))
            if not writes:
                continue
            body_calls = _calls_in_body(method.node)
            calls = {
                (call.lineno, call.col_offset): call
                for call in body_calls
                if isinstance(call.func, ast.Attribute)
                and call.func.attr == _WRITE_METHOD
            }
            writes_by_call: dict[ast.Call, int] = {}
            for index, write in enumerate(writes):
                call = calls[(write.location.line, write.location.col)]
                writes_by_call[call] = index
            scope = self._resolver.method_scope(entry.module, method.node)
            pairs = find_write_pairs(
                method.node, writes_by_call, _suppressing_calls(scope, body_calls)
            )
            result[method.name] = tuple(
                (writes[first], writes[second]) for first, second in pairs
            )
        return result

    def external_calls_after_persist(
        self, cls: type
    ) -> dict[str, tuple[ExternalCall, ...]]:
        """Return the I/O calls that a run of each method reaches after a persist.

        A persist is a call that :func:`~protean.ir.constants.is_persistence_call`
        accepts, and an I/O call is one that
        :func:`~protean.ir.constants.is_external_io_call` accepts, unless it
        resolves to the registered name of a domain element. A run counts however
        it ends. A method with no such I/O call is absent, and so is a method whose
        nesting exceeds the analysis bound or the interpreter stack.
        """
        entry = self._index.element_class_entry(cls)
        if entry is None:
            return {}
        calls_by_method = {
            method.name: self._method_calls_after_persist(entry.module, method)
            for method in entry.methods
        }
        return {name: calls for name, calls in calls_by_method.items() if calls}

    def process_calls(self, cls: type) -> tuple[ProcessCall, ...]:
        """Return every ``current_domain.process()`` call written in the methods of ``cls``.

        The method returns a call only when its first positional argument
        constructs a registered element, inline or through a local name with
        that one reaching definition. A call on another receiver, such as a
        module-level ``domain``, is left out, because the analysis cannot tell
        that the receiver is a ``Domain``.
        """
        calls: list[ProcessCall] = []
        for module, method, scope, flow, call in self._method_calls(cls):
            if scope.resolve(call.func) not in _PROCESS_FQNS or not call.args:
                continue
            construction = _single_value(flow, call.args[0])
            if not isinstance(construction, ast.Call):
                continue
            command_fqn = scope.resolve(construction.func)
            if command_fqn is None or not self._resolver.is_domain_element(command_fqn):
                continue
            calls.append(
                ProcessCall(
                    method.name,
                    command_fqn,
                    _asynchronous_argument(call),
                    self._location(module, call),
                )
            )
        return tuple(calls)

    def _method_calls(
        self, cls: type
    ) -> Iterator[tuple[str, MethodEntry, MethodScope, MethodFlow, ast.Call]]:
        """Yield each call in each method of ``cls``, with what resolves it.

        Methods come in name order and calls in source order. A call in the
        body of a nested function, lambda or class is left out.
        """
        entry = self._index.element_class_entry(cls)
        if entry is None:
            return
        for method in entry.methods:
            scope = self._resolver.method_scope(entry.module, method.node)
            flow = self.method_flow(entry.module, method.node)
            for call in _calls_in_body(method.node):
                yield entry.module, method, scope, flow, call

    def _method_calls_after_persist(
        self, module: str, method: MethodEntry
    ) -> tuple[ExternalCall, ...]:
        """Return the I/O calls that a run of one method reaches after a persist."""
        scope = self._resolver.method_scope(module, method.node)
        body_calls = _calls_in_body(method.node)
        persists: list[ast.Call] = []
        io_callees: dict[ast.Call, str] = {}
        for call in body_calls:
            callee_fqn = scope.resolve(call.func)
            if is_persistence_call(callee_fqn):
                persists.append(call)
            elif (
                callee_fqn is not None
                and is_external_io_call(callee_fqn)
                # An event named ``publish`` is built here, and nothing is sent.
                and not self._resolver.is_domain_element(callee_fqn)
            ):
                io_callees[call] = callee_fqn
        if not persists or not io_callees:
            return ()
        reached = find_calls_after(
            method.node,
            persists,
            tuple(io_callees),
            _suppressing_calls(scope, body_calls),
        )
        return tuple(
            ExternalCall(method.name, io_callees[call], self._location(module, call))
            for call in reached
        )

    def _repository_for_element(
        self, scope: MethodScope, node: ast.expr | None
    ) -> str | None:
        """Return the element FQN that ``current_domain.repository_for(X)`` names."""
        if not isinstance(node, ast.Call) or not node.args:
            return None
        if scope.resolve(node.func) not in _REPOSITORY_FOR_FQNS:
            return None
        element_fqn = scope.resolve(node.args[0])
        if element_fqn is None or not self._resolver.is_domain_element(element_fqn):
            return None
        return element_fqn

    def _location(self, module: str, node: ast.AST) -> SourceLocation:
        return SourceLocation(
            self._provider.origin(module),
            getattr(node, "lineno", 0),
            getattr(node, "col_offset", 0),
        )


def _calls_in_body(method: FunctionNode) -> list[ast.Call]:
    """Return the calls that run in a method's own scope, in source order.

    A decorator, default or base class of a nested definition runs in that scope.
    The body of a nested function, lambda or class does not, and an annotation
    is left out.

    The walk keeps its own stack, so a deeply nested expression cannot exhaust
    the interpreter's recursion limit.
    """
    calls: list[ast.Call] = []
    stack: list[ast.AST] = list(method.body)
    while stack:
        node = stack.pop()
        if isinstance(node, NESTED_SCOPES):
            stack.extend(definition_expressions(node))
            continue
        if isinstance(node, ast.Call):
            calls.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return sorted(calls, key=lambda call: (call.lineno, call.col_offset))


def _suppressing_calls(
    scope: MethodScope, calls: Iterable[ast.Call]
) -> frozenset[ast.Call]:
    """Return the ``contextlib.suppress`` calls among ``calls``."""
    return frozenset(call for call in calls if _stops_an_exception(scope, call))


def _stops_an_exception(scope: MethodScope, call: ast.Call) -> bool:
    """Return whether a call builds a ``contextlib.suppress`` that names an exception."""
    return (
        bool(call.args)
        and not scope.binds_locally(call.func)
        and scope.resolve(call.func) == _SUPPRESS_FQN
    )


def _single_value(flow: MethodFlow, node: ast.expr) -> ast.expr | None:
    """Return the expression ``node`` stands for, or ``None`` when it is unclear.

    A local name stands for the value of its one reaching definition. A name
    with no definition in the body, more than one, or one with no single value
    (a parameter, a loop target) stands for nothing the analysis can read. Any
    other expression stands for itself.
    """
    if not isinstance(node, ast.Name):
        return node
    definitions = flow.reaching(node)
    if len(definitions) != 1:
        return None
    return definitions[0].value


def _asynchronous_argument(call: ast.Call) -> AsynchronousArgument:
    """Return what a ``process()`` call passes for ``asynchronous``."""
    keywords = {keyword.arg: keyword.value for keyword in call.keywords}
    if _ASYNCHRONOUS in keywords:
        value = keywords[_ASYNCHRONOUS]
    elif None in keywords:
        # A ``**options`` argument may carry ``asynchronous``.
        return AsynchronousArgument.UNKNOWN
    elif len(call.args) > _ASYNCHRONOUS_POSITION:
        value = call.args[_ASYNCHRONOUS_POSITION]
    else:
        return AsynchronousArgument.ABSENT
    if isinstance(value, ast.Constant) and value.value is True:
        return AsynchronousArgument.TRUE
    if isinstance(value, ast.Constant) and value.value is False:
        return AsynchronousArgument.FALSE
    if isinstance(value, ast.Constant) and value.value is None:
        return AsynchronousArgument.ABSENT
    return AsynchronousArgument.UNKNOWN
