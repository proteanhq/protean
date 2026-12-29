"""Read the element kind and the options of a class from the source."""

from __future__ import annotations

import ast
from functools import cached_property
from pathlib import Path

from protean.upgrade_rewrite.forms import KINDS, Form, collect
from protean.upgrade_rewrite.imports import BASE_NAMES
from protean.upgrade_rewrite.project import Project
from protean.upgrade_rewrite.scope import Scope, dotted


class BaseNames:
    """Answer which Protean class a base expression of one module names."""

    def __init__(self, scope: Scope) -> None:
        self.scope = scope
        # Each local name a rewritten ``Base*`` import binds, with the name it stands for.
        self.bindings: dict[str, str] = {}

    def short(self, base: ast.expr) -> str | None:
        """Return the Protean class that ``base`` names.

        A bare name that the module does not bind comes back as written, such as a
        builtin. Any other base gives ``None``.
        """
        if isinstance(base, ast.Name):
            if base.id in self.bindings:
                return self.bindings[base.id]
            binding = self.from_import(base.id)
            if binding is not None and _is_protean(binding[0]):
                return BASE_NAMES.get(binding[1], binding[1])
            return None if self.foreign(base.id) else base.id
        if isinstance(base, ast.Attribute):
            root = base.value
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name) and root.id in self.module_names:
                return BASE_NAMES.get(base.attr, base.attr)
        return None

    def binds(self, name: str) -> bool:
        """Return whether a module-level statement or a rewritten import binds ``name``."""
        return (
            name in self.bindings
            or name in self.scope.imported
            or name in self.scope.modules
            or name in self.scope.module_names
        )

    def foreign(self, name: str) -> bool:
        """Return whether the module binds ``name`` to something other than a Protean name."""
        if name in self.bindings:
            return False
        imported = self.scope.imported.get(name)
        if imported is not None:
            module, level, _ = imported
            return bool(level) or not _is_protean(module)
        return name in self.scope.module_names or name in self.scope.modules

    def from_import(self, name: str) -> tuple[str | None, str] | None:
        """Return the module and name an absolute module-level ``from`` import binds to ``name``."""
        imported = self.scope.imported.get(name)
        if imported is None or imported[1]:
            return None
        return imported[0], imported[2]

    @cached_property
    def module_names(self) -> set[str]:
        """Return the names that an ``import protean...`` or ``from protean... import`` binds."""
        names = set()
        for node in ast.walk(self.scope.source.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if _is_protean(alias.name):
                        names.add(alias.asname or alias.name.split(".")[0])
            elif (
                isinstance(node, ast.ImportFrom)
                and not node.level
                and _is_protean(node.module)
            ):
                names.update(alias.asname or alias.name for alias in node.names)
        return names


class Elements:
    """Answer the element kind and options of each class in one module."""

    def __init__(self, scope: Scope) -> None:
        self.scope = scope
        self.bases = BaseNames(scope)
        self.forms = collect(scope).by_class

    def kind(
        self, cls: ast.ClassDef, seen: frozenset[ast.ClassDef] = frozenset()
    ) -> str | None:
        """Return the element kind of ``cls``, such as ``Aggregate``.

        The kind comes from a decorator, a ``d.kind(X)`` call or a Protean base
        class, on ``cls`` or on a class of this module that it extends. ``None``
        means this module states none of them.
        """
        if cls in seen:
            return None
        for form in self.forms.get(cls, []):
            if form.kind is not None:
                return form.kind
        kinds = (self._base_kind(base, cls, seen | {cls}) for base in cls.bases)
        return next((kind for kind in kinds if kind is not None), None)

    def _base_kind(
        self, base: ast.expr, cls: ast.ClassDef, seen: frozenset[ast.ClassDef]
    ) -> str | None:
        if isinstance(base, ast.Name):
            parent = self.scope.find_class(base.id, cls)
            if parent is not None:
                return self.kind(parent, seen)
        parts = dotted(base)
        if parts and self.scope.is_local(parts[0], cls):
            origin = self.scope.local_import(parts[0], cls)
            path = [*(origin or "").split("."), *parts[1:]]
            short = path[-1] if path[0] == "protean" else None
        else:
            short = self.bases.short(base)
        short = BASE_NAMES.get(short or "", short)
        return short if short in KINDS.values() else None

    def option(self, cls: ast.ClassDef, *names: str) -> ast.expr | None:
        """Return the value that ``cls`` or a form that names it gives an option.

        ``names`` holds each spelling of the option. An option set to ``None``
        counts as absent.
        """
        keywords = list(cls.keywords)
        for form in self.declarations(cls):
            keywords.extend(form.options)
        for keyword in keywords:
            value = keyword.value
            if keyword.arg in names and not (
                isinstance(value, ast.Constant) and value.value is None
            ):
                return value
        return None

    def sets(self, cls: ast.ClassDef, *names: str) -> bool:
        """Return whether ``cls`` turns on the option that ``names`` spells.

        An option whose value is not a constant counts as on. So does an option
        that ``**`` or a positional argument can hold.
        """
        value = self.option(cls, *names)
        if value is not None:
            return not isinstance(value, ast.Constant) or bool(value.value)
        return any(keyword.arg is None for keyword in cls.keywords) or any(
            form.unpacked for form in self.declarations(cls)
        )

    def declarations(self, cls: ast.ClassDef) -> list[Form]:
        """Return each form that names ``cls``, the calls in other modules included."""
        forms = list(self.forms.get(cls, []))
        if cls in self.scope.source.tree.body:
            elsewhere = _calls_elsewhere(self.scope.project)
            forms.extend(elsewhere.get(self._key(cls), []))
        return forms

    def _key(self, cls: ast.ClassDef) -> tuple[Path, str]:
        return self.scope.project.resolved(self.scope.source.path), cls.name

    def called_kind(self, cls: ast.ClassDef) -> str | None:
        """Return the element kind that a decorator or a call in any module gives ``cls``."""
        kinds = (form.kind for form in self.declarations(cls))
        return next((kind for kind in kinds if kind is not None), None)

    def event_sourced(
        self, cls: ast.ClassDef, seen: frozenset[tuple[Path, str]] = frozenset()
    ) -> bool:
        """Return whether ``cls`` is an event-sourced aggregate or an entity inside one."""
        kind = self.kind(cls)
        if kind == "Aggregate":
            return self.sets(cls, "event_sourced", "is_event_sourced")
        key = self._key(cls)
        parent = self.option(cls, "part_of")
        if kind != "Entity" or parent is None or key in seen:
            return False
        found = self.find(parent, cls)
        return found is not None and found[0].event_sourced(found[1], seen | {key})

    def find(
        self, expression: ast.expr, at: ast.AST
    ) -> tuple[Elements, ast.ClassDef] | None:
        """Return the class that ``expression`` or a dotted path names, with the elements of its module."""
        by_text = False
        if isinstance(expression, ast.Constant) and isinstance(expression.value, str):
            by_text = True
            parts = expression.value.split(".")
            if len(parts) > 1:
                return self._class_in(".".join(parts[:-1]), 0, parts[-1])
        else:
            parts = dotted(expression)
        if len(parts) == 1:
            cls = self.scope.find_class(parts[0], at)
            if cls is not None:
                return self, cls
        # Text names a registered class, which a local binding cannot shadow.
        if parts and not by_text and self.scope.is_local(parts[0], at):
            return None
        if len(parts) == 1:
            imported = self.scope.imported.get(parts[0])
            return self._class_in(*imported) if imported is not None else None
        module, level = self.scope.module_of(parts[0]) if parts else (None, 0)
        if module is None:
            return None
        return self._class_in(".".join([*module, *parts[1:-1]]), level, parts[-1])

    def _class_in(
        self, module: str | None, level: int, name: str
    ) -> tuple[Elements, ast.ClassDef] | None:
        project = self.scope.project
        file = project.resolve_import(self.scope.source.path, module, level)
        origin = project.class_origin(file, name) if file is not None else None
        if origin is None:
            return None
        source = project.parse(origin[0]).source
        assert source is not None
        statements = [s for s in source.tree.body if isinstance(s, ast.ClassDef)]
        cls = [s for s in statements if s.name == origin[1]][-1]
        return Elements(Scope.of(source, project)), cls


def _calls_elsewhere(project: Project) -> dict[tuple[Path, str], list[Form]]:
    """Return the calls that name a class of another module, reading the project once."""
    if project.calls_elsewhere is None:
        project.calls_elsewhere = {}
        for source in project.sources:
            scope = Scope.of(source, project)
            for form in collect(scope).unmatched:
                assert isinstance(form.call, ast.Call)
                found = Elements(scope).find(form.call.args[0], form.node)
                if found is not None:
                    key = found[0]._key(found[1])
                    form.source = source
                    project.calls_elsewhere.setdefault(key, []).append(form)
    return project.calls_elsewhere


def _is_protean(module: str | None) -> bool:
    return module == "protean" or (module or "").startswith("protean.")
