"""Index the classes and methods in a domain's parsed sources.

The index keys every class that the source provider's package walk reaches by
``(module, qualname)``. It holds each method as its ``ast.FunctionDef`` or
``ast.AsyncFunctionDef`` node, and it tags a method of a registered domain element
with a role. The element's type and the method's decorators decide the role.
Nothing here is re-exported from ``protean`` or ``protean.ir``.

A class is keyed by the qualname Python gives it: the enclosing class names, and
a ``<locals>`` segment for a class defined inside a function
(``build_domain.<locals>.Wallet``). A module can define the same qualname twice.
The index then keeps the first definition in source order, so the answer does
not depend on walk order. Python binds the last of two unconditional
definitions. A common case is ``try: class X(CImpl)`` with ``except ImportError:
class X(PyImpl)``. Neither branch is the correct answer there, and the index takes
the first because it is stable.

``derive_element_class`` rebuilds an element that does not subclass its base with
``type(name, (base,), dict)``, and the rebuild resets ``__qualname__`` to the bare
class name. A registered element written inside a function or another class then
has a module-level qualname, and a module-level class of the same name would
match it. Element lookup therefore matches a bare qualname against every class in
the module whose last name segment equals it. More than one class can match. The
lookup then picks one by the ``co_qualname`` of the element's own functions,
which the rebuild keeps. When that does not single out one class, for example for
an element with no methods of its own, the lookup returns ``None``. A dotted
qualname is matched in full, ``<locals>`` segments included.

The index walks the package first and indexes every module the walk yields. Only
after that does it resolve a registered element's module by name when the module
is outside the package. The provider lets the on-disk walk replace what name
resolution cached. Walking first keeps the index from holding a node from a file
that the provider later replaces. The walk names a module by its path relative to
the parent of the domain root, and name resolution names it from ``sys.path``.
One file can then be indexed twice under two names. The two sets of nodes are
equal in position but are different objects. A rule that joins them must join on
``(module, qualname, lineno)``, because node identity does not match.

- A lookup returns ``None`` for a class with no source, no resolvable module, or
  a qualname that matches no single node. The rule that asked then skips the
  class. A lookup can still raise on an interpreter limit, such as a module
  nested past the recursion limit. The index propagates that error on purpose.
- The nodes belong to the provider's cached trees, and every caller under the
  same module name shares them. A rule that mutates one corrupts every later
  rule's view of that module. The entries that wrap the nodes are frozen. The
  nodes cannot be frozen.
- ``classes()`` and ``methods`` return sorted tuples. ``roles()`` returns a dict
  in method-name order. ``MethodEntry.decorators`` keeps source order, because it
  reports that order.
- One index serves one build, and only the thread that built it queries it. The
  package walk has no guard against concurrent entry, the same as
  :class:`SourceProvider`.
- The index reads the registered-element map once, on the first role query, and
  does not see an element registered after that.

The index reduces each decorator to the last dotted segment of its expression.
``@handle``, ``@mixins.handle`` and ``@handle(OrderPlaced)`` therefore read as
``handle``. ``@on`` is the one alias the index honours, because it is the same
function as ``handle``. The index resolves no other import or alias. A decorator
of the same name from another library reads the same way, and ``@invariant.post``
reads as ``post``. This shallow reduction holds until a later layer adds name
resolution. No shipping rule reads these tags yet, and no rule should depend on
the reduction as intended behavior. The index drops a decorator that does not
reduce to a plain name, such as a subscript or a lambda call.

Two roles come from a public method with no other marker: aggregate behavior and
repository method. The reduction is shallow, so these two roles skip a method
that carries a decorator known to mean something else, such as ``@property``,
``@classmethod`` or ``@invariant.pre``. A wrong tag does more harm than a missing
tag, so the index leaves such a method untagged.
"""

from __future__ import annotations

import ast
import contextlib
from dataclasses import dataclass, field
from enum import StrEnum
from types import CodeType
from typing import TYPE_CHECKING, Any

from typing_extensions import override

from protean.ir.analysis.source_provider import SourceProvider
from protean.utils import DomainObjects

if TYPE_CHECKING:
    from protean.domain import Domain

#: A method node, sync or async. Protean handlers are often ``async def``, and a
#: check that matches only ``ast.FunctionDef`` returns an empty method map for
#: them.
FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef

#: Node kinds that can hold a statement. The walk descends only into these and
#: skips every expression node, which by estimate is about 50 times less work.
#: Recursion then depends on statement nesting, so a long arithmetic expression
#: cannot overflow the stack.
_STATEMENT_NODES = (ast.stmt, ast.excepthandler, ast.match_case)


class MethodRole(StrEnum):
    """Role of a method, derived from the type of its domain element.

    A method carries at most one role. Only a class registered as a domain element
    carries roles, so a method of a helper class has none. Some element types give
    no role to an undecorated method. On those types, a method whose decorators
    name no role has none either.
    """

    COMMAND_HANDLER_METHOD = "COMMAND_HANDLER_METHOD"
    EVENT_HANDLER_METHOD = "EVENT_HANDLER_METHOD"
    PROJECTOR_ON_EVENT = "PROJECTOR_ON_EVENT"
    EVENT_APPLY = "EVENT_APPLY"
    AGGREGATE_BEHAVIOR = "AGGREGATE_BEHAVIOR"
    REPOSITORY_METHOD = "REPOSITORY_METHOD"


@dataclass(frozen=True, slots=True)
class MethodEntry:
    """One method of an indexed class."""

    name: str
    node: FunctionNode
    #: Last dotted segment of each decorator, in source order. A decorator that
    #: does not reduce to a plain name is left out.
    decorators: tuple[str, ...]

    @override
    def __repr__(self) -> str:
        return f"<MethodEntry {self.name} line {self.node.lineno}>"


@dataclass(frozen=True, slots=True)
class ClassEntry:
    """One indexed class, with its methods."""

    module: str
    qualname: str
    node: ast.ClassDef
    _methods: dict[str, MethodEntry] = field(repr=False)

    @property
    def methods(self) -> tuple[MethodEntry, ...]:
        """Methods of the class, sorted by name.

        A method is a function written in the class body, including one under an
        ``if`` or ``try`` in that body. A function nested inside a method, or in a
        class nested inside this one, belongs to that method or class.
        """
        return tuple(self._methods[name] for name in sorted(self._methods))

    def method(self, name: str) -> MethodEntry | None:
        """Return the method called ``name``, or ``None`` when the class has none."""
        return self._methods.get(name)

    @override
    def __repr__(self) -> str:
        return f"<ClassEntry {self.module}:{self.qualname}>"


class ElementIndex:
    """Map the classes and methods of a domain to their source nodes.

    The index walks the package once, on the first query. A build whose rules
    never query it does no work.

    Args:
        domain: Domain whose registry supplies the element types.
        provider: Source provider shared with the
            :class:`~protean.ir.builder.IRBuilder` that owns this index. Defaults
            to a new provider for ``domain``.
    """

    def __init__(self, domain: Domain, provider: SourceProvider | None = None) -> None:
        self._domain = domain
        self._provider = provider if provider is not None else SourceProvider(domain)
        # Holds walked modules and modules resolved on demand. The index stores
        # an empty dict for an unparseable or unresolvable module, so it tries
        # that module once.
        self._modules: dict[str, dict[str, ClassEntry]] = {}
        # ``classes()`` reports only these modules, so its answer does not depend
        # on which elements were resolved on demand first.
        self._package_modules: tuple[str, ...] = ()
        self._walked = False
        self._element_types: dict[type, str] | None = None

    def classes(self) -> tuple[ClassEntry, ...]:
        """Return every class the package walk found, sorted by module then qualname.

        The result includes a class in a helper module that registers no element.
        The provider decides what the walk covers: the domain root's directory and
        its subdirectories at every depth, minus modules that do not parse. The result
        leaves out a class resolved on demand for an element outside the package,
        so it depends on the package alone.
        """
        self._walk_package()
        return tuple(
            self._modules[module][qualname]
            for module in self._package_modules
            for qualname in sorted(self._modules[module])
        )

    def class_node(self, module: str, qualname: str) -> ast.ClassDef | None:
        """Return the ``ast.ClassDef`` for ``qualname`` in ``module``, or ``None``."""
        entry = self.class_entry(module, qualname)
        return entry.node if entry is not None else None

    def class_entry(self, module: str, qualname: str) -> ClassEntry | None:
        """Return the indexed class, or ``None`` when the module or qualname is absent.

        ``qualname`` must match in full, ``<locals>`` segments included. For a
        qualname whose defining function is not in the tree, the method returns
        ``None``. It never returns a class of the same name elsewhere in the
        module.
        """
        return self._module_index(module).get(qualname)

    def methods(self, module: str, qualname: str) -> tuple[MethodEntry, ...]:
        """Return the methods of ``qualname`` in ``module``, sorted by name."""
        entry = self.class_entry(module, qualname)
        return entry.methods if entry is not None else ()

    def element_class_entry(self, cls: type) -> ClassEntry | None:
        """Return the indexed class for a Python class object, or ``None``.

        The lookup uses ``(__module__, __qualname__)``. For a rebuilt element's
        flattened qualname, it uses the fallback the module docstring describes.
        It returns ``None`` when:

        - the class's module has no source (built-in, created at run time, not
          importable),
        - the qualname is not in that module's tree, or
        - the bare qualname matches several classes that the class's own methods
          cannot tell apart.
        """
        # CPython sets ``__qualname__`` to a string at class creation, and code
        # can later reassign ``__module__`` and ``__qualname__`` to any value.
        module = getattr(cls, "__module__", None)
        qualname = getattr(cls, "__qualname__", None)
        if not isinstance(module, str) or not isinstance(qualname, str) or not qualname:
            return None

        index = self._module_index(module)
        if "." in qualname:
            # A dotted qualname was not flattened by a rebuild, so it matches
            # exactly or not at all.
            return index.get(qualname)

        candidates = [
            index[key] for key in sorted(index) if key.rsplit(".", 1)[-1] == qualname
        ]
        if len(candidates) == 1:
            return candidates[0]
        if not candidates:
            return None
        written = _written_qualname(cls)
        return index.get(written) if written is not None else None

    def element_class_node(self, cls: type) -> ast.ClassDef | None:
        """Return the ``ast.ClassDef`` that defines ``cls``, or ``None``."""
        entry = self.element_class_entry(cls)
        return entry.node if entry is not None else None

    def element_methods(self, cls: type) -> tuple[MethodEntry, ...]:
        """Return the methods written in the body of ``cls``, sorted by name."""
        entry = self.element_class_entry(cls)
        return entry.methods if entry is not None else ()

    def role_of(self, cls: type, method_name: str) -> MethodRole | None:
        """Return the role of ``cls.method_name``, or ``None`` when it has none.

        ``None`` covers every case where no role can be derived:

        - The class is not a registered element.
        - The class is registered but internal to the framework.
        - The class's source is unavailable or ambiguous.
        - The method is not written in the class body.
        - The element's type and the method's decorators name no role.

        A leading underscore keeps a method out of the two roles derived from the
        name, aggregate behavior and repository method. The four roles derived from
        decorators still apply. ``@handle`` on ``_secret`` makes a handler method,
        because Protean registers it as one.
        """
        element_type = self._element_type(cls)
        if element_type is None:
            return None
        entry = self.element_class_entry(cls)
        if entry is None:
            return None
        method = entry.method(method_name)
        if method is None:
            return None
        return _role(element_type, method)

    def roles(self, cls: type) -> dict[str, MethodRole]:
        """Return each method of ``cls`` that has a role, mapped to that role.

        The dict is in method-name order, so two runs over the same source return
        the same mapping in the same order.
        """
        element_type = self._element_type(cls)
        if element_type is None:
            return {}
        entry = self.element_class_entry(cls)
        if entry is None:
            return {}
        roles = {}
        for method in entry.methods:
            role = _role(element_type, method)
            if role is not None:
                roles[method.name] = role
        return roles

    def _module_index(self, module: str) -> dict[str, ClassEntry]:
        """Return the index for one module, walking the package first if needed.

        The package walk always runs before a module is resolved by name. The
        index therefore never caches a tree that the provider's walk would later
        replace.
        """
        self._walk_package()
        if module in self._modules:
            return self._modules[module]

        tree = self._provider.tree(module)
        entries = _index_tree(module, tree) if tree is not None else {}
        self._modules[module] = entries
        return entries

    def _walk_package(self) -> None:
        """Index every module the provider finds on disk, once.

        The method sets the done flag only after the walk fills the index. A flag
        set first would act as a re-entrancy guard. It would hand a concurrent
        caller an empty index without blocking it. The class is single-threaded by
        contract. A caller that breaks the contract should see a failure, and an
        empty index would hide it.
        """
        if self._walked:
            return
        names = []
        for module, tree in self._provider.iter_trees():
            self._modules[module] = _index_tree(module, tree)
            names.append(module)
        self._package_modules = tuple(names)
        self._walked = True

    def _element_type(self, cls: type) -> str | None:
        """Return the registered ``DomainObjects`` value of ``cls``, or ``None``.

        Elements internal to the framework are left out. They are Protean's own
        code and belong to no user domain, and tagging their methods with domain
        roles would put framework code in a rule's findings.
        """
        if self._element_types is None:
            self._element_types = _registered_element_types(self._domain)
        try:
            return self._element_types.get(cls)
        except TypeError:  # A metaclass can make the class unhashable.
            return None


def _registered_element_types(domain: Domain) -> dict[type, str]:
    """Map each registered element class to its element type.

    The key is the class object. Registration returns the class it registered, so
    identity holds even where Protean rebuilds an element with ``type()``. The
    rebuild changes the ``(module, qualname)`` pair, so the pair cannot serve as
    the key.
    """
    types: dict[type, str] = {}
    for element_type, records in domain._domain_registry._elements.items():
        for record in records.values():
            if record.internal:
                continue
            # A class with an unhashable metaclass cannot be a dict key.
            with contextlib.suppress(TypeError):
                # The first registration wins. The class index keeps the first
                # definition for the same reason: a stable answer.
                types.setdefault(record.cls, element_type)
    return types


def _written_qualname(cls: type) -> str | None:
    """Return the qualname ``cls`` was written under, read from its own functions.

    ``co_qualname`` is the path the compiler recorded for a function, with the
    enclosing classes and ``<locals>`` segments. It survives the ``type()`` rebuild
    that flattens the class's own ``__qualname__``. Only a function whose parent
    segment is the class's name counts. A function the framework attached to the
    class then cannot change the answer. Returns ``None`` unless the counted
    functions name exactly one parent.
    """
    parents = set()
    for value in vars(cls).values():
        code = _code_of(value)
        if code is None or "." not in code.co_qualname:
            continue
        parent = code.co_qualname.rpartition(".")[0]
        if parent.rsplit(".", 1)[-1] == cls.__name__:
            parents.add(parent)
    return parents.pop() if len(parents) == 1 else None


def _code_of(value: Any) -> CodeType | None:
    """Return the code object behind a class attribute, or ``None``."""
    if isinstance(value, (staticmethod, classmethod)):
        value = value.__func__
    elif isinstance(value, property):
        value = value.fget
    # ``@functools.wraps`` stores the written function in ``__wrapped__``.
    # ``invariant.pre``, ``invariant.post`` and user decorators use it. The seen
    # set stops a chain that refers to itself from looping forever.
    seen: set[int] = set()
    while True:
        wrapped = getattr(value, "__wrapped__", None)
        if wrapped is None or id(wrapped) in seen:
            break
        seen.add(id(wrapped))
        value = wrapped
    code = getattr(value, "__code__", None)
    return code if isinstance(code, CodeType) else None


def _index_tree(module: str, tree: ast.Module) -> dict[str, ClassEntry]:
    """Index every class in one module tree by qualname."""
    entries: dict[str, ClassEntry] = {}

    def walk(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, _STATEMENT_NODES):
                # An expression cannot contain a class or a function body.
                continue
            if isinstance(child, ast.ClassDef):
                qualname = f"{prefix}{child.name}"
                # The first definition wins, so a name defined twice in one
                # module resolves the same way in any walk order.
                if qualname not in entries:
                    entries[qualname] = ClassEntry(
                        module, qualname, child, _class_methods(child)
                    )
                walk(child, f"{qualname}.")
            elif isinstance(child, FunctionNode):
                # A class defined inside a function gets the ``<locals>``
                # segment CPython puts in ``__qualname__``.
                walk(child, f"{prefix}{child.name}.<locals>.")
            else:
                # A class can be defined inside an ``if``, ``try``, ``with`` or
                # ``match`` body.
                walk(child, prefix)

    walk(tree, "")
    return entries


def _class_methods(node: ast.ClassDef) -> dict[str, MethodEntry]:
    """Return the functions written in a class body, keeping the first of each name.

    The walk descends through a statement that wraps part of the body, such as
    ``if TYPE_CHECKING:`` or a ``try``/``except`` around an optional
    implementation. The methods inside it belong to the class. It does not descend
    into a nested class or a method, because their functions belong to that class
    or method.
    """
    methods: dict[str, MethodEntry] = {}

    def collect(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, _STATEMENT_NODES):
                continue
            if isinstance(child, FunctionNode):
                if child.name not in methods:
                    methods[child.name] = MethodEntry(
                        child.name, child, _decorator_names(child)
                    )
            elif not isinstance(child, ast.ClassDef):
                collect(child)

    collect(node)
    return methods


def _decorator_names(node: FunctionNode) -> tuple[str, ...]:
    """Return the last dotted segment of each decorator, in source order.

    The function leaves out a decorator that does not reduce to a plain name and
    never guesses one.
    """
    names = []
    for decorator in node.decorator_list:
        name = _decorator_name(decorator)
        if name is not None:
            names.append(name)
    return tuple(names)


def _decorator_name(node: ast.expr) -> str | None:
    """Return the last dotted segment of a decorator expression, or ``None``."""
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


#: Decorator names that mark a handler method. ``on`` is an alias of ``handle``
#: in ``protean.core.projector``, so it marks a handler on any element type.
_HANDLES = frozenset({"handle", "on"})
_APPLY = "apply"

#: Last decorator segments that mark a public method as something other than
#: plain behavior. The roles derived from the name skip such a method so they
#: never mislabel it. ``@invariant.pre`` and ``@invariant.post`` reduce to
#: ``pre`` and ``post``.
#: A property's companion decorators reduce to ``setter`` and ``deleter``.
_NOT_PLAIN_BEHAVIOR = frozenset(
    {
        "invariant",
        "pre",
        "post",
        "property",
        "cached_property",
        "setter",
        "deleter",
        "staticmethod",
        "classmethod",
    }
)


#: Role of a ``@handle`` or ``@on`` method on each handler element type. A method
#: on these types without that decorator has no role.
_HANDLER_ROLES: dict[str, MethodRole] = {
    DomainObjects.COMMAND_HANDLER.value: MethodRole.COMMAND_HANDLER_METHOD,
    DomainObjects.EVENT_HANDLER.value: MethodRole.EVENT_HANDLER_METHOD,
    DomainObjects.PROCESS_MANAGER.value: MethodRole.EVENT_HANDLER_METHOD,
    DomainObjects.PROJECTOR.value: MethodRole.PROJECTOR_ON_EVENT,
}

_REPOSITORY_TYPES = frozenset(
    {
        DomainObjects.REPOSITORY.value,
        DomainObjects.EVENT_SOURCED_REPOSITORY.value,
    }
)


def _role(element_type: str, method: MethodEntry) -> MethodRole | None:
    """Derive a method's role from its element type and its decorators."""
    decorators = method.decorators

    handler_role = _HANDLER_ROLES.get(element_type)
    if handler_role is not None:
        return handler_role if _HANDLES.intersection(decorators) else None

    if element_type == DomainObjects.AGGREGATE.value:
        # An apply method is public and carries no other marker. Checking
        # ``@apply`` first tags it as an event application and never as behavior.
        if _APPLY in decorators:
            return MethodRole.EVENT_APPLY
        return MethodRole.AGGREGATE_BEHAVIOR if _is_plain_behavior(method) else None

    if element_type in _REPOSITORY_TYPES:
        return MethodRole.REPOSITORY_METHOD if _is_plain_behavior(method) else None

    return None


def _is_plain_behavior(method: MethodEntry) -> bool:
    """Return whether a method can take a role derived from its name."""
    return not method.name.startswith("_") and not _NOT_PLAIN_BEHAVIOR.intersection(
        method.decorators
    )
