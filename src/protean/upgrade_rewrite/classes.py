"""Resolve the classes that field declarations name, across the modules of a project."""

from __future__ import annotations

import ast
import builtins
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.elements import Elements
from protean.upgrade_rewrite.field_names import (
    bound_arguments,
    declared_name,
)
from protean.upgrade_rewrite.field_types import class_binds
from protean.upgrade_rewrite.field_values import FieldReader, FieldValue, Other
from protean.upgrade_rewrite.forms import KINDS
from protean.upgrade_rewrite.imports import BASE_NAMES
from protean.upgrade_rewrite.project import Project
from protean.upgrade_rewrite.scope import class_bindings, dotted
from protean.upgrade_rewrite.source import SourceFile


@dataclass(frozen=True)
class ClassRef:
    """A class statement and the module that holds it."""

    module: ModuleContext = field(compare=False)
    cls: ast.ClassDef

    @property
    def name(self) -> str:
        """Return the name in the class statement."""
        return self.cls.name


@dataclass(frozen=True)
class IdentifierField:
    """The identifier of an element class, as its declaration states it."""

    name: str
    # The attribute that holds the value, which ``referenced_as`` can rename.
    attribute: str
    # The field function of the declaration. ``None`` marks the ``id`` that Protean adds.
    kind: str | None = None
    arguments: dict[str, ast.expr] = field(default_factory=dict)
    annotation: ast.expr | None = None
    # The class of the declaration, with the module whose imports the type reads.
    holder: ClassRef | None = None


IMPLICIT_ID = IdentifierField("id", "id")


class ProjectClasses:
    """Answer which class a name stands for, its element kind and its identifier."""

    def __init__(self, project: Project) -> None:
        self.project = project
        self._modules: dict[Path, tuple[ModuleContext, Elements]] = {}
        self._contexts: dict[SourceFile, tuple[ModuleContext, Elements]] = {}
        self._subclasses: dict[ast.ClassDef, list[ClassRef]] | None = None
        # The source never changes during a run, and most lookups ask for these again.
        self._classes: list[ClassRef] | None = None
        self._bases: dict[ClassRef, tuple[list[ClassRef], bool]] = {}
        self._kinds: dict[ClassRef, str | None] = {}
        self._models: dict[ClassRef, list[ClassRef]] | None = None
        self._sources: list[SourceFile] | None = None
        self._by_name: dict[str, list[ClassRef]] | None = None
        self.fields = FieldReader(self)

    def sources(self) -> list[SourceFile]:
        """Return each parsed file of the project, the targets included."""
        if self._sources is None:
            resolved = self.project.resolved
            found = {resolved(source.path): source for source in self.project.sources}
            for path in self.project.targets:
                source = self.project.parse(path).source
                if source is not None:
                    found.setdefault(resolved(source.path), source)
            self._sources = list(found.values())
        return list(self._sources)

    def module(self, source: SourceFile) -> ModuleContext:
        """Return the shared context of the module that ``source`` holds."""
        return self._context(source)[0]

    @staticmethod
    def ref(module: ModuleContext, cls: ast.ClassDef) -> ClassRef:
        """Return the reference to the class statement ``cls`` of ``module``."""
        return ClassRef(module, cls)

    def elements(self, module: ModuleContext) -> Elements:
        """Return the element lookups of ``module``."""
        return self._context(module.source)[1]

    def _context(self, source: SourceFile) -> tuple[ModuleContext, Elements]:
        if source not in self._contexts:
            path = self.project.resolved(source.path)
            if path not in self._modules:
                module = ModuleContext(source, self.project)
                self._modules[path] = module, Elements(module.scope)
            self._contexts[source] = self._modules[path]
        return self._contexts[source]

    # --- names -----------------------------------------------------------

    def resolve(
        self, module: ModuleContext, expression: ast.expr, at: ast.AST
    ) -> ClassRef | None:
        """Return the class that ``expression`` names at ``at``.

        A bare or dotted name follows its import. A quoted name
        with no path, which the module neither declares nor imports, falls back to
        the only top-level class of that name in the same domain folder. ``None``
        means the source names no class, or a second binding leaves the class open.
        It also covers a quoted name that the module imports from a class with
        another name, because Protean looks a quoted name up among the class names.
        """
        quoted = isinstance(expression, ast.Constant)
        parts = _name_parts(expression)
        if not parts:
            return None
        root = parts[0]
        if not (quoted and len(parts) > 1) and self._bindings(module, root, at) > 1:
            return None
        if _around_binds(module, root, at):
            return None
        found = self.elements(module).find(expression, at)
        if found is not None:
            ref = ClassRef(self.module(found[0].scope.source), found[1])
            if quoted and ref.name != parts[-1]:
                return None
            return ref if self.declared_once(ref) else None
        if quoted and len(parts) == 1 and root not in module.scope.imported:
            return self._in_folder(module, root)
        return None

    def _bindings(self, module: ModuleContext, name: str, at: ast.AST) -> int:
        """Count the statements that bind ``name`` where ``at`` reads it."""
        return len(self.binding_statements(module, name, at))

    def binding_statements(
        self, module: ModuleContext, name: str, at: ast.AST
    ) -> list[ast.stmt]:
        """Return the statements that bind ``name`` where ``at`` reads it.

        A call such as ``Order = domain.aggregate(Order)`` binds the same class
        again, so it is left out.
        """
        forms = self.elements(module).forms
        registering = {
            form.node
            for cls, found in forms.items()
            if cls.name == name
            for form in found
        }
        bound = module.scope.bindings(name, at)
        return [statement for statement in bound if statement not in registering]

    def declared_once(self, ref: ClassRef) -> bool:
        """Return whether the module binds the name of ``ref`` once."""
        return self._bindings(ref.module, ref.name, ref.cls) == 1

    def _in_folder(self, module: ModuleContext, name: str) -> ClassRef | None:
        """Return the only top-level class called ``name`` in the domain folder of ``module``.

        A class statement inside another statement does not count.
        """
        folder = self.project.folder_domains(module.source.path)
        if not folder:
            return None
        found = [
            ref
            for ref in self.named(name)
            if ref.module.source.parents.get(ref.cls) is ref.module.source.tree
            and self.project.folder_domains(ref.module.source.path) == folder
        ]
        return found[0] if len(found) == 1 else None

    # --- the class hierarchy ---------------------------------------------

    def bases(self, ref: ClassRef) -> tuple[list[ClassRef], bool]:
        """Return the project classes that ``ref`` extends, and whether every other base is known."""
        if ref not in self._bases:
            self._bases[ref] = self._read_bases(ref)
        return self._bases[ref]

    def _read_bases(self, ref: ClassRef) -> tuple[list[ClassRef], bool]:
        found = []
        settled = True
        for base in ref.cls.bases:
            expression = _unsubscripted(base)
            parent = self.resolve(ref.module, expression, ref.cls)
            if parent is not None:
                found.append(parent)
            elif not _known(self._base_origin(ref, expression)):
                settled = False
        return found, settled

    def _base_origin(self, ref: ClassRef, base: ast.expr) -> str | None:
        """Return the top-level package that ``base`` comes from, or ``None`` when the source shows none."""
        parts = dotted(base)
        if not parts:
            return None
        scope = ref.module.scope
        bases = self.elements(ref.module).bases
        if scope.is_local(parts[0], ref.cls):
            origin = scope.local_import(parts[0], ref.cls)
        elif bases.short(base) is not None:
            unbound = len(parts) == 1 and not bases.binds(parts[0])
            return _free_base(ref.module, parts[0]) if unbound else "protean"
        else:
            module, level = scope.module_of(parts[0])
            origin = ".".join(module) if module and not level else None
        return origin.split(".")[0] if origin else None

    def refuses_unique(self, ref: ClassRef) -> bool:
        """Return whether ``ref`` or a class that extends it refuses ``unique=True``.

        The identifier is exempt.
        """
        return any(
            self.kind(each) == "ValueObject" or self._event_sourced(each)
            for each in [ref, *self.descendants(ref)]
        )

    def _event_sourced(
        self, ref: ClassRef, seen: frozenset[ClassRef] = frozenset()
    ) -> bool:
        """Return whether ``ref`` is an event-sourced aggregate or an entity inside one."""
        kind = self.kind(ref)
        elements = self.elements(ref.module)
        if kind == "Aggregate":
            return elements.sets(ref.cls, "event_sourced", "is_event_sourced")
        parent = elements.option(ref.cls, "part_of")
        if kind != "Entity" or parent is None or ref in seen:
            return False
        owner = self.resolve(ref.module, parent, ref.cls)
        return owner is not None and self._event_sourced(owner, seen | {ref})

    def extends_only_protean(self, ref: ClassRef) -> bool:
        """Return whether each base of ``ref``, direct or not, is a Protean or a project class."""
        return all(
            self.resolve(each.module, base, each.cls) is not None
            or self._base_origin(each, base) == "protean"
            for each in [ref, *self.ancestors(ref)]
            for base in map(_unsubscripted, each.cls.bases)
        )

    def ancestors(self, ref: ClassRef) -> list[ClassRef]:
        """Return each project class that ``ref`` extends, directly or not."""
        return _closure(ref, lambda each: self.bases(each)[0])

    def descendants(self, ref: ClassRef) -> list[ClassRef]:
        """Return each project class that extends ``ref``, directly or not."""
        if self._subclasses is None:
            self._subclasses = {}
            for each in self.all_classes():
                for base in self.bases(each)[0]:
                    self._subclasses.setdefault(base.cls, []).append(each)
        subclasses = self._subclasses
        return _closure(ref, lambda each: subclasses.get(each.cls, []))

    def all_classes(self) -> list[ClassRef]:
        """Return each class statement of the project."""
        if self._classes is None:
            self._classes = [
                ClassRef(self.module(source), node)
                for source in self.sources()
                for node in ast.walk(source.tree)
                if isinstance(node, ast.ClassDef)
            ]
        return self._classes

    def named(self, name: str) -> list[ClassRef]:
        """Return each class statement of the project called ``name``."""
        if self._by_name is None:
            self._by_name = {}
            for ref in self.all_classes():
                self._by_name.setdefault(ref.name, []).append(ref)
        return list(self._by_name.get(name, []))

    def kind(self, ref: ClassRef) -> str | None:
        """Return the element kind of ``ref``, or ``None`` when the source states none."""
        if ref not in self._kinds:
            self._kinds[ref] = self._read_kind(ref)
        return self._kinds[ref]

    def _read_kind(self, ref: ClassRef) -> str | None:
        for each in [ref, *self.ancestors(ref)]:
            elements = self.elements(each.module)
            kind = elements.kind(each.cls) or elements.called_kind(each.cls)
            if kind is not None:
                return kind
        return None

    def models(self, ref: ClassRef) -> list[ClassRef]:
        """Return each database model whose ``part_of`` names ``ref``."""
        if self._models is None:
            self._models = {}
            for each in self.all_classes():
                if self.kind(each) != "DatabaseModel":
                    continue
                part_of = self.elements(each.module).option(each.cls, "part_of")
                if part_of is None:
                    continue
                element = self.resolve(each.module, part_of, each.cls)
                if element is not None:
                    self._models.setdefault(element, []).append(each)
        return self._models.get(ref, [])

    def abstract(self, ref: ClassRef) -> bool:
        """Return whether ``ref`` sets ``abstract``, or may set it in a way the source leaves open."""
        return self.elements(ref.module).sets(ref.cls, "abstract")

    # --- the identifier --------------------------------------------------

    def identifier(
        self, ref: ClassRef, below: frozenset[ClassRef] = frozenset()
    ) -> IdentifierField | None:
        """Return the identifier of ``ref``, from its body or from a project base.

        ``None`` means the source does not settle it, as for two declarations, an
        option that is not a constant, a value that the source does not follow to a
        field call, or a base class that comes from none of the project, Protean, the
        builtins and the standard library.

        ``below`` holds the classes that led to ``ref``. A class that extends itself
        in the source, as ``class Order(Order)`` does over a star import, has a base
        that the source does not show.
        """
        if ref in below:
            return None
        own = self._declared_identifiers(ref)
        if own:
            return own[0] if len(own) == 1 else None
        bases, settled = self.bases(ref)
        if not settled:
            return None
        for base in bases:
            found = self.identifier(base, below | {ref})
            if found is IMPLICIT_ID:
                continue
            if found is None or self._binds(ref, found.name):
                return None
            # A field on a class with no element kind is a field in one form only.
            return found if self.kind(base) is not None else None
        return IMPLICIT_ID

    @staticmethod
    def _binds(ref: ClassRef, name: str) -> bool:
        return any(name in names for _statement, names in class_bindings(ref.cls))

    def _declared_identifiers(self, ref: ClassRef) -> list[IdentifierField | None]:
        """Return each identifier the class body declares, with ``None`` for an unsettled one.

        The last statement that binds a name decides what the name is. A class has
        one identifier, so a settled one means that no unsettled name is another.
        """
        found: dict[str, IdentifierField | bool | None] = {}
        for statement, names in class_bindings(ref.cls):
            identifier = self._identifier_of(ref, statement)
            conditional = statement not in ref.cls.body
            for name in names:
                before = found.get(name, False)
                # A bare annotation keeps the value that the name has.
                if identifier is False and _only_annotates(statement):
                    found[name] = before
                elif conditional and not (identifier is False and before is False):
                    found[name] = None
                else:
                    found[name] = identifier
        settled = [each for each in found.values() if isinstance(each, IdentifierField)]
        unsettled = [each for each in found.values() if each is None]
        return [*settled] or [*unsettled]

    def _identifier_of(
        self, ref: ClassRef, statement: ast.stmt
    ) -> IdentifierField | bool | None:
        """Return the identifier ``statement`` declares, ``False`` for none and ``None`` when unsettled."""
        value = self.fields.statement(ref.module, statement)
        if not isinstance(value, FieldValue):
            return False if value is Other.NO_FIELD else None
        arguments = bound_arguments(value.kind, value.call)
        if arguments is None:
            return None
        flag = arguments.get("identifier")
        if flag is None or is_false(flag):
            return False
        name = declared_name(statement)
        stored = literal_name(arguments.get("referenced_as"))
        if not (isinstance(flag, ast.Constant) and flag.value is True):
            return None
        if name is None or stored is None:
            return None
        annotation = (
            statement.annotation if isinstance(statement, ast.AnnAssign) else None
        )
        # The call can sit in another module, and a ``Custom`` call names the type.
        module = value.module if value.kind == "Custom" else ref.module
        return IdentifierField(
            name,
            stored or name,
            value.kind,
            arguments,
            annotation,
            ClassRef(module, ref.cls),
        )


def is_false(expression: ast.expr) -> bool:
    """Return whether ``expression`` is the constant ``False`` or ``None``."""
    return isinstance(expression, ast.Constant) and (
        expression.value is False or expression.value is None
    )


def is_none(expression: ast.expr) -> bool:
    """Return whether ``expression`` is the constant ``None``."""
    return isinstance(expression, ast.Constant) and expression.value is None


def _only_annotates(statement: ast.stmt) -> bool:
    return isinstance(statement, ast.AnnAssign) and statement.value is None


def _unsubscripted(base: ast.expr) -> ast.expr:
    """Return the class of a base such as ``Base[int]``."""
    return base.value if isinstance(base, ast.Subscript) else base


def _known(origin: str | None) -> bool:
    """Return whether a package is Protean, the builtins or the standard library."""
    return origin == "protean" or origin in sys.stdlib_module_names


def _free_base(module: ModuleContext, name: str) -> str | None:
    """Return the package of a name that no statement binds: the builtins, Protean or ``None``.

    A star import can bind any name, so a Protean class counts only when each star
    import is one of Protean's.
    """
    if hasattr(builtins, name):
        return "builtins"
    stars = module.scope.star_imports
    protean_only = bool(stars) and all(
        not level and (path or "").split(".")[0] == "protean"
        for path, level, _conditional in stars
    )
    named = name in KINDS.values() or name in BASE_NAMES
    return "protean" if protean_only and named else None


def literal_name(expression: ast.expr | None) -> str | None:
    """Return the text of a string literal, ``""`` for an absent or ``None`` one, and ``None`` otherwise."""
    if expression is None:
        return ""
    if not isinstance(expression, ast.Constant):
        return None
    if expression.value is None:
        return ""
    return expression.value if isinstance(expression.value, str) else None


def _name_parts(expression: ast.expr) -> list[str]:
    """Return the parts of a dotted or quoted class name."""
    if isinstance(expression, ast.Constant):
        value = expression.value
        parts = value.split(".") if isinstance(value, str) else []
        return parts if all(part.isidentifier() for part in parts) else []
    return dotted(expression)


def _around_binds(module: ModuleContext, name: str, at: ast.AST) -> bool:
    """Return whether the class body at ``at`` binds ``name``, which an annotation would then read."""
    cls = module.source.parents.get(at)
    return isinstance(cls, ast.ClassDef) and class_binds(cls, name)


def _closure(
    ref: ClassRef, following: Callable[[ClassRef], list[ClassRef]]
) -> list[ClassRef]:
    """Return each class that repeated calls of ``following`` reach from ``ref``."""
    found: list[ClassRef] = []
    waiting = list(following(ref))
    while waiting:
        each = waiting.pop(0)
        if each != ref and each not in found:
            found.append(each)
            waiting.extend(following(each))
    return found
