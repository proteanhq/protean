"""Name lookups in one module: what a name is bound to at a given node."""

from __future__ import annotations

import ast
import re
import weakref
from collections.abc import Iterable, Iterator
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

from protean.upgrade_rewrite.project import (
    DomainInfo,
    FolderStatus,
    Project,
    is_init_without_traverse,
    module_domains,
    read_project,
)
from protean.upgrade_rewrite.source import SourceFile

if TYPE_CHECKING:
    from protean.upgrade_rewrite.field_defaults import DefaultNames
    from protean.upgrade_rewrite.forms import ModuleForms

type Function = ast.FunctionDef | ast.AsyncFunctionDef
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)

_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)

# The nodes whose bodies bind names in a scope of their own.
_SCOPES = (*FUNCTIONS, ast.ClassDef, *_COMPREHENSIONS)

# The words of a dotted or snake-case name, so that ``test_domain`` holds ``domain``
# and ``subdomain`` does not.
_WORDS = re.compile(r"[A-Za-z][a-z0-9]*")


# The calls that can reach each function, each with the scope of its module.
type Calls = dict[Function, list[tuple[Scope, ast.Call]]]


class Scope:
    """Answer which binding a name has at a node of one module.

    Get one with ``Scope.of``, so each module of a project has one scope.
    """

    def __init__(self, source: SourceFile, project: Project) -> None:
        self.source = source
        self.project = project
        self._bindings: dict[ast.AST, set[str]] = {}
        self._binders: dict[ast.AST, dict[str, list[ast.stmt]]] = {}
        self._declared: dict[ast.AST, dict[str, ast.Global | ast.Nonlocal]] = {}
        # The results that ``forms``, ``field_types`` and ``field_defaults`` compute
        # from the whole scanned module. Each is ``None`` until first asked for.
        self.forms: ModuleForms | None = None
        self.top_level_names: frozenset[str] | None = None
        self.default_names: DefaultNames | None = None

    @classmethod
    def of(cls, source: SourceFile, project: Project) -> Scope:
        """Return the one scope of ``source`` in ``project``."""
        if source not in project.scopes:
            project.scopes[source] = cls(source, project)
        return project.scopes[source]

    def enclosing_functions(self, node: ast.AST) -> list[ast.AST]:
        """Return the functions that hold ``node``, innermost first."""
        return [
            parent for parent in self._parents(node) if isinstance(parent, FUNCTIONS)
        ]

    def in_function(self, node: ast.AST) -> bool:
        """Return whether ``node`` sits inside a function."""
        return bool(self.enclosing_functions(node))

    def is_local(
        self,
        name: str,
        node: ast.AST,
        within: ast.AST | None = None,
        *,
        inclusive: bool = False,
    ) -> bool:
        """Return whether a function around ``node`` binds ``name``.

        Given ``within``, a function that holds ``node``, only the functions
        inside ``within`` count, and ``within`` too when ``inclusive``.
        """
        functions = self.enclosing_functions(node)
        if within is not None:
            functions = functions[: functions.index(within) + inclusive]
        return any(name in self._bound_in(f) for f in functions)

    def local_import(self, name: str, node: ast.AST) -> str | None:
        """Return the dotted path that an import in a function around ``node`` binds to ``name``.

        Only the innermost function that binds ``name`` counts. A relative import
        gives ``None``, as does a name that no import binds.
        """
        functions = self.enclosing_functions(node)
        binding = [f for f in functions if name in self._bound_in(f)][:1]
        paths = (_imported_paths(s) for f in binding for s in _walk_scope(f))
        return next((found[name] for found in paths if name in found), None)

    def _bound_in(self, function: ast.AST) -> set[str]:
        if function not in self._bindings:
            names = self._parameters(function)
            for node in _walk_scope(function):
                names.update(_bound_names(node))
            self._bindings[function] = names
        return self._bindings[function]

    @staticmethod
    def _parameters(function: ast.AST) -> set[str]:
        arguments = function.args  # type: ignore[attr-defined]
        return {
            arg.arg
            for arg in (
                *arguments.posonlyargs,
                *arguments.args,
                *arguments.kwonlyargs,
                arguments.vararg,
                arguments.kwarg,
            )
            if arg is not None
        }

    @cached_property
    def imported(self) -> dict[str, tuple[str | None, int, str]]:
        """Return each module-scope ``from`` import: local name to module, level and name."""
        found = {}
        for statement in _statements(self.source.tree.body):
            if isinstance(statement, ast.ImportFrom):
                for alias in statement.names:
                    found[alias.asname or alias.name] = (
                        statement.module,
                        statement.level,
                        alias.name,
                    )
        return found

    @cached_property
    def conditional_imports(self) -> set[str]:
        """Return names that imports inside module-level blocks bind."""
        names: set[str] = set()
        for statement in _statements(self.source.tree.body):
            if self.source.parents.get(statement) is self.source.tree:
                continue
            if isinstance(statement, (ast.Import, ast.ImportFrom)):
                names.update(
                    (alias.asname or alias.name).split(".")[0]
                    for alias in statement.names
                )
        return names

    @cached_property
    def star_imports(self) -> list[tuple[str | None, int, bool]]:
        """Return star imports with their module, level and conditional status."""
        return [
            (
                statement.module,
                statement.level,
                self.source.parents.get(statement) is not self.source.tree,
            )
            for statement in _statements(self.source.tree.body)
            if isinstance(statement, ast.ImportFrom)
            and any(alias.name == "*" for alias in statement.names)
        ]

    @cached_property
    def modules(self) -> dict[str, str]:
        """Return each name a module-level ``import`` binds, with the module it names."""
        found = {}
        for statement in _statements(self.source.tree.body):
            if isinstance(statement, ast.Import):
                for alias in statement.names:
                    if alias.asname:
                        found[alias.asname] = alias.name
                    else:
                        root = alias.name.split(".")[0]
                        found[root] = root
        return found

    @cached_property
    def module_names(self) -> set[str]:
        """Return the names that module-level statements bind, imports aside."""
        names: set[str] = set()
        for statement in _statements(self.source.tree.body):
            if isinstance(statement, (*FUNCTIONS[:2], ast.ClassDef)):
                names.add(statement.name)
            targets: list[ast.AST] = []
            if isinstance(statement, ast.Assign):
                targets = list(statement.targets)
            elif isinstance(statement, (ast.AnnAssign, ast.AugAssign, ast.For)):
                targets = [statement.target]
            elif isinstance(statement, ast.With):
                targets = [i.optional_vars for i in statement.items if i.optional_vars]
            for target in targets:
                names.update(n.id for n in ast.walk(target) if isinstance(n, ast.Name))
        return names

    @cached_property
    def local_domains(self) -> set[str]:
        """Return the names the module binds to a ``Domain(...)`` call."""
        return set(module_domains(self.source.tree))

    def trace(self, receiver: ast.expr, at: ast.AST) -> DomainInfo | None:
        """Return the module-level ``Domain(...)`` that ``receiver`` names at ``at``.

        ``receiver`` is a name, or a dotted name that starts at an imported
        module. ``None`` means the source does not trace it, as for a fixture
        argument or ``self.domain``.
        """
        parts = dotted(receiver)
        if not parts or self.is_local(parts[0], at):
            return None
        if len(parts) == 1 and parts[0] in self.local_domains:
            return self.project.domain(self.source.path, parts[0])
        origin = self._import_origin(parts)
        return self.project.find_domain(*origin) if origin else None

    def called_functions(self, call: ast.Call) -> list[Function]:
        """Return each module-level function of the project that ``call`` can call.

        The list is empty when the source does not trace the call, as for a method
        or a name that a function around ``call`` binds.
        """
        parts = dotted(call.func)
        if not parts or self.is_local(parts[0], call):
            return []
        if len(parts) == 1:
            return list(self._functions_named(parts[0], set()))
        origin = self._import_origin(parts)
        return list(self._functions_in(*origin, set())) if origin else []

    def _functions_named(
        self, name: str, seen: set[tuple[SourceFile, str]]
    ) -> Iterator[Function]:
        """Yield each function that a ``def`` or a ``from`` import binds to ``name`` in the module.

        Each binding counts, so the stubs of ``@overload`` and both branches of a
        ``try`` do. ``seen`` holds the names already read, and stops an import cycle.
        """
        if (self.source, name) in seen:
            return
        seen.add((self.source, name))
        binders = self._binders_in(self.source.tree)
        for statement in (*binders.get(name, []), *binders.get("*", [])):
            if isinstance(statement, FUNCTIONS[:2]):
                yield statement
            elif isinstance(statement, ast.ImportFrom):
                yield from self._functions_imported(statement, name, seen)

    def _functions_imported(
        self, statement: ast.ImportFrom, name: str, seen: set[tuple[SourceFile, str]]
    ) -> Iterator[Function]:
        """Yield each project function that ``statement`` binds to ``name``."""
        file = self.project.resolve_import(
            self.source.path, statement.module, statement.level
        )
        if file is None:
            return
        for alias in statement.names:
            if alias.name == "*":
                yield from self._functions_in(file, name, seen)
            elif (alias.asname or alias.name) == name:
                yield from self._functions_in(file, alias.name, seen)

    def _functions_in(
        self, file: Path, name: str, seen: set[tuple[SourceFile, str]]
    ) -> Iterator[Function]:
        """Yield what ``_functions_named`` yields for ``name`` in the project module ``file``."""
        source = self.project.parse(file).source
        if source is not None:
            scope = Scope.of(source, self.project)
            yield from scope._functions_named(name, seen)

    def parameter(self, name: ast.expr) -> tuple[Function, str] | None:
        """Return the function and the parameter that ``name`` reads.

        ``None`` means that ``name`` is no parameter, or that the function binds it again.
        """
        if not isinstance(name, ast.Name):
            return None
        home = self.home(name.id, name)
        if (
            not isinstance(home, (ast.FunctionDef, ast.AsyncFunctionDef))
            or name.id not in self._parameters(home)
            or self.bindings(name.id, name)
        ):
            return None
        return home, name.id

    def _import_origin(self, parts: list[str]) -> tuple[Path, str] | None:
        """Return the project file and the name in it that the dotted name ``parts`` reaches through an import."""
        if len(parts) == 1:
            imported = self.imported.get(parts[0])
            if imported is None:
                return None
            module, level, name = imported
        else:
            module_parts, level = self.module_of(parts[0])
            if module_parts is None:
                return None
            module = ".".join([*module_parts, *parts[1:-1]]) or None
            name = parts[-1]
        file = self.project.resolve_import(self.source.path, module, level)
        return (file, name) if file else None

    def module_of(self, name: str) -> tuple[list[str] | None, int]:
        """Return the module that the module-level ``name`` binds, and its import level."""
        if name in self.modules:
            return self.modules[name].split("."), 0
        imported = self.imported.get(name)
        if imported is None:
            return None, 0
        module, level, imported_name = imported
        return [*(module.split(".") if module else []), imported_name], level

    def may_be_domain(self, receiver: ast.expr, at: ast.AST) -> bool:
        """Return whether ``receiver`` can name a domain at ``at``.

        A receiver that traces to a domain can, and so can a name that a function
        around ``at`` binds, such as a ``test_domain`` fixture. A name that a
        module-level ``import`` binds cannot, as for ``atexit.register(f)``. A
        name that a module-level statement such as ``bus = Bus()`` binds can only
        when one of its words is ``domain``. That rule also covers a name that a
        ``from`` import brings from a project module that binds it this way, a
        dotted name, and any other expression. Any other name can.
        """
        if self.trace(receiver, at) is not None:
            return True
        parts = dotted(receiver)
        text = ".".join(parts) if parts else self.source.segment(receiver)
        named_domain = "domain" in (word.lower() for word in _WORDS.findall(text))
        if len(parts) != 1:
            return named_domain
        name = parts[0]
        if self.is_local(name, at):
            return True
        if name in self.imported:
            return named_domain or not self._imported_binding(*self.imported[name])
        if name in self.modules:
            return False
        return named_domain or name not in self.module_names

    def _imported_binding(self, module: str | None, level: int, name: str) -> bool:
        """Return whether the project module that an import names binds ``name`` itself."""
        file = self.project.resolve_import(self.source.path, module, level)
        source = self.project.parse(file).source if file else None
        return (
            source is not None and name in Scope.of(source, self.project).module_names
        )

    def find_class(self, name: str, at: ast.AST) -> ast.ClassDef | None:
        """Return the class statement that ``name`` names at ``at`` in this module."""
        scopes = [*self.enclosing_functions(at), self.source.tree]
        for scope in scopes:
            candidates = [
                statement
                for statement in self._binders_in(scope).get(name, [])
                if isinstance(statement, ast.ClassDef) and statement.name == name
            ]
            if candidates:
                before = [c for c in candidates if c.lineno <= at.lineno]  # type: ignore[attr-defined]
                return before[-1] if before else candidates[0]
            if scope is not self.source.tree and name in self._bound_in(scope):
                return None
        return None

    def settles_class(
        self, cls: ast.ClassDef, at: ast.stmt, registrations: list[ast.AST]
    ) -> bool:
        """Return whether the source shows that the name of ``cls`` means ``cls`` at ``at``.

        It does when no other statement or parameter binds the name in that scope. It
        also does when ``cls`` is above ``at``, in a block around it and in the same
        function, and no other statement binds the name between the two. When ``at``
        is in a loop that starts below ``cls``, no statement of that loop may bind the
        name either. The ``registrations`` of ``cls`` do not count, because a statement
        such as ``Order = domain.aggregate(Order)`` keeps the class. One that binds
        the name in its arguments through ``:=`` does count. The answer is no when
        ``at`` does so, when a nested scope binds the name in the scope around it,
        and when the class body around ``at`` binds the name or is the body of ``cls``,
        which the name does not mean until that body ends.
        """
        if cls.name in self._bound_from_inside or _binds_inside(at, cls.name):
            return False
        around_at = self._scope_around(at)
        if isinstance(around_at, ast.ClassDef) and (
            around_at is cls
            or any(cls.name in names for _, names in class_bindings(around_at))
        ):
            return False
        functions = self.enclosing_functions(cls)
        others = self._other_bindings(cls, at, registrations)
        is_parameter = bool(functions) and cls.name in self._parameters(functions[0])
        if not others and not is_parameter:
            return True
        if functions != self.enclosing_functions(at):
            return False
        around = [at, *self._parents(at)]
        block = _block_of(self.source.parents[cls], cls)
        if _start(at) < _start(cls) or not any(n in block for n in around):
            return False
        loops = [
            node
            for node in around
            if isinstance(node, (ast.For, ast.AsyncFor, ast.While))
            and _start(node) > _start(cls)
        ]
        end = _end(loops[-1]) if loops else _start(at)
        return not any(_start(cls) < _start(other) < end for other in others)

    def _other_bindings(
        self, cls: ast.ClassDef, at: ast.stmt, registrations: list[ast.AST]
    ) -> list[ast.stmt]:
        """Return the statements that can give the name of ``cls`` another value for ``at``."""
        kept = {cls, *(r for r in registrations if not _binds_inside(r, cls.name))}
        others = [s for s in self.bindings(cls.name, at) if s not in kept]
        if self.enclosing_functions(cls):
            return others
        # A star import can bind any name of the module. One above a class that the
        # module always declares is replaced before most functions run.
        stars = self.bindings("*", at)
        if self.enclosing_functions(at) and cls in self.source.tree.body:
            stars = [star for star in stars if _start(star) > _start(cls)]
        return [*others, *stars]

    @cached_property
    def _bound_from_inside(self) -> set[str]:
        """Return the names that a nested scope binds in a scope around it.

        A function or class body does so through ``global`` or ``nonlocal``, and a
        generator expression through ``:=``. A function or a generator can run long
        after its place in the source, so source order says nothing about these.
        """
        names: set[str] = set()
        for node in ast.walk(self.source.tree):
            if isinstance(node, ast.GeneratorExp):
                names |= _bound_around(node)
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                scope = self._scope_around(node)
                if scope is not None:
                    names.update(n for n in node.names if n in self._binders_in(scope))
        return names

    def _scope_around(self, node: ast.AST) -> ast.AST | None:
        """Return the innermost nested scope that holds ``node``, or ``None`` at module level."""
        return next((p for p in self._parents(node) if isinstance(p, _SCOPES)), None)

    def _parents(self, node: ast.AST) -> Iterator[ast.AST]:
        """Yield the nodes that hold ``node``, innermost first."""
        parent = self.source.parents.get(node)
        while parent is not None:
            yield parent
            parent = self.source.parents.get(parent)

    def bindings(self, name: str, at: ast.AST) -> list[ast.stmt]:
        """Return each statement that binds ``name`` in the scope that a load at ``at`` reads.

        That scope is the innermost function around ``at`` that binds ``name``,
        or the module.
        """
        return list(self._binders_in(self.home(name, at)).get(name, []))

    def home(self, name: str, at: ast.AST) -> ast.AST:
        """Return the innermost function around ``at`` that binds ``name``, or the module."""
        return next(
            (f for f in self.enclosing_functions(at) if name in self._bound_in(f)),
            self.source.tree,
        )

    def import_path(self, expression: ast.expr, at: ast.AST) -> str | None:
        """Return the dotted path that ``expression`` reaches through an absolute import, as read at ``at``.

        ``None`` means that no such import binds the first name, or that another
        binding of the name leaves its value open.
        """
        parts = dotted(expression)
        if not parts or self.class_around_binds(parts[0], at):
            return None
        root = parts[0]
        paths = {_imported_paths(s).get(root) for s in self.bindings(root, at)}
        if len(paths) == 1:
            path = paths.pop()
            return ".".join([path, *parts[1:]]) if path else None
        return None

    def class_around_binds(self, name: str, at: ast.AST) -> bool:
        """Return whether the class body that holds ``at`` binds ``name`` in a statement other than ``at``."""
        scope = self._scope_around(at)
        return isinstance(scope, ast.ClassDef) and any(
            name in names
            for statement, names in class_bindings(scope)
            if statement is not at
        )

    def late_names(self, expr: ast.expr, cls: ast.ClassDef, at: ast.stmt) -> list[str]:
        """Return the names in ``expr`` at ``at`` that the class statement ``cls`` cannot read.

        A name fails when a function that holds ``at`` and not ``cls`` binds it,
        when the scope of ``cls`` binds it only from ``cls`` on, or when that scope
        binds it again between ``cls`` and ``at``. ``shadowed_names`` returns the
        names that fail because of a class body, a type parameter, ``global`` or ``nonlocal``.
        """
        class_functions = self.enclosing_functions(cls)
        home = class_functions[0] if class_functions else self.source.tree
        inner = self._functions_between(cls, at)
        return [
            name
            for name in (node.id for node, _ in outer_names(expr))
            if any(name in self._bound_in(f) for f in inner)
            or self._rebound(name, home, cls.lineno, at.lineno)
        ]

    def shadowed_names(
        self, expr: ast.expr, cls: ast.ClassDef, at: ast.stmt
    ) -> list[str]:
        """Return the names in ``expr`` at ``at`` that can mean something else in the class statement ``cls``.

        The class body directly around ``at`` can bind such a name, one of the two
        places can read a type parameter that the other does not, or a ``global`` or
        ``nonlocal`` around ``at`` can skip or replace the value that ``cls`` reads.
        """
        around = self._scope_around(at)
        class_body = around if isinstance(around, ast.ClassDef) else None
        names = []
        for node, nested in outer_names(expr):
            # A lambda or comprehension skips the names of a class body around it.
            body = None if nested else class_body
            if (
                self._owners_differ(node.id, cls, at, body)
                or self._class_body_rebinds(node.id, cls, at)
                or (body is not None and self._read_in_body(node.id, body, at))
            ):
                names.append(node.id)
        return names

    def _owners_differ(
        self, name: str, cls: ast.ClassDef, at: ast.stmt, body: ast.ClassDef | None
    ) -> bool:
        """Return whether ``at`` and the class statement ``cls`` read ``name`` from different places.

        ``body`` is the class body whose own names ``at`` reads, if any. The answer is no
        when ``at`` reads the name from a function that does not hold ``cls``.
        """
        # A ``global`` in a class body holds for that body only. One in a function also
        # holds for the scopes inside the function.
        if body is not None and self._is_global(name, body):
            owner: ast.AST = self.source.tree
        else:
            owner = self._owner(name, self._parents(at))
        # The bases and keywords of a class statement can read its type parameters.
        in_class_statement = self._owner(name, [cls, *self._parents(cls)])
        return owner is not in_class_statement and owner not in self._functions_between(
            cls, at
        )

    def _class_body_rebinds(self, name: str, cls: ast.ClassDef, at: ast.stmt) -> bool:
        """Return whether a class body that holds ``at`` and not ``cls`` binds ``name`` in a scope around that body."""
        around_class = set(self._parents(cls))
        return any(
            name in self._declarations(body) and name in self._binders_in(body)
            for body in self._parents(at)
            if isinstance(body, ast.ClassDef) and body not in around_class
        )

    def _owner(self, name: str, around: Iterable[ast.AST]) -> ast.AST:
        """Return the function or type parameter that gives ``name`` its value, or the module.

        ``around`` holds the nodes around the read, innermost first. The bindings of a
        class body do not count.
        """
        for node in around:
            if isinstance(node, FUNCTIONS):
                if self._is_global(name, node):
                    return self.source.tree
                if name in self._bound_in(node):
                    return node
            type_params: dict[str, ast.AST] = {
                each.name: each for each in getattr(node, "type_params", [])
            }
            if name in type_params:
                return type_params[name]
        return self.source.tree

    def _is_global(self, name: str, scope: ast.AST) -> bool:
        """Return whether ``scope`` itself declares ``name`` with ``global``."""
        return isinstance(self._declarations(scope).get(name), ast.Global)

    def _declarations(self, scope: ast.AST) -> dict[str, ast.Global | ast.Nonlocal]:
        """Return the ``global`` or ``nonlocal`` statement of ``scope`` itself that declares each name."""
        if scope not in self._declared:
            self._declared[scope] = {
                name: node
                for node in _walk_scope(scope)
                if isinstance(node, (ast.Global, ast.Nonlocal))
                for name in node.names
            }
        return self._declared[scope]

    def _functions_between(self, cls: ast.ClassDef, at: ast.stmt) -> list[ast.AST]:
        """Return the functions that hold ``at`` and not ``cls``, innermost first."""
        around_class = self.enclosing_functions(cls)
        return [f for f in self.enclosing_functions(at) if f not in around_class]

    def _read_in_body(self, name: str, body: ast.ClassDef, at: ast.stmt) -> bool:
        """Return whether ``name`` at ``at`` can mean something else than it does around ``body``."""
        if name in _names_at_start(body):
            return True
        binders = [s for s, names in class_bindings(body) if name in names]
        # Python looks up a name that a class body binds anywhere in that body and
        # then in the module, and skips each function and type parameter around the class.
        if binders and self._owner(name, self._parents(at)) is not self.source.tree:
            return True
        around = set(self._parents(at))
        # A later pass of a loop reads what an earlier pass binds below ``at``.
        loops = [
            statement
            for statement, _ in class_bindings(body)
            if statement in around and isinstance(statement, (ast.For, ast.While))
        ]
        end = _end(loops[0]) if loops else _start(at)
        return any(
            _start(statement) < end
            for statement in binders
            if not (isinstance(statement, ast.AnnAssign) and statement.value is None)
        ) or name in _bound_around(at)

    def _rebound(self, name: str, home: ast.AST, start: int, end: int) -> bool:
        """Return whether ``home`` binds ``name`` only from line ``start`` on, or again before ``end``."""
        lines = [s.lineno for s in self._binders_in(home).get(name, [])]
        if home is not self.source.tree and name in self._parameters(home):
            lines.append(0)
        return bool(lines) and (
            min(lines) >= start or any(start <= n < end for n in lines)
        )

    def _binders_in(self, scope: ast.AST) -> dict[str, list[ast.stmt]]:
        """Return the statements of ``scope`` that bind each name, in source order."""
        if scope not in self._binders:
            found: dict[str, list[ast.stmt]] = {}
            body = scope.body if isinstance(scope.body, list) else []  # type: ignore[attr-defined]
            for statement in _statements(body):
                for name in _own_bindings(statement):
                    found.setdefault(name, []).append(statement)
            self._binders[scope] = found
        return self._binders[scope]


def dotted(node: ast.expr) -> list[str]:
    """Return the parts of a dotted name such as ``a.b.c``, or ``[]`` for any other expression."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return []
    parts.append(node.id)
    return parts[::-1]


def last_name(expression: ast.expr | None) -> str:
    """Return the class name that a dotted name or a string ends in, or an empty string."""
    if isinstance(expression, ast.Constant) and isinstance(expression.value, str):
        return expression.value.rpartition(".")[2]
    parts = dotted(expression) if expression is not None else []
    return parts[-1] if parts else ""


def _block_of(parent: ast.AST, child: ast.AST) -> list[ast.AST]:
    """Return the list of nodes in ``parent`` that holds ``child``."""
    blocks = (value for _, value in ast.iter_fields(parent) if isinstance(value, list))
    return next(block for block in blocks if child in block)


def _start(statement: ast.stmt) -> tuple[int, int]:
    return statement.lineno, statement.col_offset


def _end(statement: ast.stmt) -> tuple[int, int]:
    assert statement.end_lineno is not None
    assert statement.end_col_offset is not None
    return statement.end_lineno, statement.end_col_offset


def _bound_names(node: ast.AST) -> set[str]:
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
        return {node.id}
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return {(a.asname or a.name).split(".")[0] for a in node.names}
    if isinstance(node, _SCOPES):
        return _bound_around(node)
    if isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
        return {node.name} if node.name else set()
    if isinstance(node, ast.MatchMapping):
        return {node.rest} if node.rest else set()
    return set()


def outer_names(
    node: ast.AST, bound: frozenset[str] = frozenset(), *, nested: bool = False
) -> Iterator[tuple[ast.Name, bool]]:
    """Yield each name read under ``node`` that no lambda or comprehension around it binds.

    The flag with each name is true when a lambda or comprehension reads it in its
    own scope, where Python skips the names of a class body around ``node``.
    ``bound`` holds the names that the lambdas and comprehensions around ``node``
    bind, and ``nested`` is true when there is one.
    """
    if isinstance(node, ast.Name):
        if isinstance(node.ctx, ast.Load) and node.id not in bound:
            yield node, nested
        return
    outside: list[ast.AST] = []
    inside = list(ast.iter_child_nodes(node))
    own: set[str] = set()
    if isinstance(node, ast.Lambda):
        # The defaults of a lambda run in the scope around it.
        outside, inside = [node.args], [node.body]
        own = {a.arg for a in ast.iter_child_nodes(node.args) if isinstance(a, ast.arg)}
        own |= _stored(each.target for each in _walruses(node.body))
    elif isinstance(node, _COMPREHENSIONS):
        # The first iterable of a comprehension runs in the scope around it.
        first = node.generators[0].iter
        outside = [first]
        inside = [
            child
            for part in (node, *node.generators)
            for child in ast.iter_child_nodes(part)
            if child is not first and not isinstance(child, ast.comprehension)
        ]
        own = _stored(each.target for each in node.generators)
    for child in outside:
        yield from outer_names(child, bound, nested=nested)
    nested = nested or isinstance(node, (ast.Lambda, *_COMPREHENSIONS))
    for child in inside:
        yield from outer_names(child, bound | own, nested=nested)


def _walruses(node: ast.AST) -> Iterator[ast.NamedExpr]:
    """Yield each ``:=`` under ``node`` that binds its name in the scope of ``node``."""
    if isinstance(node, ast.NamedExpr):
        yield node
    # Only the defaults of a nested lambda run in this scope.
    inside = [node.args] if isinstance(node, ast.Lambda) else ast.iter_child_nodes(node)
    for child in inside:
        yield from _walruses(child)


def _stored(targets: Iterable[ast.expr]) -> set[str]:
    """Return the names that ``targets`` bind."""
    return {
        node.id
        for target in targets
        for node in ast.walk(target)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
    }


def _names_at_start(cls: ast.ClassDef) -> set[str]:
    """Return the names that the body of ``cls`` can read before its first statement binds one."""
    names = {"__module__", "__qualname__", "__firstlineno__"}
    if ast.get_docstring(cls, clean=False) is not None:
        names.add("__doc__")
    if cls.type_params:
        names.add("__type_params__")
    # Python 3.14 binds ``__annotations__`` here only under ``from __future__ import
    # annotations``. Python 3.12 and 3.13 bind it in every annotated class body.
    if any(isinstance(s, ast.AnnAssign) for s, _ in class_bindings(cls)):
        names.add("__annotations__")
    return names


def _binds_inside(statement: ast.AST, name: str) -> bool:
    """Return whether an expression in ``statement`` binds ``name`` through ``:=``."""
    return any(
        isinstance(node, ast.NamedExpr) and node.target.id == name
        for node in ast.walk(statement)
    )


def _bound_around(node: ast.AST) -> set[str]:
    """Return the names that the nested scope ``node`` binds in the scope around it."""
    names = {node.name} if isinstance(node, (*FUNCTIONS[:2], ast.ClassDef)) else set()
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, ast.NamedExpr):
            names.add(current.target.id)
        # The body of a function, a lambda or a class binds in its own scope. A
        # ``:=`` in a header or in a comprehension binds in the scope around it.
        parts = (
            [current.args]
            if isinstance(current, ast.Lambda)
            else ast.iter_child_nodes(current)
        )
        stack.extend(part for part in parts if not isinstance(part, ast.stmt))
    return names


def _imported_paths(node: ast.AST) -> dict[str, str]:
    """Return each name that an absolute import binds, with the dotted path it names."""
    if isinstance(node, ast.Import):
        # ``import a.b`` binds ``a``, and ``import a.b as c`` binds ``c`` to ``a.b``.
        return {
            a.asname or a.name.split(".")[0]: a.name
            if a.asname
            else a.name.split(".")[0]
            for a in node.names
        }
    if isinstance(node, ast.ImportFrom) and not node.level:
        return {a.asname or a.name: f"{node.module}.{a.name}" for a in node.names}
    return {}


def _walk_scope(node: ast.AST, *, statements: bool = True) -> Iterator[ast.AST]:
    """Yield the nodes under ``node`` that run in its scope, and each nested scope itself.

    Without ``statements``, the nodes of the statements nested in ``node`` are left out.
    """
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        if not statements and isinstance(child, ast.stmt):
            continue
        yield child
        if not isinstance(child, _SCOPES):
            stack.extend(ast.iter_child_nodes(child))


def _own_bindings(statement: ast.stmt) -> set[str]:
    """Return the names ``statement`` binds itself, leaving out its nested statements."""
    names = _bound_names(statement)
    for node in _walk_scope(statement, statements=False):
        names |= _bound_names(node)
    return names


def _statements(body: list[ast.stmt]) -> list[ast.stmt]:
    """Return the statements of ``body`` and its nested blocks, outside nested scopes, in source order."""
    found: list[ast.stmt] = []
    for statement in body:
        found.append(statement)
        if isinstance(statement, (*FUNCTIONS[:2], ast.ClassDef)):
            continue
        found.extend(_statements(getattr(statement, "body", None) or []))
        for name in ("handlers", "cases"):
            for block in getattr(statement, name, None) or []:
                found.extend(_statements(block.body))
        for name in ("orelse", "finalbody"):
            found.extend(_statements(getattr(statement, name, None) or []))
    return found


def load_project(target: Path) -> Project:
    """Read the project around ``target`` and settle the folder of each domain.

    A domain that any module calls ``init(traverse=False)`` on has no folder. The
    same holds for a domain that a module passes to a module-level project function
    that makes this call on the parameter, or that passes the parameter on to such a
    function. ``Scope.called_functions`` finds the function, and ``Scope.parameter``
    finds the parameter. A method is not followed, and neither is a parameter that
    the function assigns again. ``Scope.trace`` finds the domain, and finds none for a
    name that a function around the call binds.
    """
    project = read_project(target)
    for domain in _initialized_without_traverse(project):
        if domain.status is FolderStatus.OWN:
            domain.status = FolderStatus.NONE
    project.settle_domains()
    return project


def _initialized_without_traverse(project: Project) -> Iterator[DomainInfo]:
    """Yield each domain that an ``init(traverse=False)`` call reaches, once per route to it."""
    pending = [
        (Scope.of(source, project), node.func.value)  # type: ignore[attr-defined]
        for source in project.sources
        for node in ast.walk(source.tree)
        if is_init_without_traverse(node)
    ]
    calls: Calls | None = None
    followed: set[tuple[Function, str]] = set()
    while pending:
        scope, receiver = pending.pop()
        domain = scope.trace(receiver, receiver)
        if domain is not None:
            yield domain
            continue
        parameter = scope.parameter(receiver)
        if parameter is None or parameter in followed:
            continue
        followed.add(parameter)
        if calls is None:
            calls = calls_by_function(project)
        pending.extend(passed_values(scope, receiver, calls))


def passed_values(
    scope: Scope, name: ast.expr, calls: Calls
) -> Iterator[tuple[Scope, ast.expr]]:
    """Yield each value that a call in ``calls`` passes for the parameter that ``name`` reads, with the scope of the call."""
    parameter = scope.parameter(name)
    if parameter is None:
        return
    function, parameter_name = parameter
    for caller, call in calls.get(function, []):
        value = _argument(function, parameter_name, call)
        if value is not None:
            yield caller, value


def calls_by_function(project: Project) -> Calls:
    """Return the calls that can reach each module-level function of the project."""
    found: Calls = {}
    for source in project.sources:
        scope = Scope.of(source, project)
        for node in ast.walk(source.tree):
            if isinstance(node, ast.Call):
                for function in scope.called_functions(node):
                    found.setdefault(function, []).append((scope, node))
    return found


def _argument(function: Function, name: str, call: ast.Call) -> ast.expr | None:
    """Return the expression that ``call`` passes for the parameter ``name`` of ``function``."""
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    positional = [a.arg for a in (*function.args.posonlyargs, *function.args.args)]
    if name not in positional:
        return None
    before = call.args[: positional.index(name) + 1]
    if len(before) <= positional.index(name) or any(
        isinstance(each, ast.Starred) for each in before
    ):
        return None
    return before[-1]


# The bindings of each class body, kept while its class statement is in use. No pass
# changes a syntax tree, so the answer for a class statement never changes.
_class_bindings: weakref.WeakKeyDictionary[
    ast.ClassDef, tuple[tuple[ast.stmt, frozenset[str]], ...]
] = weakref.WeakKeyDictionary()


def class_bindings(cls: ast.ClassDef) -> tuple[tuple[ast.stmt, frozenset[str]], ...]:
    """Return each statement of the class body, nested blocks included, with the names it binds."""
    if cls not in _class_bindings:
        _class_bindings[cls] = tuple(
            (s, frozenset(_own_bindings(s))) for s in _statements(cls.body)
        )
    return _class_bindings[cls]
