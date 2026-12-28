"""Name and symbol resolution over a domain's parsed sources.

:class:`SymbolResolver` is the third layer of the behavioral analysis that
``protean check`` runs. :class:`~protean.ir.analysis.source_provider.SourceProvider`
returns the parsed module trees. The resolver maps a name at a use site in one of
those trees to its fully qualified name (FQN). Where the source does not
determine the FQN statically, it returns ``None``.

Internal API. Nothing here is re-exported from ``protean`` or ``protean.ir``.

Unresolved names
----------------

Each method has one answer for "unknown". :meth:`resolve` returns ``None``. A
symbol table leaves the key out. A predicate returns ``False`` for an FQN that
names nothing. The resolver leaves a use site unresolved unless it resolves
to exactly one FQN. A wrong FQN makes a later check report a false positive. A
miss does not.

Per-module symbol table
-----------------------

:meth:`resolve` reads a ``name -> FQN`` table built once per module from its
module-level bindings, with aliases:

- ``import a.b.c`` binds ``a`` to ``a``, as Python does. Code at the use site
  reaches the rest (``a.b.c.Thing``) through attribute access.

- ``import a.b.c as w`` binds ``w`` to ``a.b.c``.

- ``from a.b import c`` binds ``c`` to ``a.b.c``, and ``... as d`` binds ``d``.

- A relative import (``from . import x``, ``from ..p import y``) is anchored on
  the module's package, computed from its origin. For an ``__init__`` file the
  module name is the package. Otherwise the package is the module name without
  its last segment. From that package, the import goes up ``level - 1``
  packages, by Python's own rule. Its names stay unresolved when it goes above
  the top-level package. An unknown package leaves them unresolved too.

- A module-level ``class``, ``def`` or ``async def`` binds its name to
  ``<module>.<name>``.

The resolver reads only the module's top-level statements. A name bound only
inside a conditional or a function body is absent from the table.
:meth:`resolve` returns ``None`` for it. A ``*`` import binds no name, and a
relative import that goes above the top-level package binds none. :meth:`resolve`
and :meth:`symbols` answer from module-level bindings only. Method-local imports
are read only through a :class:`MethodScope`.

Shadowing
---------

The resolver builds the table in one pass over the top-level statements. A name
bound more than once takes its last binding. Python binds a module-level name the
same way at runtime. A
``class`` or ``def`` after a same-named import shadows the import, and an import
after a same-named definition shadows the definition. A module-level assignment
(``x = ...``, ``x: T = ...``, ``x += ...``) rebinds its target to a value this
static table cannot follow. The assignment removes that name, and the name then
resolves to ``None``, a miss in place of a stale FQN. Attribute and subscript
targets (``a.b = ...``) rebind no module name.

Use-site resolution
-------------------

:meth:`resolve` takes a module name and an expression node:

- An ``ast.Name`` is looked up in the table.
- An ``ast.Attribute`` chain (``mixins.handle``, ``pkg.Thing``) resolves through
  its root ``ast.Name``, with the trailing segments appended to the root's FQN.
- Anything else, such as a call result, a subscript or ``self.x`` (its root
  ``self`` is never in the table), is ``None``.

Method-local imports
--------------------

:meth:`SymbolResolver.method_scope` reads the ``import`` and ``from ... import``
statements inside one method body. The returned :class:`MethodScope` resolves the
use sites in that body:

- An import anywhere in the body counts, including inside ``if``, ``try``,
  ``with``, ``for`` and ``while``. One inside a nested ``def``, ``async def``,
  ``lambda`` or ``class`` binds nothing for the method.
- A name a method-local import binds resolves to that import's FQN for a use
  after the first such import, by ``(line, col)``. A use at or before that
  import resolves to ``None``. Python treats the name as local for the whole
  function, unless the method declares it ``global``. The module binding would
  therefore be wrong at that use.
- A method-local binding shadows a module-level binding of the same name.
- Method-local imports that give a name different FQNs leave it ``None``.
  So does a relative import that escapes the top-level package, a ``global`` or
  ``nonlocal`` declaration of the name, and any other binding of the name in the
  body (an assignment, a ``for``/``with``/``except`` target, a walrus, a ``del``,
  a nested ``def`` or ``class``, a ``nonlocal`` rebinding from a nested ``def``,
  a walrus in a nested scope's decorators, defaults or bases). Imports that all
  give it the same FQN still bind it.
- A parameter of the same name leaves it ``None`` too, unless the first import
  of the name is a statement of the body itself, outside any ``if``, ``try``,
  loop or ``with``. That import always runs. It replaces the argument for every
  later use.
- A comprehension's own ``for`` targets bind only inside that comprehension, as
  Python scopes them. They do not rebind the method's name. Inside the
  comprehension's own scope, a lambda body there included, a use of a target's
  name resolves to ``None``. That holds even when an import binds the name. The
  name's value there is an element of the iterable. The outermost iterable runs in the
  scope enclosing the comprehension, so a use there keeps the import. A later
  ``for`` iterable, an ``if`` condition and the element run in the
  comprehension's scope. A nested comprehension shadows the name only inside
  itself. A walrus inside a comprehension still rebinds the method's name. List,
  set and dict comprehensions, generator expressions and ``async for``
  comprehensions all follow these rules.
- Outside such a comprehension, a name no method-local import binds resolves
  through the module table.

Classification predicates
-------------------------

Given a resolved FQN, :meth:`is_framework_symbol` returns whether it names
Protean itself, and :meth:`is_domain_element` whether it names a registered
element. The resolver snapshots the element set from the domain registry on
first use, to match the one-resolver-per-build lifetime of the other layers. An
element registered after that first query is invisible to it.

Contracts
---------

- **Fail open.** A module with no source, or one that does not parse, yields an
  empty table, and :meth:`resolve` over it returns ``None``. No lookup raises for
  a missing or unparseable module.

- **Source as written.** The resolver builds the table from the AST and imports
  no module. The table never depends on what the import system would load at
  runtime.

- **Deterministic.** Two resolvers over the same source produce the same table
  and the same answers.

- **Single-threaded.** One resolver serves one build. It shares that build's
  provider. Give each thread its own resolver, as with the other layers.
"""

from __future__ import annotations

import ast
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from protean.ir.analysis.source_provider import SourceProvider

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.ir.analysis.element_index import FunctionNode

#: Module-level statements that bind their own name to ``<module>.<name>``.
_DEF_NODES = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)

#: Scopes a walk of one method body does not enter. A name bound or a call made
#: inside one of these belongs to that nested callable.
NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)

#: Expressions that open a scope of their own for their ``for`` targets. Python
#: evaluates only the outermost iterable in the enclosing scope.
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)

#: A ``(line, col)`` source position, as the AST records it on a node.
_Position = tuple[int, int]


@dataclass(frozen=True, slots=True)
class _LocalBinding:
    """A name bound by a method-local import.

    ``position`` is that of the first import that binds it. ``fqn`` is ``None``
    when the method's bindings of the name disagree or cannot be resolved.
    """

    position: _Position
    fqn: str | None


@dataclass(slots=True)
class _MethodWalk:
    """What one walk of a method body records, before rebindings are applied."""

    bindings: dict[str, _LocalBinding] = field(default_factory=dict)
    # Names bound in the body other than by an import.
    rebound: set[str] = field(default_factory=set)
    # Positions of name uses inside a comprehension that binds the name.
    shadowed: set[_Position] = field(default_factory=set)
    # Names whose first import is a statement of the body itself: it always
    # runs before any later use, so it replaces a parameter of that name.
    always_run: dict[str, _Position] = field(default_factory=dict)
    # Names the body makes local to the method: every ``rebound`` name other
    # than one only a ``global`` declaration names, and each name a bare
    # annotation (``h: int``) declares.
    local: set[str] = field(default_factory=set)


class MethodScope:
    """Resolve use sites in one method body, method-local imports included.

    Built by :meth:`SymbolResolver.method_scope`. A name with no method-local
    import resolves as :meth:`SymbolResolver.resolve` resolves it. Inside a
    comprehension that binds the name as a target, it resolves to ``None``.
    """

    def __init__(
        self,
        resolver: SymbolResolver,
        module: str,
        bindings: dict[str, _LocalBinding],
        shadowed: frozenset[_Position],
        parameters: frozenset[str] = frozenset(),
        rebound: frozenset[str] = frozenset(),
    ) -> None:
        self._resolver = resolver
        self._module = module
        self._bindings = bindings
        # Positions of name uses inside a comprehension that binds the name as
        # one of its own targets.
        self._shadowed = shadowed
        self._parameters = parameters
        # Names the body makes local other than by an import.
        self._rebound = rebound

    def binds_locally(self, node: ast.expr) -> bool:
        """Return whether the method binds the root name of ``node`` other than by an import.

        A parameter binds a name, and so does every body binding that
        :meth:`rebinds` counts outside a comprehension. A ``global`` declaration
        alone binds nothing, because the name still refers to the module's own
        value. :meth:`resolve` still answers a bound name from the module table,
        so a caller that needs the module's own function checks this first.
        """
        root = _root_name(node)
        return isinstance(root, ast.Name) and (
            root.id in self._parameters or root.id in self._rebound
        )

    def rebinds(self, node: ast.expr) -> bool:
        """Return whether the body rebinds the root name of ``node`` at that use.

        For example, an import, an assignment, a ``for``, ``with`` or ``except``
        target, a walrus, a ``del``, a nested ``def`` or ``class``, a bare
        annotation, or a ``nonlocal`` declaration anywhere in the body rebinds a
        name. So does a
        comprehension that binds the name as a target, for a use inside it. A
        parameter and a ``global`` declaration alone do not count.
        """
        root = _root_name(node)
        return isinstance(root, ast.Name) and (
            root.id in self._rebound
            or root.id in self._bindings
            or _position_of(root) in self._shadowed
        )

    def resolve(self, node: ast.expr) -> str | None:
        """Return the FQN that a use-site expression in this method names, or ``None``.

        Accepts the same shapes as :meth:`SymbolResolver.resolve`.
        """
        parts = _dotted_parts(node)
        if parts is None or _position_of(_root_name(node)) in self._shadowed:
            return None
        binding = self._bindings.get(parts[0])
        if binding is None:
            return self._resolver.resolve(self._module, node)
        if binding.fqn is None or _position_of(node) <= binding.position:
            return None
        return ".".join([binding.fqn, *parts[1:]])


class SymbolResolver:
    """Resolve a use-site name to its fully qualified name over parsed sources.

    One resolver serves one :class:`~protean.ir.builder.IRBuilder` and shares
    that builder's provider, so a module a rule already read is not parsed
    again. The resolver builds a module's symbol table once, on the first lookup
    in that module. A build that never looks a name up builds no table.

    Args:
        domain: The domain whose registry :meth:`is_domain_element` reads.
        provider: The source provider to share. A new one over *domain* when
            omitted.
    """

    def __init__(self, domain: Domain, provider: SourceProvider | None = None) -> None:
        self._domain = domain
        self._provider = provider if provider is not None else SourceProvider(domain)
        # Module name -> its ``name -> FQN`` table. An unresolvable or
        # unparseable module is recorded as an empty table so it is attempted
        # exactly once.
        self._tables: dict[str, dict[str, str]] = {}
        # The registered-element FQN set, snapshotted on first use.
        self._element_fqns: frozenset[str] | None = None

    def resolve(self, module: str, node: ast.expr) -> str | None:
        """Return the FQN that a use-site expression names in ``module``, or ``None``.

        ``node`` is an ``ast.Name`` or an ``ast.Attribute`` chain rooted at a
        name. The method returns ``None`` for every other shape and for a root
        missing from the module's symbol table.
        """
        parts = _dotted_parts(node)
        if parts is None:
            return None
        root = self.symbols(module).get(parts[0])
        if root is None:
            return None
        return ".".join([root, *parts[1:]])

    def symbols(self, module: str) -> dict[str, str]:
        """Return the ``name -> FQN`` table for ``module``, built once and cached.

        The table is empty when the module has no source or does not parse. The
        returned mapping is the resolver's own cache. Callers must not mutate
        the mapping.
        """
        table = self._tables.get(module)
        if table is None:
            table = self._build_table(module)
            self._tables[module] = table
        return table

    def method_scope(self, module: str, method: FunctionNode) -> MethodScope:
        """Return the scope that resolves use sites in ``method``, a body in ``module``.

        Reads the imports written in the method body, outside any nested scope.
        The module's own table stays unchanged, so :meth:`resolve` and
        :meth:`symbols` still answer from module-level bindings only.
        """
        walk = _MethodWalk()
        self._walk_method_body(walk, module, method)
        bindings = walk.bindings
        for name in _parameter_names(method) & bindings.keys():
            if walk.always_run.get(name) != bindings[name].position:
                # The first import may not run, so a use after it can still see
                # the argument the caller passed.
                walk.rebound.add(name)
        for name in walk.rebound & bindings.keys():
            # The name is also bound to a value this static scope cannot follow,
            # so no single FQN is right for every use after the import.
            bindings[name] = _LocalBinding(bindings[name].position, None)
        return MethodScope(
            self,
            module,
            bindings,
            frozenset(walk.shadowed),
            frozenset(_parameter_names(method)),
            frozenset(walk.local),
        )

    def _walk_method_body(
        self, walk: _MethodWalk, module: str, method: FunctionNode
    ) -> None:
        """Record into ``walk`` what ``method``'s body binds, outside nested scopes."""
        top_level = {id(statement) for statement in method.body}
        # Each entry carries the names the comprehensions around it bind as
        # targets, which a use there must not read as the method's binding.
        no_shadow: frozenset[str] = frozenset()
        stack: list[tuple[ast.AST, frozenset[str]]] = [
            (statement, no_shadow) for statement in reversed(method.body)
        ]
        while stack:
            node, shadow = stack.pop()
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                self._record_local_import(walk, module, node, id(node) in top_level)
                continue
            if isinstance(node, COMPREHENSIONS):
                stack.extend(_comprehension_parts(node, shadow))
                continue
            walk.shadowed.update(_shadowed_loads(node, shadow))
            names = _rebinding_names(node)
            walk.rebound.update(names)
            if not isinstance(node, ast.Global):
                walk.local.update(names)
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                walk.local.add(node.target.id)
            stack.extend((part, shadow) for part in _parts_in_method_scope(node))

    def _record_local_import(
        self,
        walk: _MethodWalk,
        module: str,
        node: ast.Import | ast.ImportFrom,
        is_top_level: bool,
    ) -> None:
        """Record one method-local import, and whether it always runs."""
        self._bind_local_import(walk.bindings, module, node)
        if is_top_level:
            for name in _imported_names(node):
                walk.always_run.setdefault(name, _position_of(node))

    def _bind_local_import(
        self,
        bindings: dict[str, _LocalBinding],
        module: str,
        node: ast.Import | ast.ImportFrom,
    ) -> None:
        """Merge one method-local import statement into ``bindings``."""
        table: dict[str, str] = {}
        if isinstance(node, ast.Import):
            self._bind_import(table, node)
        else:
            self._bind_import_from(table, module, node)
        here = _position_of(node)
        for name in _imported_names(node):
            # A name the import binds but the table lacks came from a relative
            # import that escaped: it is still local, with no FQN.
            fqn = table.get(name)
            position = here
            existing = bindings.get(name)
            if existing is not None:
                position = min(here, existing.position)
                if existing.fqn != fqn:
                    fqn = None
            bindings[name] = _LocalBinding(position, fqn)

    @staticmethod
    def is_framework_symbol(fqn: str) -> bool:
        """Return whether ``fqn`` is ``protean`` or a name under it.

        A name that resolved to ``None`` is not an FQN and is neither a
        framework symbol nor a domain element.
        """
        return fqn == "protean" or fqn.startswith("protean.")

    def is_domain_element(self, fqn: str) -> bool:
        """Return whether ``fqn`` names a class registered as a domain element.

        The match is against the FQNs the registry recorded for non-internal
        elements (``module.__qualname__`` at registration time). The match
        leaves out framework internals, because they are Protean's own
        machinery. The element index leaves them untagged for the same reason.
        """
        if self._element_fqns is None:
            self._element_fqns = _registered_element_fqns(self._domain)
        return fqn in self._element_fqns

    def _build_table(self, module: str) -> dict[str, str]:
        """Build ``module``'s symbol table from its top-level statements."""
        tree = self._provider.tree(module)
        if tree is None:
            return {}

        table: dict[str, str] = {}
        # The table keeps the last binding of a name in source order, as Python
        # does for a module-level name at runtime. An assignment removes the name,
        # because its new value cannot be followed statically and a stale FQN
        # would be a wrong answer.
        for statement in tree.body:
            if isinstance(statement, ast.Import):
                self._bind_import(table, statement)
            elif isinstance(statement, ast.ImportFrom):
                self._bind_import_from(table, module, statement)
            elif isinstance(statement, _DEF_NODES):
                table[statement.name] = f"{module}.{statement.name}"
            else:
                _unbind_assignments(table, statement)
        return table

    @staticmethod
    def _bind_import(table: dict[str, str], node: ast.Import) -> None:
        for alias in node.names:
            if alias.asname:
                table[alias.asname] = alias.name
            else:
                # ``import a.b.c`` binds the top name ``a``. The use site
                # reaches the rest through attribute access on it.
                top = alias.name.split(".", 1)[0]
                table[top] = top

    def _bind_import_from(
        self, table: dict[str, str], module: str, node: ast.ImportFrom
    ) -> None:
        # An absolute import always carries a module, so ``None`` comes only from
        # a relative import that escaped the top-level package or whose package
        # is unknown: leave every name it would bind unresolved.
        base = self._resolve_relative(module, node) if node.level else node.module
        if base is None:
            return
        for alias in node.names:
            if alias.name == "*":
                # A star import binds no single name to resolve.
                continue
            bound = alias.asname or alias.name
            table[bound] = f"{base}.{alias.name}"

    def _resolve_relative(self, module: str, node: ast.ImportFrom) -> str | None:
        """Return the absolute module a relative ``from`` import reads from.

        Returns ``None`` when the import goes above the top-level package or
        the anchoring package cannot be formed.
        """
        package = self._package_of(module)
        # CPython resolves a relative name with ``package.rsplit('.', level - 1)``.
        # Too few parts means the import goes above the top-level package.
        bits = package.rsplit(".", node.level - 1)
        if len(bits) < node.level or not bits[0]:
            return None
        base = bits[0]
        return f"{base}.{node.module}" if node.module else base

    def _package_of(self, module: str) -> str:
        """Return the package that anchors a relative import in ``module``.

        A top-level module gets ``""``. It cannot anchor a relative import.
        """
        origin = self._provider.origin(module)
        if origin is not None and _is_package_init(origin):
            return module
        return module.rpartition(".")[0]


def _dotted_parts(node: ast.expr) -> list[str] | None:
    """Return the dotted segments of a name or attribute chain, root first.

    ``Order`` -> ``["Order"]``, ``pkg.a.Thing`` -> ``["pkg", "a", "Thing"]``.
    The function returns ``None`` for a chain whose root is not a plain
    ``ast.Name``, such as a call, a subscript or a literal. Such a chain never
    reaches the table.
    """
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    parts.reverse()
    return parts


def _unbind_assignments(table: dict[str, str], statement: ast.stmt) -> None:
    """Drop each table name that a module-level assignment rebinds.

    ``x = ...``, ``x: T = ...``, ``x += ...`` and unpacking assignments rebind
    ``x``. The static table cannot follow the new value. The function removes
    the FQN that a prior import or definition left for ``x``. ``x`` then resolves
    to ``None``, a miss. An attribute or subscript target (``a.b = ...``) rebinds
    no module name. A bare annotation (``x: int`` with no value) binds nothing.
    The table keeps the name in both cases.
    """
    if isinstance(statement, ast.Assign):
        targets: list[ast.expr] = statement.targets
    elif isinstance(statement, ast.AugAssign) or (
        isinstance(statement, ast.AnnAssign) and statement.value is not None
    ):
        targets = [statement.target]
    else:
        return
    for target in targets:
        for name in _assigned_names(target):
            table.pop(name, None)


def _assigned_names(target: ast.expr) -> list[str]:
    """Return the plain names an assignment target binds, recursing into unpacking.

    ``x`` -> ``["x"]``, ``a, *b`` -> ``["a", "b"]``. Attribute and subscript
    targets bind no module name and add nothing.
    """
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, ast.Starred):
        return _assigned_names(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        names: list[str] = []
        for element in target.elts:
            names.extend(_assigned_names(element))
        return names
    return []


def _imported_names(node: ast.Import | ast.ImportFrom) -> list[str]:
    """Return the names an import statement binds in the scope it runs in.

    The compiler rejects a ``*`` import inside a function, but ``ast.parse``
    accepts one. It yields the name ``*``, which never matches a use-site root.
    """
    names: list[str] = []
    for alias in node.names:
        if alias.asname:
            names.append(alias.asname)
        elif isinstance(node, ast.Import):
            names.append(alias.name.split(".", 1)[0])
        else:
            names.append(alias.name)
    return names


def _bound_names(node: ast.AST) -> list[str]:
    """Return the plain names one node binds other than by an import.

    Assignments of every kind, ``for`` and ``with`` targets, a walrus and a
    ``del`` all bind through a ``Store`` or ``Del`` name node. A comprehension's
    ``for`` targets never reach this function: :func:`_comprehension_parts`
    leaves them out of the method walk, because they bind only inside the
    comprehension. A walrus inside a comprehension still reaches it and binds
    the method's name.
    """
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.Name):
        return [node.id] if isinstance(node.ctx, (ast.Store, ast.Del)) else []
    if isinstance(node, ast.ExceptHandler):
        return [node.name] if node.name else []
    if isinstance(node, (ast.MatchAs, ast.MatchStar)):
        return [node.name] if node.name else []
    if isinstance(node, ast.MatchMapping):
        return [node.rest] if node.rest else []
    return []


def _rebinding_names(node: ast.AST) -> list[str]:
    """Return the names one non-import node in a method body binds for the method.

    A ``global`` or ``nonlocal`` declaration counts as a binding. With that
    declaration in place, an import of the name rebinds the outer name. A use on
    a path that skips the import then sees the outer value. A ``nonlocal``
    declaration inside a nested scope counts too.
    """
    names = _bound_names(node)
    if isinstance(node, (ast.Global, ast.Nonlocal)):
        names.extend(node.names)
    if isinstance(node, NESTED_SCOPES):
        names.extend(_nonlocal_names(node))
    return names


def names_bound_by(statement: ast.stmt) -> set[str]:
    """Return the names one statement binds in the scope it runs in.

    The result counts every binding the statement makes at any depth outside a
    nested function, lambda, class body or comprehension: an assignment, a
    ``for``, ``with`` or ``except`` target, a ``match`` capture, a walrus, a
    ``del``, an import, and a ``def`` or ``class``. A walrus inside a
    comprehension counts, and a comprehension's own target does not. A ``*``
    import yields the name ``*``. A bare annotation (``x: int``) and a
    ``global`` or ``nonlocal`` declaration yield nothing.
    """
    names: set[str] = set()
    for node in _nodes_in_scope(statement):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update(_imported_names(node))
        else:
            names.update(_bound_names(node))
    return names


def names_def_use_cannot_follow(method: FunctionNode) -> set[str]:
    """Return the names whose def-use can leave out a value ``method``'s body gives them.

    :mod:`~protean.ir.analysis.dataflow` holds no definition for a name that an
    import, an ``except ... as``, a ``match`` capture, a nested ``def`` or
    ``class``, a ``type`` statement, or a walrus inside a comprehension binds.
    It holds none for a binding through ``global`` or ``nonlocal`` in another
    function either. After a walrus that may not run, it leaves out the earlier
    value.
    The result counts every such name, and each ``global`` or ``nonlocal``
    declaration, wherever the body binds or declares it.
    """
    names: set[str] = set()
    for statement in method.body:
        for node in _nodes_in_scope(statement):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names.update(_imported_names(node))
            elif isinstance(node, ast.NamedExpr):
                names.add(node.target.id)
            elif isinstance(node, ast.TypeAlias):
                names.add(node.name.id)
            elif not isinstance(node, ast.Name):
                names.update(_rebinding_names(node))
    return names


def last_definitions(body: list[ast.stmt]) -> dict[str, ast.stmt]:
    """Return name -> the import, ``def`` or ``class`` of ``body`` that gives its final value.

    A name is left out when a later statement of ``body`` can bind it in another
    way, such as an assignment, an ``if`` or ``try`` with a binding inside, or a
    ``*`` import.
    """
    found: dict[str, ast.stmt] = {}
    for statement in body:
        bound = names_bound_by(statement)
        if "*" in bound:
            found.clear()
        for name in bound:
            found.pop(name, None)
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            found.update(dict.fromkeys(bound - {"*"}, statement))
        elif isinstance(statement, _DEF_NODES):
            found[statement.name] = statement
    return found


def names_rebound_through_global(tree: ast.Module) -> set[str]:
    """Return the module names a function or class body rebinds under ``global``.

    A body counts when it declares a name ``global`` and also binds it, as
    :func:`names_bound_by` counts a binding. Running that body changes the
    module's value of the name.
    """
    names: set[str] = set()
    for scope in ast.walk(tree):
        if not isinstance(scope, _DEF_NODES):
            continue
        declared: set[str] = set()
        bound: set[str] = set()
        for statement in scope.body:
            bound |= names_bound_by(statement)
            for node in _nodes_in_scope(statement):
                if isinstance(node, ast.Global):
                    declared.update(node.names)
        names |= declared & bound
    return names


def _nodes_in_scope(statement: ast.stmt) -> Iterator[ast.AST]:
    """Yield the nodes of ``statement`` that run in the scope the statement runs in.

    The walk yields a nested function, lambda, class or import node but not its
    body, and it leaves out a comprehension's own targets.
    """
    stack: list[ast.AST] = [statement]
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(node, COMPREHENSIONS):
            stack.extend(part for part, _ in _comprehension_parts(node, frozenset()))
        else:
            stack.extend(_parts_in_method_scope(node))


def _parts_in_method_scope(node: ast.AST) -> list[ast.AST]:
    """Return the child nodes of ``node`` that run in the method's own scope.

    For an ordinary node, the function returns all children. For a nested scope
    node, it returns only the parts evaluated where the node is defined. A walrus
    in those parts binds the method's name. For an annotated assignment, it never
    returns the annotation. Python does not evaluate the annotation of a local
    variable. A plain-name target with no value (``x: int``) is left out too.
    Nothing is bound to it at runtime. An attribute or subscript target is still
    evaluated, so a walrus inside it binds the method's name.
    """
    if isinstance(node, NESTED_SCOPES):
        return list(_enclosing_scope_parts(node))
    if isinstance(node, ast.AnnAssign):
        parts: list[ast.AST] = []
        if node.value is not None or not isinstance(node.target, ast.Name):
            parts.append(node.target)
        if node.value is not None:
            parts.append(node.value)
        return parts
    return list(ast.iter_child_nodes(node))


def _comprehension_parts(
    node: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp,
    shadow: frozenset[str],
) -> list[tuple[ast.AST, frozenset[str]]]:
    """Return the parts of a comprehension to walk, each with its shadowed names.

    The outermost iterable runs in the enclosing scope, under ``shadow``. Every
    other part runs in the comprehension's own scope, where its target names
    shadow the method's too. A target binds no name for the method. Only its
    evaluated parts are returned: the object and index of an attribute or
    subscript target. A plain name is never returned.
    """
    targets: set[str] = set()
    for generator in node.generators:
        targets.update(_assigned_names(generator.target))
    inner = shadow | targets
    parts: list[tuple[ast.AST, frozenset[str]]] = [(node.generators[0].iter, shadow)]
    for index, generator in enumerate(node.generators):
        if index:
            parts.append((generator.iter, inner))
        parts.extend(
            (part, inner) for part in _evaluated_target_parts(generator.target)
        )
        parts.extend((condition, inner) for condition in generator.ifs)
    if isinstance(node, ast.DictComp):
        parts.append((node.key, inner))
        # From Python 3.15, ``{**d for d in ...}`` leaves ``value`` as None.
        if node.value is not None:
            parts.append((node.value, inner))
    else:
        parts.append((node.elt, inner))
    return parts


def _evaluated_target_parts(target: ast.expr) -> list[ast.expr]:
    """Return the attribute and subscript targets inside a ``for`` target.

    A plain name is left out, because it binds.
    """
    if isinstance(target, ast.Name):
        return []
    if isinstance(target, ast.Starred):
        return _evaluated_target_parts(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        parts: list[ast.expr] = []
        for element in target.elts:
            parts.extend(_evaluated_target_parts(element))
        return parts
    return [target]


def _parameter_names(method: FunctionNode) -> set[str]:
    args = method.args
    params = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    params.extend(arg for arg in (args.vararg, args.kwarg) if arg is not None)
    return {param.arg for param in params}


def definition_expressions(
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda | ast.ClassDef,
) -> list[ast.expr]:
    """Return what the enclosing scope evaluates to define ``node``, in order.

    Annotations are left out: a ``__future__`` import or a newer Python leaves
    them unevaluated, and the node shows neither.
    """
    if isinstance(node, ast.ClassDef):
        keywords = (keyword.value for keyword in node.keywords)
        return [*node.decorator_list, *node.bases, *keywords]
    decorators = [] if isinstance(node, ast.Lambda) else node.decorator_list
    kw_defaults = (default for default in node.args.kw_defaults if default is not None)
    return [*decorators, *node.args.defaults, *kw_defaults]


def _enclosing_scope_parts(
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda | ast.ClassDef,
) -> list[ast.expr]:
    """Return the parts of a nested scope node that run in the scope enclosing it."""
    parts = definition_expressions(node)
    if isinstance(node, (ast.ClassDef, ast.Lambda)):
        return parts
    args = node.args
    every_arg = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    every_arg.extend(arg for arg in (args.vararg, args.kwarg) if arg is not None)
    parts.extend(arg.annotation for arg in every_arg if arg.annotation is not None)
    if node.returns is not None:
        parts.append(node.returns)
    return parts


def _nonlocal_names(node: ast.AST) -> list[str]:
    """Return the names a ``nonlocal`` statement anywhere inside ``node`` declares.

    Such a name may be the method's own, rebound from the nested scope. A name
    declared for a scope in between is counted too, which can only cause a
    miss.
    """
    names: list[str] = []
    for inner in ast.walk(node):
        if isinstance(inner, ast.Nonlocal):
            names.extend(inner.names)
    return names


def _shadowed_loads(node: ast.AST, shadow: frozenset[str]) -> list[_Position]:
    """Return the positions where ``node`` reads a ``shadow`` name.

    Inside a nested scope the function counts every read. The method walk never
    enters a lambda body. A lambda in a comprehension's element reads the
    comprehension's target.
    """
    if not shadow:
        return []
    if isinstance(node, NESTED_SCOPES):
        return [_position_of(n) for n in ast.walk(node) if _is_load_of_any(n, shadow)]
    return [_position_of(node)] if _is_load_of_any(node, shadow) else []


def _is_load_of_any(node: ast.AST, names: frozenset[str]) -> bool:
    return (
        isinstance(node, ast.Name)
        and isinstance(node.ctx, ast.Load)
        and node.id in names
    )


def _root_name(node: ast.expr) -> ast.expr:
    while isinstance(node, ast.Attribute):
        node = node.value
    return node


def _position_of(node: ast.AST) -> _Position:
    return (getattr(node, "lineno", 0), getattr(node, "col_offset", 0))


def _is_package_init(origin: str) -> bool:
    return os.path.splitext(os.path.basename(origin))[0] == "__init__"


def _registered_element_fqns(domain: Domain) -> frozenset[str]:
    """Return the FQNs of every non-internal registered element.

    The registry sets ``record.qualname`` to the element's
    ``module.__qualname__`` at registration. The function leaves out internal
    elements, so a use site in framework code is never classified as domain
    code.
    """
    fqns: set[str] = set()
    for records in domain._domain_registry._elements.values():
        for record in records.values():
            if record.internal:
                continue
            fqns.add(record.qualname)
    return frozenset(fqns)
