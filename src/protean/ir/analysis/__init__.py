"""Shared static analysis that the IR diagnostic rules of ``protean check`` build on.

The package is internal API. Neither ``protean`` nor ``protean.ir`` re-exports any
of it.
"""

from __future__ import annotations

from protean.ir.analysis.dataflow import (
    BlockCoverage,
    DataflowAnalyzer,
    Definition,
    DefKind,
    MethodFlow,
    WithContext,
)
from protean.ir.analysis.element_index import (
    ClassEntry,
    ElementIndex,
    MethodEntry,
    MethodRole,
)
from protean.ir.analysis.facts import (
    RAISE_METHOD,
    AttributeFact,
    CallFact,
    ComparisonFact,
    ConstructionFact,
    FactCatalog,
    MethodFacts,
    ReceiverRole,
    SourceLocation,
    ValueRef,
)
from protean.ir.analysis.source_provider import SourceProvider
from protean.ir.analysis.symbols import SymbolResolver
from protean.ir.analysis.view import (
    AsynchronousArgument,
    BehavioralView,
    ExternalCall,
    FilterCallSite,
    ProcessCall,
    RepositoryWrite,
)

__all__ = [
    "RAISE_METHOD",
    "AsynchronousArgument",
    "AttributeFact",
    "BehavioralView",
    "BlockCoverage",
    "CallFact",
    "ClassEntry",
    "ComparisonFact",
    "ConstructionFact",
    "DataflowAnalyzer",
    "DefKind",
    "Definition",
    "ElementIndex",
    "ExternalCall",
    "FactCatalog",
    "FilterCallSite",
    "MethodEntry",
    "MethodFacts",
    "MethodFlow",
    "MethodRole",
    "ProcessCall",
    "ReceiverRole",
    "RepositoryWrite",
    "SourceLocation",
    "SourceProvider",
    "SymbolResolver",
    "ValueRef",
    "WithContext",
]
