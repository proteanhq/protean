"""Read the storage options of each element and the database models it has."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from functools import cached_property

from protean.core.index import Index
from protean.upgrade_rewrite.class_form import ModuleContext, class_plans
from protean.upgrade_rewrite.classes import ClassRef, ProjectClasses, literal_name
from protean.upgrade_rewrite.forms import Form, Placement
from protean.upgrade_rewrite.held_types import HeldTypes, Unsettled
from protean.upgrade_rewrite.indexes import index_entries, is_raw
from protean.upgrade_rewrite.project import DomainInfo, Project
from protean.upgrade_rewrite.providers import Adapter, adapter
from protean.upgrade_rewrite.scope import class_bindings, last_name
from protean.upgrade_rewrite.source import SourceFile
from protean.upgrade_rewrite.stored_places import StoredPlaces
from protean.upgrade_rewrite.value_object_uses import STORED_KINDS

# The end of the path to the module that declares ``Index``.
_INDEX_FILE = (*Index.__module__.split(".")[:-1], "index.py")


@dataclass(eq=False)
class Option:
    """An option of a class, with the module that sets it."""

    keyword: ast.keyword
    source: SourceFile
    # A call in another module sets the option.
    elsewhere: bool


@dataclass(eq=False)
class RawIndex:
    """An entry of an ``indexes`` option that is or holds a raw index."""

    entry: ast.expr
    option: Option
    # Every entry of the list or tuple. ``None`` when the option holds no such literal,
    # or one that unpacks another list.
    entries: list[ast.expr] | None
    # The entry is an ``Index.from_sql(...)`` call.
    is_call: bool

    @property
    def dialect(self) -> str | None:
        """Return the literal dialect of an ``Index.from_sql(...)`` entry."""
        if not isinstance(self.entry, ast.Call) or not self.is_call:
            return None
        named = {k.arg: k.value for k in self.entry.keywords}
        value = self.entry.args[0] if self.entry.args else named.get("dialect")
        return literal_name(value) or None


@dataclass(eq=False)
class Spot:
    """Where the new models of an element go and what registers them."""

    # The models follow this statement.
    anchor: ast.stmt
    domain: str | None = None
    # The receiver of the ``register()`` line after each model.
    receiver: str | None = None
    # The other calls that a ``register()`` line for each model follows, with their receivers.
    calls: list[tuple[ast.stmt, str]] = field(default_factory=list)


@dataclass(eq=False)
class ModelSet:
    """The database models of one element, by ``database_type``."""

    by_type: dict[str | None, ClassRef] = field(default_factory=dict)
    # Why the source does not settle the models.
    reason: str | None = None


class ModelElements:
    """Answer the storage options, adapter, models and placement of each element."""

    def __init__(self, project: Project, places: StoredPlaces) -> None:
        self.project = project
        self.places = places
        self.classes: ProjectClasses = places.classes
        self._plans: dict[SourceFile, dict[ast.ClassDef, object]] = {}
        self._targets = {project.resolved(path) for path in project.targets}
        self._blocked = {project.resolved(path) for path in project.blocked}

    # --- options ----------------------------------------------------------

    def options(self, ref: ClassRef, *names: str) -> list[Option]:
        """Return each option of ``ref`` that ``names`` spells, from the class or a form."""
        source = ref.module.source
        found = [Option(k, source, elsewhere=False) for k in ref.cls.keywords]
        for form in self.classes.elements(ref.module).declarations(ref.cls):
            found.extend(
                Option(k, form.source or source, elsewhere=form.source is not None)
                for k in form.options
            )
        return [option for option in found if option.keyword.arg in names]

    def raw_indexes(self, ref: ClassRef) -> list[RawIndex]:
        """Return each raw index that an ``indexes`` option of ``ref`` holds."""
        found: list[RawIndex] = []
        for option in self.options(ref, "indexes"):
            module = self.classes.module(option.source)
            value = option.keyword.value
            expression, entries = index_entries(module, value)
            literal = entries if expression is value else None
            if entries is None:
                calls = [n for n in ast.walk(expression) if isinstance(n, ast.expr)]
                entries = [call for call in calls if is_raw(module, call)] or [value]
            found.extend(
                RawIndex(entry, option, literal, is_raw(module, entry))
                for entry in entries
                if self._leads_to_raw(module, entry, ref)
            )
        return found

    def _leads_to_raw(
        self, module: ModuleContext, entry: ast.expr, ref: ClassRef
    ) -> bool:
        """Return whether ``entry`` is a raw index, or leads to one through other names."""
        start = Unsettled(module, entry, ref.cls)
        return is_raw(module, entry) or any(
            (isinstance(node, ast.Attribute) and node.attr == "from_sql")
            or (isinstance(node, ast.Name) and node.id == "RawIndex")
            for step in HeldTypes(self.classes, [start]).steps()
            if not _is_protean_index(step.module, step.node)
            for node in ast.walk(step.node)
        )

    def stored(self) -> list[ClassRef]:
        """Return each class of the project whose element kind a database stores."""
        return [
            ref
            for ref in self.classes.all_classes()
            if self.classes.kind(ref) in STORED_KINDS
        ]

    # --- what stops an edit -------------------------------------------------

    def writable(self, source: SourceFile) -> bool:
        """Return whether the command writes the rewritten text of ``source``."""
        path = self.project.resolved(source.path)
        return path in self._targets and path not in self._blocked

    def locked(self, ref: ClassRef) -> str | None:
        """Return why the command cannot write the class statement of ``ref``."""
        path = self.project.resolved(ref.module.source.path)
        if path not in self._targets:
            return f"`{ref.name}` is in a file outside the path given to the command"
        if path in self._blocked:
            return f"the rewritten file of `{ref.name}` would not compile"
        if self._plan(ref) is None:
            return f"the command leaves the old declaration of `{ref.name}`"
        return None

    def blocked(self, ref: ClassRef) -> str | None:
        """Return why no stored name of the element ``ref`` can move."""
        name = ref.name
        if any(keyword.arg is None for keyword in ref.cls.keywords):
            return f"the class statement of `{name}` unpacks its options with `**`"
        abstract = self.places.abstract(ref)
        if abstract is None:
            return f"the source does not settle whether `{name}` is abstract"
        if abstract:
            return f"`{name}` is abstract, and a database model needs a class that is stored"
        if isinstance(ref.module.source.parents.get(ref.cls), ast.ClassDef):
            return f"`{name}` is declared inside another class"
        if not self.classes.declared_once(ref):
            return f"the module binds `{name}` more than once"
        if self.cached(ref):
            return f"`{name}` is stored in a cache, which takes no database model"
        return self.locked(ref) or self.places.hidden(ref) or self.models(ref).reason

    def cached(self, ref: ClassRef) -> bool:
        """Return whether ``ref`` is a projection that sets a cache."""
        elements = self.classes.elements(ref.module)
        return self.classes.kind(ref) == "Projection" and elements.sets(
            ref.cls, "cache"
        )

    def tableless(self, ref: ClassRef) -> bool:
        """Return whether ``ref`` is abstract or a projection that sets a cache."""
        return self.cached(ref) or self.places.abstract(ref) is True

    def _plan(self, ref: ClassRef) -> object:
        """Return the class-form plan of ``ref``, ``None`` for a left class and ``False`` for no plan."""
        source = ref.module.source
        if source not in self._plans:
            self._plans[source] = {**class_plans(ref.module)}
        return self._plans[source].get(ref.cls, False)

    # --- the adapter --------------------------------------------------------

    def adapter(self, ref: ClassRef) -> Adapter:
        """Return the adapter of the database that stores the element ``ref``."""
        root: ClassRef | None = ref
        seen = set()
        while root is not None and self.classes.kind(root) == "Entity":
            if root in seen:
                return Adapter(None, f"`part_of` of `{ref.name}` names a cycle")
            seen.add(root)
            part_of = self.classes.elements(root.module).option(root.cls, "part_of")
            named = root
            root = (
                self.classes.resolve(root.module, part_of, root.cls)
                if part_of is not None
                else None
            )
            if root is None:
                return Adapter(
                    None, f"the source does not settle the aggregate of `{named.name}`"
                )
        assert root is not None
        option = self.classes.elements(root.module).option(
            root.cls, "database", "provider"
        )
        database = literal_name(option)
        if database is None:
            return Adapter(
                None, f"the `database` option of `{root.name}` is not a string literal"
            )
        path = root.module.source.path
        return adapter(self.project, path, database or "default")

    # --- the models -----------------------------------------------------------

    def models(self, ref: ClassRef) -> ModelSet:
        """Return the database models that the project declares for ``ref``."""
        return self._models.get(ref, ModelSet())

    @cached_property
    def model_classes(self) -> list[ClassRef]:
        """Return each database model class of the project that is not abstract."""
        return [
            ref
            for ref in self.classes.all_classes()
            if self.classes.kind(ref) == "DatabaseModel"
            and self.places.abstract(ref) is not True
        ]

    def database_type(self, model: ClassRef) -> str | None:
        """Return the literal ``database_type``, ``""`` for none and ``None`` when unsettled."""
        elements = self.classes.elements(model.module)
        return literal_name(elements.option(model.cls, "database_type", "database"))

    @cached_property
    def _models(self) -> dict[ClassRef, ModelSet]:
        found: dict[ClassRef, ModelSet] = {}
        unresolved: list[tuple[ClassRef, ast.expr]] = []
        for model in self.model_classes:
            part_of = self._part_of(model)
            if part_of is None:
                continue
            element = self.classes.resolve(model.module, part_of, model.cls)
            if element is None:
                unresolved.append((model, part_of))
            else:
                self._add_model(found.setdefault(element, ModelSet()), element, model)
        for model, part_of in unresolved:
            for element in self._candidates(model, part_of):
                found.setdefault(element, ModelSet()).reason = (
                    f"the source does not settle whether the model `{model.name}` "
                    f"belongs to `{element.name}`"
                )
        return found

    def _part_of(self, model: ClassRef) -> ast.expr | None:
        """Return the value that names the element of ``model``, or the ``**`` value that can hold it."""
        elements = self.classes.elements(model.module)
        stated = elements.option(model.cls, "part_of")
        if stated is not None:
            return stated
        keywords = list(model.cls.keywords)
        for form in elements.declarations(model.cls):
            if isinstance(form.call, ast.Call):
                keywords.extend(form.call.keywords)
        return next((k.value for k in keywords if k.arg is None), None)

    def _add_model(self, models: ModelSet, element: ClassRef, model: ClassRef) -> None:
        """Add ``model`` to the ``models`` of ``element``, or the reason that stops them."""
        database_type = self.database_type(model)
        key = database_type or None
        if not self._registered_with(model, element):
            models.reason = (
                "the source does not settle whether the application registers the "
                f"model `{model.name}`"
            )
        elif database_type is None:
            models.reason = (
                f"the `database_type` of `{model.name}` is not a string literal"
            )
        elif key in models.by_type:
            models.reason = (
                f"`{models.by_type[key].name}` and `{model.name}` are both the "
                f"model of `{element.name}` for one database type"
            )
        else:
            models.by_type[key] = model

    def _registered_with(self, model: ClassRef, element: ClassRef) -> bool:
        """Return whether the statement of ``model`` runs, and in a domain of ``element``."""
        source = model.module.source
        block = source.parents.get(model.cls)
        beside = source is element.module.source and block is source.parents.get(
            element.cls
        )
        if block is not source.tree and not beside:
            return False
        mine, theirs = self._domains(model), self._domains(element)
        return not mine or not theirs or any(info in theirs for info in mine)

    def _domains(self, ref: ClassRef) -> list[DomainInfo]:
        """Return the domains that ``ref`` names, or else the ones of its folder."""
        stated = [option.keyword.value for option in self.options(ref, "domain")]
        forms = self.classes.elements(ref.module).declarations(ref.cls)
        stated.extend(form.receiver for form in forms if form.source is None)
        scope = ref.module.scope
        traced = (scope.trace(receiver, ref.cls) for receiver in stated)
        named = [info for info in traced if info is not None]
        if stated:
            return named
        return self.project.folder_domains(ref.module.source.path)

    def _candidates(self, model: ClassRef, part_of: ast.expr) -> list[ClassRef]:
        """Return each stored element that ``part_of``, which names no single class, can name."""
        stored = self.stored()
        start = Unsettled(model.module, part_of, model.cls)
        reached = {
            step.node
            for step in HeldTypes(self.classes, [start]).steps()
            if isinstance(step.node, ast.ClassDef)
        }
        name = last_name(part_of)
        found = [ref for ref in stored if ref.cls in reached or ref.name == name]
        if found or isinstance(part_of, ast.Constant):
            return found
        path = model.module.scope.import_path(part_of, model.cls)
        return [] if path is not None else stored

    def attributes(self, model: ClassRef) -> set[str]:
        """Return the names that the body of ``model`` or of a class it extends binds."""
        return {
            name
            for each in [model, *self.classes.ancestors(model)]
            for _, names in class_bindings(each.cls)
            for name in names
        }

    # --- placement ------------------------------------------------------------

    def spot(self, ref: ClassRef) -> Spot | str:
        """Return where a new model of ``ref`` goes, or why nothing would register it."""
        cls, source = ref.cls, ref.module.source
        plan = self._plan(ref)
        planned, separate = self._kept_calls(ref, plan)
        calls = sorted([*planned, *separate], key=lambda each: each[0].lineno)
        if not all(source.fills_lines(call) for call, _ in calls):
            return (
                f"the call that registers `{ref.name}` shares its line with other code"
            )
        stated = next((k for k in cls.keywords if k.arg == "domain"), None)
        domain = (
            source.segment(stated.value)
            if stated is not None
            else getattr(plan, "domain", None)
        )
        if domain is not None:
            return Spot(cls, domain=domain, calls=separate)
        register = getattr(plan, "register", None)
        if register is not None:
            return Spot(cls, receiver=register, calls=separate)
        in_folder = bool(self.project.folder_domains(source.path))
        if in_folder and not planned and not ref.module.scope.in_function(cls):
            return Spot(cls, calls=separate)
        if not calls:
            return f"the source does not show which domain registers `{ref.name}`"
        block = source.parents.get(cls)
        beside = [each for each in calls if source.parents.get(each[0]) is block]
        others = [each for each in calls if each not in beside]
        if not beside:
            return Spot(cls, calls=others)
        anchor, receiver = beside[-1]
        return Spot(anchor, receiver=receiver, calls=others)

    def _kept_calls(
        self, ref: ClassRef, plan: object
    ) -> tuple[list[tuple[ast.stmt, str]], list[tuple[ast.stmt, str]]]:
        """Return the ``register()`` calls on ``ref`` in its module that the rewrite keeps.

        The first list holds the call that declares the class, when ``plan`` keeps
        one. The second holds each call that the plan does not cover.
        """
        planned = [f for f in getattr(plan, "forms", []) if not f.is_decorator]
        nodes = {form.node for form in planned}
        kept = [f for f in planned if f.placement is not Placement.FOLDER][:1]
        separate = [
            form
            for form in self.classes.elements(ref.module).forms.get(ref.cls, [])
            if not form.is_decorator and form.node not in nodes
        ]
        return _calls(ref, kept), _calls(ref, separate)


def _is_protean_index(module: ModuleContext, node: ast.AST) -> bool:
    """Return whether ``node`` is the statement of Protean's own ``Index`` class.

    Its body names ``from_sql`` and ``RawIndex``, and a scanned tree can hold it.
    """
    return (
        isinstance(node, ast.ClassDef)
        and node.name == Index.__name__
        and module.source.path.parts[-3:] == _INDEX_FILE
    )


def _calls(ref: ClassRef, forms: list[Form]) -> list[tuple[ast.stmt, str]]:
    """Return the statement of each call form with the text of its receiver."""
    segment = ref.module.source.segment
    return [
        (form.node, segment(form.receiver))
        for form in forms
        if isinstance(form.node, ast.stmt)
    ]
