"""Collect the calls, attribute accesses, constructions and comparisons in a method body.

:class:`FactCatalog` reads one method body through the parsed trees of
:class:`~protean.ir.analysis.source_provider.SourceProvider`, the class index of
:class:`~protean.ir.analysis.element_index.ElementIndex` and the name resolver
:class:`~protean.ir.analysis.symbols.SymbolResolver`. It reports these kinds of
fact for the behavioral rules of ``protean check``:

- A call fact is a call site. It carries the callee's fully qualified name (FQN)
  where the name resolves, the keyword field names the call passes, and the
  Protean role of the object the call is made on: repository query, ``raise_``,
  Unit of Work, or unknown.
- An attribute fact is an attribute read or write, such as ``self.total`` or
  ``self.status = "x"``. The ``ctx`` that the grammar gives the node tells the
  two apart.
- A construction fact is a call whose callee resolves to a registered domain
  element, such as ``Order(...)``. A rule uses it to find where a method builds
  an aggregate.
- A comparison fact is an ``==``, ``!=``, ``in`` or ``not in`` test of an
  attribute against a ``str`` or ``int`` literal, the ``.value`` of a dotted
  name such as ``Status.SHIPPED.value``, or a list, tuple or set literal of
  those, such as ``self.status == "shipped"``.

Nothing here is re-exported from ``protean`` or ``protean.ir``.

The walk descends through every expression of the method body, because a call
can appear in an argument, a comprehension, an f-string or a boolean chain. A
walk over call statements alone would miss most of them. The walk stops at a
nested ``def``, ``async def``, ``lambda`` or ``class``. A call written inside a
nested function is a fact of that function. The element index uses the same
rule: a method of a nested class is no method of the outer class. The walk skips
the whole nested node, including the nested callable's signature (default
argument values, decorators, annotations). Those expressions run in this
method's frame, so a rare ``def inner(x=self.repo.find()): ...`` loses the
``self.repo.find()`` fact. The walk descends into a comprehension, because its
calls are part of the method's logic. The walk also skips the method's own
signature (decorators, default argument values, annotations), because those run
in the enclosing class body.

The catalog records a call whose resolved callee names a registered domain
element as a :class:`ConstructionFact` and nothing else. It records every other
call as a :class:`CallFact`. A construction calls the element itself by a bare
or dotted name, so it has no receiver that could carry a role. A call fact
records a method called on a receiver. Recording a construction as both would
force every consumer to remove duplicates.

``ast.Attribute.ctx`` is ``Store`` for ``self.status = "x"`` and for the target
of an augmented assignment (``self.count += 1``), ``Del`` for ``del self.x``,
and ``Load`` for a plain read. A write is ``Store`` or ``Del``, and everything
else is a read. An augmented assignment reads and writes, but the grammar gives
its target a single store node, so the catalog records a write. The write is the
half that a lost-write rule checks. The attribute that names the method of a call
(``filter`` in ``self._dao.filter``) is no data access and yields no attribute
fact. The receiver it is loaded from (``self._dao``) still yields one.

The ``ctx`` does not show two kinds of mutation as a ``self.*`` write, because
Python loads the outer attribute in both. ``self.items[0] = 5`` stores into the
subscript, so ``items`` is a read. ``self.a.b = 1`` writes ``b`` with no
plain-name receiver and reads ``a``. For a write to ``self.items[0]`` or
``self.a.b``, the catalog records only a read of the container. A rule that
checks mutation of ``self`` must account for this.

The catalog gives a call's receiver a Protean role only when the receiver is
recognizable from source: ``self``, a name or attribute chain rooted at ``self``
or at a name the resolver knows, or a construction. A name the resolver knows is
a module-level name, or one that a method-local import binds earlier in the
method. A receiver rooted at a plain local variable (``repo = ...;
repo.filter(...)``) needs dataflow to know its value. The dataflow layer in
:mod:`protean.ir.analysis.dataflow` answers that question. Here the role stays
:attr:`ReceiverRole.UNKNOWN`. The catalog matches the known method names on a
recognizable receiver. It never proves by type that a receiver is a repository,
which keeps every verdict reproducible. The cost of this is precision, and
soundness is unchanged. A call rooted at ``self`` to a method that shares a name
with the repository surface (``self.items.add(...)``) is tagged
``REPOSITORY_QUERY`` here. A later layer with type or dataflow information
narrows it.

A ``**kwargs`` argument marks the call as having dynamic keywords and adds no
field name. An invented ``status`` field would cause a false positive
downstream, and a missing one causes only a miss. A field name reached only
through ``getattr`` or a computed string is absent too. A ``Q(field=...)``
written inline in a query call adds ``field``. A ``Q`` held in a variable, or
combined with ``&`` or ``|``, is no static field set and adds nothing.

- A method whose module has no source, or a node the resolver cannot place,
  yields empty facts and never raises.
- Facts come from the source as written in the AST, which makes them
  reproducible.
- Facts are collected in source order, and the public accessors sort them by
  ``(line, col)``. Two catalogs over the same source return the same facts in
  the same order.
- One catalog serves one build and shares that build's provider, index and
  resolver. Give each thread its own catalog, as with the other layers.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from enum import StrEnum
from functools import partial
from typing import TYPE_CHECKING, override

from protean.ir.analysis.element_index import ElementIndex, FunctionNode
from protean.ir.analysis.source_provider import SourceProvider
from protean.ir.analysis.symbols import NESTED_SCOPES, MethodScope, SymbolResolver

if TYPE_CHECKING:
    from collections.abc import Callable

    from protean.domain import Domain

#: The FQN of a repository/DAO query method the receiver-role rule recognizes.
#: ``add`` and ``get`` are the repository surface (``repository.py``), ``find``
#: and ``find_by`` its query helpers, and ``filter`` and ``exclude`` the
#: ``QuerySet`` surface (``queryset.py``). Matching uses this name plus a
#: recognizable receiver, and never the receiver's type.
_QUERY_METHODS = frozenset({"add", "get", "find_by", "find", "filter", "exclude"})

#: Method through which an aggregate or an entity raises a domain event
#: (``self.raise_(...)``). It is public because the IR builder also matches on it
#: to derive ``raises`` edges.
RAISE_METHOD = "raise_"

#: Lets the catalog tag a call on a recognizable Unit of Work receiver without
#: dataflow.
_UNIT_OF_WORK_FQN = "protean.core.unit_of_work.UnitOfWork"

#: The inline ``Q(field=...)`` form names query fields.
_Q_FQN = "protean.utils.query.Q"


class ReceiverRole(StrEnum):
    """Protean role of the object a call is made on.

    A call carries exactly one role. :attr:`UNKNOWN` is the single answer for a
    receiver whose role the source does not show: a plain local variable, a
    computed expression, or a recognizable receiver whose method name matches
    none of the known surfaces.
    """

    REPOSITORY_QUERY = "REPOSITORY_QUERY"
    RAISE_ = "RAISE_"
    UNIT_OF_WORK = "UNIT_OF_WORK"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class SourceLocation:
    """Position of a fact in source.

    ``path`` is the file the tree was read from, or ``None`` when the provider
    has no origin for the module. ``line`` is the node's 1-based line and ``col``
    its 0-based column, as the AST gives them.
    """

    path: str | None
    line: int
    col: int


@dataclass(frozen=True, slots=True)
class CallFact:
    """A call site that is not a domain-element construction."""

    #: Fully qualified name of the callee, or ``None`` when it does not resolve.
    #: A method on a receiver whose root is not a resolvable name does not
    #: resolve.
    callee_fqn: str | None
    #: Last name of the callee, such as ``method`` in ``x.method(...)`` and
    #: ``func`` in ``func(...)``, or ``None`` for a computed callee.
    method: str | None
    #: FQN the receiver resolves to, or ``None``. It is set only when the whole
    #: receiver chain resolves, so a receiver rooted at ``self`` has none.
    receiver_fqn: str | None
    receiver_role: ReceiverRole
    #: Keyword field names the call passes, in source order, plus the names from
    #: an inline ``Q(field=...)`` in a query call. A ``**kwargs`` argument adds
    #: none.
    field_names: tuple[str, ...]
    #: Whether the call passes a ``**kwargs`` argument. When it does, the field
    #: set may be incomplete.
    dynamic_kwargs: bool
    location: SourceLocation
    #: The call itself. It is a node of the provider's cached tree, so do not
    #: mutate it. Equality and ``repr`` leave it out, so two catalogs over one
    #: source return equal facts.
    node: ast.Call = field(compare=False, repr=False)
    #: Receiver name when the receiver is a plain name (``self`` for
    #: ``self._release(...)``), or ``None`` for a bare-name call or a more
    #: complex receiver expression.
    receiver: str | None = None
    #: Whether the method binds the callee's root name itself, other than by an
    #: import: for example as a parameter, an assignment, a loop target, a nested
    #: ``def`` or a bare annotation. A ``global`` declaration alone does not
    #: count. ``callee_fqn`` still resolves that name from the module.
    local_callee: bool = False
    #: Whether the method rebinds ``receiver`` at this call, other than as a
    #: parameter: anywhere in its body, or in a comprehension around the call
    #: that binds the name as a target.
    rebound_receiver: bool = False

    @override
    def __repr__(self) -> str:
        return f"<CallFact {self.method} line {self.location.line}>"


@dataclass(frozen=True, slots=True)
class AttributeFact:
    """An attribute read or write on a receiver."""

    #: Attribute name, such as ``status`` for ``self.status``.
    name: str
    #: Receiver name when the receiver is a plain name (``self`` for ``self.x``),
    #: or ``None`` for a more complex expression.
    receiver: str | None
    #: ``True`` for a store or delete, ``False`` for a load.
    is_write: bool
    #: ``True`` for a ``del`` of the attribute. :attr:`is_write` is also ``True``
    #: for a delete. A rule that reads a write as "a value was put here" must
    #: exclude deletes, because ``del record.city`` unbinds the attribute and puts
    #: no value in it.
    is_delete: bool
    location: SourceLocation

    @override
    def __repr__(self) -> str:
        if self.is_delete:
            kind = "delete"
        else:
            kind = "write" if self.is_write else "read"
        return f"<AttributeFact {self.name} {kind} line {self.location.line}>"


@dataclass(frozen=True, slots=True)
class ConstructionFact:
    """A call whose callee resolves to a registered domain element."""

    #: Fully qualified name of the constructed element.
    fqn: str
    #: Keyword field names passed to the constructor, in source order.
    field_names: tuple[str, ...]
    #: Whether the construction passes a ``**kwargs`` argument.
    dynamic_kwargs: bool
    #: Whether the construction passes a positional argument. A domain element
    #: takes keyword arguments only, so the call raises ``TypeError`` at
    #: runtime. A rule that reads :attr:`field_names` as the complete field set
    #: must treat this flag as it treats :attr:`dynamic_kwargs`.
    positional_template: bool
    location: SourceLocation

    @override
    def __repr__(self) -> str:
        return f"<ConstructionFact {self.fqn} line {self.location.line}>"


@dataclass(frozen=True, slots=True)
class ValueRef:
    """The ``.value`` of a dotted name, such as ``Status.SHIPPED.value``, in a comparison."""

    #: FQN the method scope resolves for the dotted name before ``.value``, or
    #: ``None`` when the name does not resolve or the method binds its root
    #: other than by an import, such as by a parameter or an assignment.
    fqn: str | None


@dataclass(frozen=True, slots=True)
class ComparisonFact:
    """An equality or membership test of an attribute against literal values.

    The catalog records a fact for each adjacent pair of a comparison chain that
    has an attribute on one side and a recognized operand on the other. For
    ``==`` and ``!=`` the attribute may sit on either side, and the operand is a
    ``str`` or ``int`` literal, a negated ``int`` literal or a
    :class:`ValueRef`. For ``in`` and ``not in`` the attribute sits on the left,
    the operand is a list, tuple or set literal, and :attr:`operands` keeps the
    items of those kinds. A pair with any other operand, such as
    ``self.status == self.kind``, gives no fact. A ``bool`` is no ``int``
    literal here.
    """

    #: Attribute name, such as ``status`` for ``self.status``.
    name: str
    #: Receiver name when the receiver is a plain name (``self`` for
    #: ``self.status``), or ``None`` for a more complex expression.
    receiver: str | None
    #: ``"=="``, ``"!="``, ``"in"`` or ``"not in"``.
    operator: str
    #: The compared values in source order. Never empty.
    operands: tuple[str | int | ValueRef, ...]
    location: SourceLocation
    #: ``False`` when a container operand holds an item that is not recognized,
    #: so :attr:`operands` leaves part of the container out.
    complete: bool = True
    #: Whether the method rebinds ``receiver`` at this comparison, other than as
    #: a parameter: anywhere in its body, or in a comprehension around the
    #: comparison that binds the name as a target.
    rebound_receiver: bool = False

    @override
    def __repr__(self) -> str:
        return f"<ComparisonFact {self.name} {self.operator} line {self.location.line}>"


@dataclass(frozen=True, slots=True)
class MethodFacts:
    """Every fact of one method body, split by kind.

    Each tuple is sorted by ``(line, col)``, so two catalogs over the same source
    return the same facts in the same order.
    """

    calls: tuple[CallFact, ...]
    attributes: tuple[AttributeFact, ...]
    constructions: tuple[ConstructionFact, ...]
    comparisons: tuple[ComparisonFact, ...]


#: Empty result for every fail-open path. Every such path returns this one
#: instance, so the results compare equal and no new object is built.
_NO_FACTS = MethodFacts((), (), (), ())


class FactCatalog:
    """Catalog the behavioral facts of a domain's method bodies.

    The catalog computes a method's facts on the first request and caches them.
    A build whose rules never ask does no work.

    Args:
        domain: Domain whose sources the catalog reads.
        provider: Source provider shared with the
            :class:`~protean.ir.builder.IRBuilder`, so a module a rule already
            read is not parsed again. Defaults to a new provider for ``domain``.
        index: Element index shared with the ``IRBuilder``. Defaults to a new
            index over ``provider``.
        resolver: Symbol resolver shared with the ``IRBuilder``. Defaults to a
            new resolver over ``provider``.
    """

    def __init__(
        self,
        domain: Domain,
        provider: SourceProvider | None = None,
        index: ElementIndex | None = None,
        resolver: SymbolResolver | None = None,
    ) -> None:
        self._domain = domain
        self._provider = provider if provider is not None else SourceProvider(domain)
        self._index = (
            index if index is not None else ElementIndex(domain, self._provider)
        )
        self._resolver = (
            resolver if resolver is not None else SymbolResolver(domain, self._provider)
        )
        # Node identity is stable as a key, because the provider holds the trees
        # for its lifetime and shares them with every layer.
        self._cache: dict[tuple[str, int], MethodFacts] = {}

    def method_facts(self, module: str, method: FunctionNode) -> MethodFacts:
        """Return the facts of one method body, computed once and cached.

        ``module`` is the name the provider caches the method's tree under. The
        catalog uses it to resolve names and to find the source file. A method
        whose module has no origin still yields facts, and their locations carry
        no path.
        """
        key = (module, id(method))
        facts = self._cache.get(key)
        if facts is None:
            facts = self._collect(module, method)
            self._cache[key] = facts
        return facts

    def element_facts(self, cls: type) -> dict[str, MethodFacts]:
        """Return the facts of each method of a registered element, by method name.

        The catalog resolves ``cls`` through the shared index. An element whose
        source is unavailable or ambiguous returns an empty dict. The methods are
        those written in the class body, in name order as in the index. The
        methods of a nested class are left out.
        """
        entry = self._index.element_class_entry(cls)
        if entry is None:
            return {}
        return {
            method.name: self.method_facts(entry.module, method.node)
            for method in entry.methods
        }

    def _collect(self, module: str, method: FunctionNode) -> MethodFacts:
        path = self._provider.origin(module)
        calls: list[CallFact] = []
        attributes: list[AttributeFact] = []
        constructions: list[ConstructionFact] = []
        comparisons: list[ComparisonFact] = []
        # The scope resolves each name from the method's own imports first, then
        # from the module table. Building the scope is iterative, so the
        # recursion guard below need not cover it.
        scope = self._resolver.method_scope(module, method)

        walker = _FactWalker(
            partial(
                self._record_call, scope, path, calls=calls, constructions=constructions
            ),
            partial(self._attribute_fact, path),
            attributes,
            partial(_record_comparison, scope, path, comparisons),
        )
        try:
            for statement in method.body:
                walker._visit(statement, False)
        except RecursionError:
            # A method can parse and still nest expressions past the
            # interpreter's stack limit, as in a deeply nested attribute or
            # operator chain. A fail-open catalog must not raise for it. A
            # partial fact set would depend on walk order, so the catalog returns
            # no facts.
            return _NO_FACTS

        return MethodFacts(
            tuple(sorted(calls, key=_position)),
            tuple(sorted(attributes, key=_position)),
            tuple(sorted(constructions, key=_position)),
            tuple(sorted(comparisons, key=_position)),
        )

    def _record_call(
        self,
        scope: MethodScope,
        path: str | None,
        node: ast.Call,
        calls: list[CallFact],
        constructions: list[ConstructionFact],
    ) -> None:
        """Record a call as a construction fact or a call fact, never both."""
        location = _location(path, node)
        callee_fqn = scope.resolve(node.func)
        method = _callee_name(node.func)

        if callee_fqn is not None and self._resolver.is_domain_element(callee_fqn):
            field_names, dynamic = _keyword_fields(node)
            constructions.append(
                ConstructionFact(
                    callee_fqn, field_names, dynamic, bool(node.args), location
                )
            )
            return

        role, receiver_fqn = self._receiver_role(scope, node.func, method)
        # The method name decides field extraction, and the receiver role does
        # not. A query call names the same fields whether or not the catalog ties
        # its receiver to a repository. ``repo.find(Q(...))`` on a local variable
        # therefore reports its fields as a recognized receiver does.
        field_names, dynamic = self._call_fields(scope, node, method in _QUERY_METHODS)
        calls.append(
            CallFact(
                callee_fqn,
                method,
                receiver_fqn,
                role,
                field_names,
                dynamic,
                location,
                node,
                _receiver_name(node.func),
                scope.binds_locally(node.func),
                _receiver_name(node.func) is not None and scope.rebinds(node.func),
            )
        )

    def _attribute_fact(self, path: str | None, node: ast.Attribute) -> AttributeFact:
        receiver = node.value.id if isinstance(node.value, ast.Name) else None
        is_delete = isinstance(node.ctx, ast.Del)
        is_write = is_delete or isinstance(node.ctx, ast.Store)
        return AttributeFact(
            node.attr, receiver, is_write, is_delete, _location(path, node)
        )

    def _receiver_role(
        self, scope: MethodScope, func: ast.expr, method: str | None
    ) -> tuple[ReceiverRole, str | None]:
        """Classify the receiver of a call and return the FQN it resolves to.

        A bare-name call (``Order(...)``, ``helper(...)``) has no receiver, so its
        role is :attr:`ReceiverRole.UNKNOWN`. Otherwise the receiver is the object
        the method is called on. The catalog classifies it only when the source
        makes it recognizable. A plain variable stays unknown.
        """
        if not isinstance(func, ast.Attribute):
            return ReceiverRole.UNKNOWN, None

        receiver = func.value
        receiver_fqn = scope.resolve(receiver)
        if not self._receiver_recognized(scope, receiver, receiver_fqn):
            return ReceiverRole.UNKNOWN, receiver_fqn

        if self._is_unit_of_work(scope, receiver, receiver_fqn):
            return ReceiverRole.UNIT_OF_WORK, receiver_fqn
        if method == RAISE_METHOD:
            return ReceiverRole.RAISE_, receiver_fqn
        if method in _QUERY_METHODS:
            return ReceiverRole.REPOSITORY_QUERY, receiver_fqn
        return ReceiverRole.UNKNOWN, receiver_fqn

    def _receiver_recognized(
        self, scope: MethodScope, receiver: ast.expr, receiver_fqn: str | None
    ) -> bool:
        """Return whether the source makes a receiver recognizable.

        A receiver is recognizable in three cases:

        - The whole chain resolves, through a module-level name or a name that a
          method-local import bound earlier in the body.
        - The receiver is a name or attribute chain rooted at ``self``.
        - The receiver constructs a domain element or the Unit of Work
          (``UnitOfWork().commit()``).

        A chain rooted at a local variable (``repo``, ``repo.query``) needs
        dataflow and is not recognizable. An arbitrary call result
        (``get_repo().filter(...)``) is not recognizable either. It tells less
        about the receiver than a variable does.
        """
        if receiver_fqn is not None:
            return True
        root = _root_name(receiver)
        if root is not None:
            # A chain whose root the scope knows has already resolved above, so
            # only ``self`` is left to recognize here.
            return root == "self"
        # A receiver that is a call has no root name. An arbitrary call result
        # stays unknown and is never tagged as a query.
        if isinstance(receiver, ast.Call):
            callee = scope.resolve(receiver.func)
            return callee is not None and (
                callee == _UNIT_OF_WORK_FQN or self._resolver.is_domain_element(callee)
            )
        return False

    def _is_unit_of_work(
        self, scope: MethodScope, receiver: ast.expr, receiver_fqn: str | None
    ) -> bool:
        """Return whether a recognized receiver is the Unit of Work.

        A ``uow`` held in a local variable fails recognition and never reaches
        this check.
        """
        if receiver_fqn == _UNIT_OF_WORK_FQN:
            return True
        if isinstance(receiver, ast.Call):
            return scope.resolve(receiver.func) == _UNIT_OF_WORK_FQN
        return False

    def _call_fields(
        self, scope: MethodScope, node: ast.Call, include_q: bool
    ) -> tuple[tuple[str, ...], bool]:
        """Return the field names a call passes and whether it passes ``**kwargs``.

        A caller sets ``include_q`` for a call on the query surface (``find``,
        ``filter`` and the rest), where a positional ``Q(field=...)`` names a
        query field. A ``Q`` held in a variable, or combined with ``&`` or ``|``,
        adds nothing, because it is no ``ast.Call`` on ``Q``.
        """
        names, dynamic = _keyword_fields(node)
        if not include_q:
            return names, dynamic
        collected = list(names)
        for arg in node.args:
            if not isinstance(arg, ast.Call):
                continue
            if scope.resolve(arg.func) != _Q_FQN:
                continue
            q_names, q_dynamic = _keyword_fields(arg)
            dynamic = dynamic or q_dynamic
            for name in q_names:
                if name not in collected:
                    collected.append(name)
        return tuple(collected), dynamic


class _FactWalker:
    """Walk the expressions of one method body and collect its facts.

    The walk stops at a nested function, lambda or class, whose facts belong to
    that scope.

    Args:
        record_call: Receives each call node.
        attribute_fact: Builds the fact for an attribute read or write.
        attributes: List the walker appends each attribute fact to.
        record_comparison: Receives each comparison node.
    """

    def __init__(
        self,
        record_call: Callable[[ast.Call], None],
        attribute_fact: Callable[[ast.Attribute], AttributeFact],
        attributes: list[AttributeFact],
        record_comparison: Callable[[ast.Compare], None],
    ) -> None:
        self._record_call = record_call
        self._attribute_fact = attribute_fact
        self._attributes = attributes
        self._record_comparison = record_comparison

    def _visit(self, node: ast.AST, is_callee: bool) -> None:
        if isinstance(node, NESTED_SCOPES):
            # A fact inside a nested function, lambda or class belongs to that
            # scope.
            return
        if isinstance(node, ast.Call):
            self._record_call(node)
            # The callee names a method and is no data access. Its receiver and
            # the arguments still carry their own facts.
            self._visit(node.func, True)
            for arg in node.args:
                self._visit(arg, False)
            for keyword in node.keywords:
                self._visit(keyword.value, False)
            return
        if isinstance(node, ast.Attribute):
            if not is_callee:
                self._attributes.append(self._attribute_fact(node))
            self._visit(node.value, False)
            return
        if isinstance(node, ast.Compare):
            # The operands still carry their own attribute and call facts, so
            # the walk descends into them below.
            self._record_comparison(node)
        for child in ast.iter_child_nodes(node):
            self._visit(child, False)


#: Comparison operators a comparison fact records, by the text it stores.
_COMPARISON_OPERATORS: dict[type[ast.cmpop], str] = {
    ast.Eq: "==",
    ast.NotEq: "!=",
    ast.In: "in",
    ast.NotIn: "not in",
}

#: Operators whose operand is a container literal rather than a single value.
_MEMBERSHIP_OPERATORS = frozenset({"in", "not in"})


def _record_comparison(
    scope: MethodScope,
    path: str | None,
    comparisons: list[ComparisonFact],
    node: ast.Compare,
) -> None:
    """Append a comparison fact for each recognized adjacent pair of a chain."""
    left = node.left
    for op, right in zip(node.ops, node.comparators, strict=True):
        operator = _COMPARISON_OPERATORS.get(type(op))
        if operator is not None:
            fact = _comparison_fact(scope, path, operator, left, right)
            if fact is not None:
                comparisons.append(fact)
        left = right


def _comparison_fact(
    scope: MethodScope,
    path: str | None,
    operator: str,
    left: ast.expr,
    right: ast.expr,
) -> ComparisonFact | None:
    """Return the fact for one pair, or ``None`` when the pair is not recognized.

    For ``==`` and ``!=`` the attribute may sit on either side, and the left side
    is tried first. For ``in`` and ``not in`` it must sit on the left.
    """
    sides = [(left, right)]
    if operator not in _MEMBERSHIP_OPERATORS:
        sides.append((right, left))
    for attribute, other in sides:
        if not isinstance(attribute, ast.Attribute):
            continue
        operands, complete = _comparison_operands(scope, operator, other)
        if operands:
            receiver = (
                attribute.value.id if isinstance(attribute.value, ast.Name) else None
            )
            return ComparisonFact(
                attribute.attr,
                receiver,
                operator,
                operands,
                _location(path, attribute),
                complete,
                receiver is not None and scope.rebinds(attribute),
            )
    return None


def _comparison_operands(
    scope: MethodScope, operator: str, node: ast.expr
) -> tuple[tuple[str | int | ValueRef, ...], bool]:
    """Return the recognized values of an operand and whether every item is recognized."""
    if operator not in _MEMBERSHIP_OPERATORS:
        value = _scalar_operand(scope, node)
        return ((), False) if value is None else ((value,), True)
    if not isinstance(node, ast.List | ast.Tuple | ast.Set):
        return (), False
    items = [_scalar_operand(scope, item) for item in node.elts]
    operands = tuple(item for item in items if item is not None)
    return operands, len(operands) == len(items)


def _scalar_operand(scope: MethodScope, node: ast.expr) -> str | int | ValueRef | None:
    """Return a ``str`` or ``int`` literal or a ``.value`` reference, or ``None``.

    A ``-`` before an ``int`` literal gives the negative ``int``.
    """
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.USub)
        and isinstance(node.operand, ast.Constant)
    ):
        value = _literal(node.operand)
        return -value if isinstance(value, int) else None
    if isinstance(node, ast.Constant):
        return _literal(node)
    if (
        isinstance(node, ast.Attribute)
        and node.attr == "value"
        and isinstance(node.value, ast.Attribute)
        and _is_dotted_name(node.value)
    ):
        # ``resolve`` answers a parameter or an assigned name from the module.
        shadowed = scope.binds_locally(node.value)
        return ValueRef(None if shadowed else scope.resolve(node.value))
    return None


def _literal(node: ast.Constant) -> str | int | None:
    value = node.value
    # ``True`` is an ``int``, so ``bool`` is excluded first.
    if isinstance(value, bool) or not isinstance(value, str | int):
        return None
    return value


def _is_dotted_name(node: ast.expr) -> bool:
    """Return whether ``node`` is a name or a chain of attributes on a name."""
    while isinstance(node, ast.Attribute):
        node = node.value
    return isinstance(node, ast.Name)


def _keyword_fields(node: ast.Call) -> tuple[tuple[str, ...], bool]:
    """Return the keyword field names of a call and whether it passes ``**kwargs``.

    A ``**filters`` argument has no name and marks the call dynamic, so no field
    set is invented for it.
    """
    names: list[str] = []
    dynamic = False
    for keyword in node.keywords:
        if keyword.arg is None:
            dynamic = True
        else:
            names.append(keyword.arg)
    return tuple(names), dynamic


def _callee_name(func: ast.expr) -> str | None:
    """Return the method or function name of a callee, or ``None`` when computed."""
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def _receiver_name(func: ast.expr) -> str | None:
    """Return the receiver name of ``name.method(...)``, or ``None``."""
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return func.value.id
    return None


def _root_name(node: ast.expr) -> str | None:
    """Return the base name of a name or attribute chain, or ``None``.

    The base of ``self._dao`` is ``self``. For a chain whose base is not a plain
    name, such as a call result or a subscript, the function returns ``None``.
    """
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _location(path: str | None, node: ast.AST) -> SourceLocation:
    return SourceLocation(
        path, getattr(node, "lineno", 0), getattr(node, "col_offset", 0)
    )


def _position(
    fact: CallFact | AttributeFact | ConstructionFact | ComparisonFact,
) -> tuple[int, int]:
    return (fact.location.line, fact.location.col)
