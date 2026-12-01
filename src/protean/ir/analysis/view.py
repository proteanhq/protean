"""Behavioral view that the ``protean check`` diagnostic rules query."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from typing_extensions import override

from protean.ir.analysis.dataflow import DataflowAnalyzer
from protean.ir.analysis.element_index import ElementIndex
from protean.ir.analysis.facts import FactCatalog, ReceiverRole, SourceLocation
from protean.ir.analysis.source_provider import SourceProvider
from protean.ir.analysis.symbols import SymbolResolver

if TYPE_CHECKING:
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

    - Fail open. Every query delegates to a layer that fails open. For an element
      with no source, the queries return empty methods, empty facts and an empty
      :class:`MethodFlow`. They never raise. The view's own code does no IO and
      no lookup that could raise.
    - Deterministic. The view adds no ordering of its own. Each query keeps the
      order of its layer. Methods and facts come in name order. Facts within a
      method come in ``(line, col)`` order. :meth:`filter_call_sites` returns
      methods in name order and the call sites within a method in source order.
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
