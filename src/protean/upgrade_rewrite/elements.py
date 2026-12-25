"""Read the element kind and the options of a class from the source."""

from __future__ import annotations

import ast
from functools import cached_property
from pathlib import Path

from protean.upgrade_rewrite.forms import KINDS, collect
from protean.upgrade_rewrite.imports import BASE_NAMES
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
        """Return the module and name a module-level ``from`` import binds to ``name``."""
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

    def kind(self, cls: ast.ClassDef) -> str | None:
        """Return the element kind of ``cls``, such as ``Aggregate``.

        The kind comes from a decorator, a ``d.kind(X)`` call or a Protean base
        class. ``None`` means this module states none of them.
        """
        for form in self.forms.get(cls, []):
            if form.kind is not None:
                return form.kind
        for base in cls.bases:
            short = self.bases.short(base)
            # An import inside a function leaves the old name in ``short``.
            short = BASE_NAMES.get(short or "", short)
            if short in KINDS.values():
                return short
        return None

    def option(self, cls: ast.ClassDef, *names: str) -> ast.expr | None:
        """Return the value that ``cls`` or a form that names it gives an option.

        ``names`` holds each spelling of the option. An option set to ``None``
        counts as absent.
        """
        keywords = list(cls.keywords)
        for form in self.forms.get(cls, []):
            keywords.extend(form.options)
        for keyword in keywords:
            value = keyword.value
            if keyword.arg in names and not (
                isinstance(value, ast.Constant) and value.value is None
            ):
                return value
        return None

    def event_sourced(
        self, cls: ast.ClassDef, seen: frozenset[tuple[Path, str]] = frozenset()
    ) -> bool:
        """Return whether ``cls`` is an event-sourced aggregate or an entity inside one.

        An option whose value is not a constant counts as set.
        """
        kind = self.kind(cls)
        if kind == "Aggregate":
            value = self.option(cls, "event_sourced", "is_event_sourced")
            return value is not None and not (
                isinstance(value, ast.Constant) and not value.value
            )
        key = (self.scope.source.path.resolve(), cls.name)
        parent = self.option(cls, "part_of")
        if kind != "Entity" or parent is None or key in seen:
            return False
        found = self._class(parent, cls)
        return found is not None and found[0].event_sourced(found[1], seen | {key})

    def _class(
        self, expression: ast.expr, at: ast.ClassDef
    ) -> tuple[Elements, ast.ClassDef] | None:
        """Return the class that a ``part_of`` value names, with the elements of its module."""
        if isinstance(expression, ast.Constant) and isinstance(expression.value, str):
            parts = expression.value.split(".")
            if len(parts) > 1:
                return self._class_in(".".join(parts[:-1]), 0, parts[-1])
        else:
            parts = dotted(expression)
        if len(parts) == 1:
            cls = self.scope.find_class(parts[0], at)
            if cls is not None:
                return self, cls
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
        origin = project.class_file(file, name) if file is not None else None
        source = project.parse(origin).source if origin is not None else None
        if source is None:
            return None
        elements = Elements(Scope(source, project))
        cls = next(
            s
            for s in source.tree.body
            if isinstance(s, ast.ClassDef) and s.name == name
        )
        return elements, cls


def _is_protean(module: str | None) -> bool:
    return module == "protean" or (module or "").startswith("protean.")
