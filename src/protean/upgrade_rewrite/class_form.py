"""The class-form pass: rewrite each old element declaration as a class statement.

The rules follow ADR-0051 decisions 1 to 4. The pass reads one module and
returns edits, one finding per old form and its import changes.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from protean.upgrade_rewrite import findings as codes
from protean.upgrade_rewrite.elements import BaseNames
from protean.upgrade_rewrite.findings import OldForm, old_form
from protean.upgrade_rewrite.forms import (
    EQUIVALENT_BASES,
    REGISTER,
    Form,
    ModuleForms,
    Placement,
    Placer,
    collect,
    left_abstract,
    left_beside,
    left_in_raises,
    left_late,
    left_other_module,
    left_registered_abstract,
    left_registration,
    left_several,
    left_unpacked,
    left_unsettled_class,
)
from protean.upgrade_rewrite.imports import (
    BASE_NAMES,
    FIELD_ALIAS,
    FIELD_MODULES,
    LINE_LIMIT,
    Alias,
    ImportChanges,
    insert_after,
    merge,
    render_from,
)
from protean.upgrade_rewrite.module_moves import ModuleMoves
from protean.upgrade_rewrite.project import Project
from protean.upgrade_rewrite.scope import FUNCTIONS, Scope, last_name, type_params_read
from protean.upgrade_rewrite.source import COMPOUND, Edit, SourceFile


@dataclass
class ModuleContext:
    """One parsed module of a project, as a pass reads it."""

    source: SourceFile
    project: Project
    scope: Scope = field(init=False)
    # The start and end of each field statement that the field pass replaces.
    rewritten_fields: list[tuple[int, int]] = field(default_factory=list)
    # The names that become class statements in the place of an assignment.
    assigned_classes: set[str] = field(default_factory=set)
    # The field pass writes a class that extends ``ValueObject``.
    writes_value_object: bool = False
    # The names that leave an import whose ``Base*`` names the class-form pass moves.
    unused_beside_base: set[str] = field(default_factory=set)
    # The import changes of the passes that already ran.
    added: ImportChanges = field(default_factory=ImportChanges)

    def __post_init__(self) -> None:
        self.scope = Scope.of(self.source, self.project)


@dataclass
class _Plan:
    """The rewrite of one class and the old forms that name it."""

    cls: ast.ClassDef
    forms: list[Form]
    kind: str | None
    # The receiver text that ``domain=`` names, if the class states a domain.
    domain: str | None = None
    # The receiver text of the ``register(X)`` line the fixture rule adds.
    register: str | None = None
    # ``register(X)`` refuses an abstract class, so the rewrite writes no such call.
    abstract: bool = False


class ClassFormPass:
    """Rewrite decorators, ``register()`` options and ``Base*`` names."""

    def run(
        self, module: ModuleContext
    ) -> tuple[list[Edit], list[OldForm], ImportChanges]:
        """Return the edits, old forms and import changes for ``module``."""
        return _Rewriter(module).run()


def class_plans(module: ModuleContext) -> dict[ast.ClassDef, _Plan | None]:
    """Return the rewrite of each class of ``module`` that an old form names.

    ``None`` marks a class whose old declaration the pass leaves unchanged. A class
    that needs no rewrite has no entry.
    """
    rewriter = _Rewriter(ModuleContext(module.source, module.project))
    forms = collect(rewriter.scope)
    rewriter._base_imports()
    plans: dict[ast.ClassDef, _Plan | None] = {
        plan.cls: plan for plan in rewriter._plans(forms)
    }
    for cls, class_forms in forms.by_class.items():
        if any(form.declares for form in class_forms):
            plans.setdefault(cls, None)
    return plans


def class_form_imports(module: ModuleContext) -> ImportChanges:
    """Return the import changes of the pass when ``module`` gets a written ``ValueObject`` class."""
    context = ModuleContext(module.source, module.project, writes_value_object=True)
    return _Rewriter(context).run()[2]


def unused_domain_imports(
    module: ModuleContext, edits: list[Edit]
) -> dict[ast.ImportFrom, set[str]]:
    """Return the domain objects that each import no longer needs to bind after ``edits``."""
    source = module.source
    try:
        rewritten = ast.parse(source.apply(edits))
    except SyntaxError:
        # The scan parses the rewritten text again and leaves the file unwritten.
        return {}
    after = {n.id for n in ast.walk(rewritten) if isinstance(n, ast.Name)}
    before = {n.id for n in ast.walk(source.tree) if isinstance(n, ast.Name)}
    unused = before - after - _exported(source.tree)
    found = {}
    for statement in source.tree.body:
        if not isinstance(statement, ast.ImportFrom):
            continue
        dropped = {
            alias.asname or alias.name
            for alias in statement.names
            if (alias.asname or alias.name) in unused
            and _is_domain(module, statement, alias.name)
        }
        if dropped:
            found[statement] = dropped
    return found


def _is_domain(module: ModuleContext, statement: ast.ImportFrom, name: str) -> bool:
    """Return whether ``statement`` imports ``name`` from a file that declares it as a domain."""
    file = module.project.resolve_import(
        module.source.path, statement.module, statement.level
    )
    return file is not None and module.project.domain(file, name) is not None


def in_raises(source: SourceFile, node: ast.AST) -> bool:
    """Return whether a ``with`` block of the same function that calls ``raises`` holds ``node``."""
    parent = source.parents.get(node)
    while parent is not None and not isinstance(parent, (*FUNCTIONS, ast.ClassDef)):
        if isinstance(parent, (ast.With, ast.AsyncWith)) and any(
            isinstance(item.context_expr, ast.Call)
            and last_name(item.context_expr.func) == "raises"
            for item in parent.items
        ):
            return True
        parent = source.parents.get(parent)
    return False


def deleted_registrations(module: ModuleContext, name: str) -> list[ast.stmt]:
    """Return each ``register(<name>)`` statement that the pass deletes for a class written as ``name``."""
    placer = Placer(module.scope, module.project)
    return [
        form.node
        for form in collect(module.scope).unmatched
        if form.class_name == name
        and isinstance(form.node, ast.stmt)
        and not (form.options or form.unpacked or form.kind)
        and placer.place(form) is Placement.FOLDER
        and not in_raises(module.source, form.node)
    ]


class _Rewriter:
    def __init__(self, module: ModuleContext) -> None:
        self.source = module.source
        self.scope = module.scope
        self.project = module.project
        self.module = module
        self.rewritten_fields = module.rewritten_fields
        self.placer = Placer(self.scope, self.project)
        self.edits: list[Edit] = []
        self.base_renames: list[Edit] = []
        self.field_renames: list[Edit] = []
        self.found: list[OldForm] = []
        self.needed: dict[Alias, None] = {}
        self.rename_nodes: dict[int, ast.Name] = {}
        self.bases = BaseNames(self.scope)
        # Each ``Base*`` import, its new text (``None`` when deleted) and the short names it moves.
        self.base_imports: list[tuple[ast.ImportFrom, str | None, list[Alias]]] = []
        self.alias_field = False
        self.protean_line: str | None = None
        self.changes = ImportChanges()
        moves = self.project.moves
        self.moves = moves.module(self.source) if moves is not None else ModuleMoves()
        # The lines the pass adds after a line of the source, by line number.
        self.insertions: dict[int, list[str]] = {}
        # The statements whose lines the pass deletes.
        self.deleted: set[ast.stmt] = set()

    def run(self) -> tuple[list[Edit], list[OldForm], ImportChanges]:
        forms = collect(self.scope)
        self._base_imports()
        plans = self._plans(forms)
        self._need_moved_names()
        if self.module.writes_value_object:
            self._need("ValueObject")
        self._field_alias()
        self._protean_import()
        for cls, lines in self.moves.lines.items():
            self._add_body_lines(cls, lines)
        for plan in plans:
            self._write_plan(plan)
        self._write_moves(plans)
        self.edits.extend(
            insert_after(self.source, lineno, "".join(texts))
            for lineno, texts in self.insertions.items()
        )
        self._base_import_findings()
        final = self._final_edits()
        self._rename_findings(final)
        self._attribute_findings(final)
        self.found.sort(key=lambda f: _line_of(f))
        return final, self.found, self.changes

    # --- text helpers ----------------------------------------------------

    def _renames(self) -> list[Edit]:
        return self.base_renames + self.field_renames

    def _text(self, start: int, end: int) -> str:
        """Return the source from ``start`` to ``end`` with the name renames applied."""
        return self.source.apply(self._renames(), start, end)

    def _node_text(self, node: ast.AST) -> str:
        return self._text(self.source.start(node), self.source.end(node))

    def _add(
        self,
        code: str,
        start: int,
        end: int,
        remediation: str,
        *,
        left: bool = False,
    ) -> None:
        self.found.append(
            old_form(
                code,
                self.source.path,
                self.source.lineno_of(start),
                detail=self.source.text[start:end],
                remediation=remediation,
                left=left,
            )
        )

    def _form_span(self, form: Form) -> tuple[int, int]:
        """Return the old text of a form: a decorator with its class header, or a call."""
        if form.is_decorator and form.class_node is not None:
            lineno = form.node.lineno  # type: ignore[attr-defined]
            start = self.source.line_start(lineno) + len(self.source.indent(lineno))
            return start, self.source.header_end(form.class_node)
        return self.source.start(form.node), self.source.end(form.node)

    def _leave(self, form: Form, reason: str) -> None:
        self._add(form.code, *self._form_span(form), reason, left=True)

    # --- planning --------------------------------------------------------

    def _plans(self, forms: ModuleForms) -> list[_Plan]:
        plans = []
        for cls, class_forms in forms.by_class.items():
            plan = self._plan(cls, class_forms)
            if plan is not None:
                plans.append(plan)
        for form in forms.unmatched:
            self._unmatched(form)
        return plans

    def _plan(self, cls: ast.ClassDef, class_forms: list[Form]) -> _Plan | None:
        declaring = [f for f in class_forms if f.declares]
        plain = [f for f in class_forms if not f.declares]
        if not self._settled(cls, declaring):
            return None
        kind = next((f.kind for f in declaring if f.kind), None)
        if kind is not None and self.bases.foreign(kind):
            for form in declaring:
                self._leave(form, _left_foreign(kind))
            return None
        plan = _Plan(cls, declaring, kind)
        decorator = next((f for f in declaring if f.is_decorator), None)
        if decorator is not None:
            self._place_plan(plan, decorator)
        if declaring and not self._settle_abstract(plan, plain):
            return None
        for form in plain:
            self._plan_plain(plan, form)
        if not plan.forms:
            return None
        if plan.kind and not self._has_kind(cls, plan.kind):
            self._need(plan.kind)
        return plan

    def _settle_abstract(self, plan: _Plan, plain: list[Form]) -> bool:
        """Write no ``register(X)`` call for an abstract class.

        Returns ``False``, and lists each form as left, in these cases:

        - The class statement would refuse the value of ``abstract``.
        - The class is abstract, and the rewritten module would raise.
        - The rewrite would write or keep a ``register()`` call, and the source
          does not say whether the class is abstract.
        """
        name = plan.cls.name
        value = _abstract_value(plan)
        writes_call = plan.domain is None and any(
            form.placement is not Placement.FOLDER for form in plan.forms
        )
        if value is None:
            # ``class Base(Aggregate, **OPTIONS)`` can pass ``abstract``.
            unpacks = any(k.arg is None for k in plan.cls.keywords)
            unsettled = writes_call and unpacks
        elif isinstance(value, ast.Constant):
            unsettled = not isinstance(value.value, bool)
        else:
            unsettled = writes_call or self._keeps_plain(plan, plain)
        if unsettled:
            return self._leave_all(plan, left_abstract(name))
        if isinstance(value, ast.Constant) and value.value:
            plan.abstract = True
            plan.register = None
            if self._keeps_plain(plan, plain):
                return self._leave_all(plan, left_registered_abstract(name))
        return True

    def _keeps_plain(self, plan: _Plan, plain: list[Form]) -> bool:
        """Return whether the rewrite keeps a call in ``plain`` that a test does not expect to fail."""
        return any(
            not self._deletes_plain(plan, form)
            and not in_raises(self.source, form.node)
            for form in plain
        )

    def _leave_all(self, plan: _Plan, reason: str) -> bool:
        """List each form of ``plan`` as left, and return ``False``."""
        for form in plan.forms:
            self._leave(form, reason)
        return False

    def _plan_plain(self, plan: _Plan, form: Form) -> None:
        """Add a ``register()`` call with no options to ``plan`` when the rewrite deletes it."""
        placement = self.placer.place(form)
        if isinstance(placement, str):
            self._leave_in_folder(form, placement)
        elif self._deletes_plain(plan, form):
            form.placement = placement
            plan.forms.append(form)
        elif not in_raises(self.source, form.node) and not self._names_its_class(form):
            self._leave_in_folder(form, left_unsettled_class(form))

    def _deletes_plain(self, plan: _Plan, form: Form) -> bool:
        """Return whether the rewrite of ``plan`` deletes a ``register()`` call with no options.

        A call in a ``raises`` block stays, because the test expects it to fail. So
        does a call that can name another class.
        """
        if in_raises(self.source, form.node) or not self._names_its_class(form):
            return False
        registered = plan.domain is not None or plan.register is not None
        placement = self.placer.place(form)
        return placement is Placement.FOLDER or (
            registered and isinstance(placement, Placement)
        )

    def _settled(self, cls: ast.ClassDef, declaring: list[Form]) -> bool:
        """Return whether the placed forms give ``cls`` one kind and one set of options.

        A form with no options and a form with options merge into one class
        statement, as ``@d.aggregate`` and ``d.register(X, stream_category=...)`` do.
        """
        with_options = [f for f in declaring if f.options or f.unpacked]
        kinds = [f for f in declaring if f.kind]
        if (
            len(with_options) > 1
            or len(kinds) > 1
            or any(self._conflicts(cls, f) for f in with_options)
        ):
            for form in declaring:
                self._leave(form, left_several(cls.name))
            return False
        placed = [self._placed(form) for form in declaring]
        if not all(placed):
            for form, ok in zip(declaring, placed, strict=True):
                if ok:
                    self._leave(form, left_beside(cls.name))
            return False
        return True

    def _place_plan(self, plan: _Plan, decorator: Form) -> None:
        receiver = self.source.segment(decorator.receiver)
        if decorator.placement is Placement.DOMAIN:
            plan.domain = receiver
        elif decorator.placement is Placement.FIXTURE:
            plan.register = receiver

    def _placed(self, form: Form) -> bool:
        """Set the placement of ``form``, or list it as left and return ``False``."""
        if form.unpacked:
            self._leave(form, left_unpacked(form.class_name))
            return False
        if form.registration_arguments:
            self._leave(form, left_registration(form))
            return False
        if not form.is_decorator and in_raises(self.source, form.node):
            # The class statement can raise the error outside the block.
            self._leave(form, left_in_raises(form.class_name))
            return False
        late = self._late_reason(form)
        if late:
            self._leave(form, late)
            return False
        placement = self.placer.place(form)
        if isinstance(placement, str):
            self._leave(form, placement)
            return False
        if not self._names_its_class(form):
            self._leave(form, left_unsettled_class(form))
            return False
        form.placement = placement
        return True

    def _names_its_class(self, form: Form) -> bool:
        """Return whether the source settles the class of ``form``, as it does for a decorator."""
        cls = form.class_node
        if form.is_decorator or cls is None:
            return True
        assert isinstance(form.node, ast.stmt)
        return self.scope.settles_class(cls, form.node, self._registrations[cls])

    @cached_property
    def _registrations(self) -> dict[ast.ClassDef, list[ast.AST]]:
        """Return the nodes of the old forms that name each class."""
        by_class = collect(self.scope).by_class
        return {cls: [form.node for form in forms] for cls, forms in by_class.items()}

    def _late_reason(self, form: Form) -> str | None:
        """Return why the class statement cannot read the options of ``form``, or ``None`` when it can."""
        cls, at = form.class_node, form.node
        assert cls is not None
        values = [keyword.value for keyword in form.options]
        if form.is_decorator:
            # A decorator runs outside the type parameters of its class.
            hidden = [n for v in values for n in type_params_read(v, cls)]
            return left_late(form, [], hidden) if hidden else None
        assert isinstance(at, ast.stmt)
        shadowed = [n for v in values for n in self.scope.shadowed_names(v, cls, at)]
        late = [n for v in values for n in self.scope.late_names(v, cls, at)]
        if not shadowed and not late:
            return None
        return left_late(form, late, shadowed)

    @staticmethod
    def _conflicts(class_node: ast.ClassDef, form: Form) -> bool:
        """Return whether ``form`` and the class statement both set one option."""
        stated = {_option_name(k.arg) for k in class_node.keywords if k.arg}
        return any(_option_name(k.arg) in stated for k in form.options if k.arg)

    def _unmatched(self, form: Form) -> None:
        """List a call on a class this module does not declare.

        The command cannot rewrite a class in another module from here, so it
        leaves each such call. Inside a domain's folder, a ``register()`` call
        with no options goes when the class's module is in the same folder, and
        stays listed when the command cannot find the class's module. A call in a
        ``raises`` block stays, because the test expects it to fail.
        """
        if form.unpacked:
            self._leave(form, left_unpacked(form.class_name))
        elif form.registration_arguments:
            self._leave(form, left_registration(form))
        elif form.class_name in self.module.assigned_classes:
            self._assigned(form)
        elif form.options or form.kind is not None:
            self._leave(form, left_other_module(form))
        else:
            placement = self.placer.place(form)
            if isinstance(placement, str):
                self._leave_in_folder(form, placement)
            elif placement is Placement.FOLDER and not in_raises(
                self.source, form.node
            ):
                origin = self._class_file(form.class_name)
                folder = self.project.folder_domains(self.source.path)
                if origin is None:
                    form.code = codes.OLD_REGISTER_IN_FOLDER
                    self._leave(form, left_other_module(form))
                elif self.project.folder_domains(origin) == folder:
                    form.placement = Placement.FOLDER
                    self._delete_call(form)

    def _assigned(self, form: Form) -> None:
        """Rewrite a call on a class that the field pass writes in this run."""
        if form.options or form.kind is not None:
            self._leave(
                form,
                f"Left unchanged: `{form.class_name}` becomes a class statement in this run. Run the command again to move the options there.",
            )
            return
        placement = self.placer.place(form)
        if isinstance(placement, str):
            self._leave_in_folder(form, placement)
        elif placement is Placement.FOLDER and not in_raises(self.source, form.node):
            form.placement = placement
            self._delete_call(form)

    def _leave_in_folder(self, form: Form, reason: str) -> None:
        """List a ``register()`` call with no options that the command cannot place.

        Outside every domain folder such a call is how the class form registers
        a class, so only a call inside a folder is an old form.
        """
        if self.project.folder_domains(self.source.path):
            form.code = codes.OLD_REGISTER_IN_FOLDER
            self._leave(form, reason)

    def _class_file(self, name: str) -> Path | None:
        """Return the file that declares the class a module-level ``from`` import binds to ``name``."""
        imported = self.scope.imported.get(name)
        if imported is None:
            return None
        module, level, imported_name = imported
        file = self.project.resolve_import(self.source.path, module, level)
        return self.project.class_file(file, imported_name) if file else None

    # --- names -----------------------------------------------------------

    def _has_kind(self, cls: ast.ClassDef, kind: str) -> bool:
        accepted = {kind, *EQUIVALENT_BASES.get(kind, ())}
        return any(self.bases.short(base) in accepted for base in cls.bases)

    def _need(self, name: str, asname: str | None = None) -> None:
        """Ask for ``name`` in the module's ``from protean import ...`` line."""
        local = asname or name
        if (name, asname) in self.needed:
            return
        binding = self.bases.from_import(local)
        if binding == ("protean", name):
            return
        if binding is None:
            if self._defined(local):
                return
        elif binding[0] in FIELD_MODULES and local == "ValueObject":
            self.alias_field = True
        elif binding[1] not in BASE_NAMES:
            return
        self.needed[(name, asname)] = None

    def _defined(self, name: str) -> bool:
        """Return whether the module binds ``name`` at module level other than by a ``from`` import."""
        return name in self.scope.module_names or name in self.scope.modules

    def _rename_loads(
        self, name: str, new: str, within: ast.AST | None, into: list[Edit]
    ) -> None:
        """Rename each load of ``name`` that a binding at ``within`` holds.

        ``within`` is the function of a local import, or ``None`` for the module.
        """
        for node in self._loads(name, within):
            start = self.source.start(node)
            self.rename_nodes[start] = node
            into.append(Edit(start, self.source.end(node), new))

    def _loads(self, name: str, within: ast.AST | None) -> list[ast.Name]:
        """Return each use of ``name`` that the binding at ``within`` holds."""
        return [
            node
            for node in ast.walk(within or self.source.tree)
            if isinstance(node, ast.Name)
            and node.id == name
            and not self.scope.is_local(name, node, within)
        ]

    # --- Base* imports ---------------------------------------------------

    def _base_imports(self) -> None:
        for node in ast.walk(self.source.tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.level == 0
                and (node.module or "").startswith("protean.")
                and any(a.name in BASE_NAMES for a in node.names)
            ):
                self._base_import(node)

    def _base_import(self, statement: ast.ImportFrom) -> None:
        functions = self.scope.enclosing_functions(statement)
        within = functions[0] if functions else None
        clashes = [
            alias
            for alias in statement.names
            if alias.name in BASE_NAMES
            and alias.asname is None
            and self.bases.foreign(BASE_NAMES[alias.name])
        ]
        for alias in clashes:
            short = BASE_NAMES[alias.name]
            self._add(
                codes.OLD_BASE_NAME,
                *self._span(statement),
                _left_foreign(short),
                left=True,
            )
        kept = [
            (alias.name, alias.asname)
            for alias in statement.names
            if (alias.name not in BASE_NAMES or alias in clashes)
            and alias.name not in self.module.unused_beside_base
        ]
        moved = [
            self._move_base(statement, alias, within)
            for alias in statement.names
            if alias.name in BASE_NAMES and alias not in clashes
        ]
        if not moved:
            return
        text = self._base_import_text(statement, kept, moved, within)
        self.base_imports.append((statement, text, moved))
        if text is None:
            self.edits.append(self._delete(statement))
        else:
            self.edits.append(Edit(*self._span(statement), text))

    def _move_base(
        self, statement: ast.ImportFrom, alias: ast.alias, within: ast.AST | None
    ) -> Alias:
        """Bind ``alias`` to its short name, rename its uses and return its new import."""
        short = BASE_NAMES[alias.name]
        self.bases.bindings[alias.asname or alias.name] = short
        if alias.asname is None:
            # A use where a function binds the short name keeps the old name as an
            # alias, and so does each use when the scope of the import, or a class
            # inside it, binds the old name again: a use may then read that binding.
            if self._bound_again(alias.name, statement, within) or any(
                self.scope.is_local(short, node, within, inclusive=True)
                for node in self._loads(alias.name, within)
            ):
                return short, alias.name
            self._rename_loads(alias.name, short, within, self.base_renames)
        return short, alias.asname if alias.asname != short else None

    def _bound_again(
        self, name: str, statement: ast.ImportFrom, within: ast.AST | None
    ) -> bool:
        """Return whether another node binds ``name`` where a renamed use reads it.

        A binding in a function inside ``within`` does not count: ``_loads``
        leaves the uses in that function unchanged.
        """
        for node in ast.walk(within or self.source.tree):
            if node in (statement, within) or not _binds(node, name):
                continue
            functions = self.scope.enclosing_functions(node)
            if within is not None:
                functions = functions[: functions.index(within)]
            if not functions:
                return True
        return False

    def _base_import_text(
        self,
        statement: ast.ImportFrom,
        kept: list[Alias],
        moved: list[Alias],
        within: ast.AST | None,
    ) -> str | None:
        """Return the import text that replaces ``statement``, or ``None`` to delete it.

        An import inside a function or a block, such as ``if TYPE_CHECKING:``,
        imports the short names in place. An import at the top level of the
        module adds them to the module's ``from protean import``.
        """
        indent = self.source.indent(statement.lineno)
        newline = self.source.newline
        text = (
            render_from(statement.module or "", kept, indent, newline) if kept else None
        )
        if within is not None or not isinstance(
            self.source.parents.get(statement), ast.Module
        ):
            protean = render_from("protean", moved, indent, newline)
            return f"{text}{newline}{indent}{protean}" if text else protean
        for short, asname in moved:
            self._need(short, asname)
        return text

    def _base_import_findings(self) -> None:
        for statement, text, moved in self.base_imports:
            fix = text or self.protean_line or render_from("protean", moved)
            self._add(codes.OLD_BASE_NAME, *self._span(statement), fix)

    # --- the ValueObject field --------------------------------------------

    def _field_alias(self) -> None:
        """Free the name ``ValueObject`` for the base once the module needs it.

        The uses of the field that the field pass leaves take the name
        ``EmbeddedValueObject``, and so does the import that ``__all__`` lists. With
        neither, the import of the field goes.
        """
        if not self.alias_field:
            return
        renames: list[Edit] = []
        self._rename_loads("ValueObject", FIELD_ALIAS, None, renames)
        self.field_renames = [
            rename
            for rename in renames
            if not any(s <= rename.start < e for s, e in self.rewritten_fields)
        ]
        kept = bool(self.field_renames) or "ValueObject" in _exported(self.source.tree)
        for statement in self.source.tree.body:
            if not (
                isinstance(statement, ast.ImportFrom)
                and statement.module in FIELD_MODULES
                and any(
                    a.name == "ValueObject" and not a.asname for a in statement.names
                )
            ):
                continue
            module = statement.module or ""
            self.changes.discard(module, "ValueObject")
            if kept:
                self.changes.require(module, "ValueObject", FIELD_ALIAS)

    # --- the protean import ----------------------------------------------

    def _protean_import(self) -> None:
        if not self.needed:
            return
        added = list(self.needed)
        for name, asname in added:
            self.changes.require("protean", name, asname)
        newline = self.source.newline
        for statement in self.source.tree.body:
            if (
                isinstance(statement, ast.ImportFrom)
                and statement.module == "protean"
                and statement.level == 0
            ):
                existing = [(a.name, a.asname) for a in statement.names]
                self.protean_line = render_from(
                    "protean", merge(existing, added), "", newline
                )
                return
        self.protean_line = render_from("protean", merge([], added), "", newline)

    # --- writing a plan --------------------------------------------------

    def _write_plan(self, plan: _Plan) -> None:
        header = self._write_header(plan)
        # A class that states its domain, or gets the fixture rule's
        # ``register()`` line, needs no other call to register it. An abstract
        # class takes none, because ``register()`` refuses it.
        unneeded = plan.domain is not None or plan.register is not None or plan.abstract
        for form in plan.forms:
            if form.is_decorator:
                self._write_decorator(form, header or "")
            elif form.placement is Placement.FOLDER or unneeded:
                self._delete_call(form, abstract=plan.abstract)
            else:
                self._write_register_call(form)
                unneeded = True
        if plan.register is not None:
            cls = plan.cls
            indent = self.source.indent(cls.lineno)
            newline = self.source.newline
            # A blank line before, or two at module level, as ruff and black write them.
            blank = newline if indent else newline * 2
            line = f"{blank}{indent}{plan.register}.{REGISTER}({cls.name}){newline}"
            self._insert_after(cls, line)

    def _write_header(self, plan: _Plan) -> str | None:
        """Rewrite the class statement of ``plan`` when a form declares, and return it."""
        if not any(f.declares for f in plan.forms):
            return None
        header = self._header(plan)
        cls = plan.cls
        start, end = self.source.start(cls), self.source.header_end(cls)
        self.edits.append(Edit(start, end, header))
        if not any(f.is_decorator for f in plan.forms) and any(
            start <= r.start < end for r in self.base_renames
        ):
            self._add(codes.OLD_BASE_NAME, start, end, header)
        return header

    def _header(self, plan: _Plan) -> str:
        cls = plan.cls
        head = self._text(self.source.start(cls), self.source.class_name_end(cls))
        bases = [self._node_text(base) for base in cls.bases]
        if plan.kind and not self._has_kind(cls, plan.kind):
            bases.append(plan.kind)
        keywords = [f"domain={plan.domain}"] if plan.domain else []
        keywords.extend(self._options(plan))
        parts = bases + keywords
        if not parts:
            return f"{head}:"
        indent = self.source.indent(cls.lineno)
        line = f"{head}({', '.join(parts)}):"
        if len(indent) + len(line) <= LINE_LIMIT:
            return line
        newline = self.source.newline
        inner = "".join(f"{indent}    {part},{newline}" for part in parts)
        return f"{head}({newline}{inner}{indent}):"

    def _options(self, plan: _Plan) -> list[str]:
        """Return the class keywords: the form's options, then the class statement's own."""
        keywords = [k for f in plan.forms for k in f.options]
        keywords.extend(plan.cls.keywords)
        names = {k.arg for k in keywords}
        texts = []
        for keyword in keywords:
            if keyword.arg == "is_event_sourced":
                if "event_sourced" not in names:
                    texts.append(f"event_sourced={self._node_text(keyword.value)}")
            elif keyword in self.moves.replaced:
                text = self.moves.replaced[keyword]
                if text is not None:
                    texts.append(text)
            else:
                texts.append(self._node_text(keyword))
        return texts + self.moves.added.get(plan.cls, [])

    # --- database models -------------------------------------------------

    def _need_moved_names(self) -> None:
        for name in sorted(self.moves.names):
            self._need(name)
        if self.moves.alias:
            self.changes.aliased["sqlalchemy"] = "sa"

    def _insert_after(self, statement: ast.stmt, text: str) -> None:
        lineno = statement.end_lineno or statement.lineno
        self.insertions.setdefault(lineno, []).append(text)

    def _add_body_lines(self, cls: ast.ClassDef, lines: list[str]) -> None:
        """Add ``lines`` at the end of the body of ``cls``."""
        newline = self.source.newline
        first, last = cls.body[0], cls.body[-1]
        header_end = self.source.header_end(cls)
        one_line = first.lineno == self.source.lineno_of(header_end - 1)
        if one_line:
            indent = f"{self.source.indent(cls.lineno)}    "
        else:
            indent = self.source.indent(first.lineno)
        if len(cls.body) == 1 and _is_placeholder(first):
            text = f"{newline}{indent}".join(lines)
            if one_line:
                self.edits.append(
                    Edit(header_end, self.source.end(first), f"{newline}{indent}{text}")
                )
            else:
                self.edits.append(Edit(*self._span(first), text))
            return
        if one_line:
            start = self.source.start(first)
            self.edits.append(Edit(header_end, start, newline + indent))
        self._insert_after(last, "".join(f"{indent}{line}{newline}" for line in lines))

    def _write_moves(self, plans: list[_Plan]) -> None:
        """Write the class options and models that ``plans`` do not hold, and list each move."""
        written = {p.cls for p in plans if any(f.declares for f in p.forms)}
        changed = {
            cls: None
            for cls in ast.walk(self.source.tree)
            if isinstance(cls, ast.ClassDef)
            and cls not in written
            and (
                cls in self.moves.added
                or any(k in self.moves.replaced for k in cls.keywords)
            )
        }
        for cls in changed:
            span = self.source.start(cls), self.source.header_end(cls)
            self.edits.append(Edit(*span, self._header(_Plan(cls, [], None))))
        for statement, texts in self.moves.after.items():
            for text in texts:
                self._insert_after(statement, text)
        for move in self.moves.found:
            self._add(
                move.code, *self._span(move.node), move.remediation, left=move.left
            )

    def _write_decorator(self, form: Form, header: str) -> None:
        lineno = form.node.lineno  # type: ignore[attr-defined]
        end = form.node.end_lineno  # type: ignore[attr-defined]
        self.edits.append(
            Edit(self.source.line_start(lineno), self.source.line_start(end + 1), "")
        )
        self._add(form.code, *self._form_span(form), header)

    def _delete_call(self, form: Form, *, abstract: bool = False) -> None:
        """Delete the call of ``form``, or put the class name in its place when it is assigned.

        ``abstract`` says that the class is abstract after the rewrite.
        """
        statement = form.node
        assert isinstance(statement, ast.stmt)
        if _only_names(statement, form.class_name):
            self.edits.append(self._delete(statement))
        else:
            self.edits.append(Edit(*self._span(form.call), form.class_name))
        if form.code == codes.OLD_REGISTER_OPTIONS and not form.options:
            form.code = codes.OLD_REGISTER_IN_FOLDER
            fix = (
                f"Delete this call. {form.class_name} gets its domain from its folder."
            )
        elif form.options or form.code == codes.OLD_REGISTER_DATABASE_MODEL:
            fix = (
                "Delete this call. Its options move to the class statement of "
                f"{form.class_name}."
            )
            if abstract:
                fix += (
                    f" {form.class_name} is abstract, so the domain's registry "
                    f"no longer holds it."
                )
        elif abstract:
            fix = (
                f"Delete this call. {form.class_name} is abstract, and "
                "`register()` refuses an abstract class."
            )
        else:
            fix = (
                f"Delete this call. {form.class_name} gets its domain from its folder."
            )
        self._add(form.code, *self._span(statement), fix)

    def _write_register_call(self, form: Form) -> None:
        receiver = self.source.segment(form.receiver)
        edit = Edit(*self._span(form.call), f"{receiver}.{REGISTER}({form.class_name})")
        self.edits.append(edit)
        span = self._span(form.node)
        self._add(form.code, *span, self.source.apply([edit], *span))

    # --- statements ------------------------------------------------------

    def _span(self, node: ast.AST) -> tuple[int, int]:
        return self.source.start(node), self.source.end(node)

    def _delete(self, statement: ast.stmt) -> Edit:
        """Return the edit that deletes ``statement``, with its lines when it fills them.

        The last statement left in a block becomes ``pass``.
        """
        if self._last_left(statement) or not self.source.fills_lines(statement):
            return Edit(*self._span(statement), "pass")
        self.deleted.add(statement)
        end_lineno = statement.end_lineno or statement.lineno
        return self.source.delete_lines(statement.lineno, end_lineno)

    def _last_left(self, statement: ast.stmt) -> bool:
        """Return whether deleting ``statement`` would empty its block, after the deletions so far.

        A module can be empty, so its statements give ``False``.
        """
        parent = self.source.parents.get(statement)
        if parent is None or isinstance(parent, ast.Module):
            return False
        for name in ("body", "orelse", "finalbody"):
            block = getattr(parent, name, None)
            if isinstance(block, list) and statement in block:
                return all(s is statement or s in self.deleted for s in block)
        return False

    # --- final edits and follow-on findings ------------------------------

    def _final_edits(self) -> list[Edit]:
        """Return the edits, with each rename inside a rewritten span dropped."""
        spans = [(e.start, e.end) for e in self.edits if e.start < e.end]

        def outside(rename: Edit) -> bool:
            return not any(s <= rename.start and rename.end <= e for s, e in spans)

        return [*self.edits, *filter(outside, self._renames())]

    def _region(self, node: ast.AST) -> tuple[int, int]:
        """Return the span a finding on ``node`` marks.

        That is the header of a compound statement, a decorator, or a whole
        simple statement.
        """
        offset = self.source.start(node)
        current = node
        while not isinstance(current, (ast.stmt, ast.ExceptHandler, ast.match_case)):
            current = self.source.parents[current]
        if not isinstance(current, COMPOUND):
            return self._span(current)
        if offset < self.source.header_start(current):
            decorator = next(
                d
                for d in getattr(current, "decorator_list", [])
                if self.source.start(d) <= offset < self.source.end(d)
            )
            return self._span(decorator)
        return self.source.header_start(current), self.source.header_end(current)

    def _rename_findings(self, final: list[Edit]) -> None:
        kept = {(e.start, e.end) for e in final}
        regions: dict[tuple[int, int], None] = {}
        for rename in self.base_renames:
            if (rename.start, rename.end) not in kept:
                continue
            regions[self._region(self.rename_nodes[rename.start])] = None
        for start, end in regions:
            fix = self.source.apply(final, start, end)
            self._add(codes.OLD_BASE_NAME, start, end, fix)

    def _attribute_findings(self, final: list[Edit]) -> None:
        """List each ``Base*`` name reached through an imported ``protean`` module, and leave it."""
        modules = self.bases.module_names
        regions: dict[tuple[int, int], str] = {}
        for node in ast.walk(self.source.tree):
            if not (isinstance(node, ast.Attribute) and node.attr in BASE_NAMES):
                continue
            root = node.value
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name) and root.id in modules:
                regions.setdefault(self._region(node), node.attr)
        for (start, end), name in regions.items():
            short = BASE_NAMES[name]
            reason = (
                f"Left unchanged: `{name}` is reached through an attribute "
                f"reference. Write `{short}` and import it with "
                f"`from protean import {short}`."
            )
            self._add(codes.OLD_BASE_NAME, start, end, reason, left=True)


def _is_placeholder(statement: ast.stmt) -> bool:
    """Return whether ``statement`` is ``pass`` or ``...``."""
    return isinstance(statement, ast.Pass) or (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Constant)
        and statement.value.value is Ellipsis
    )


def _option_name(name: str) -> str:
    return "event_sourced" if name == "is_event_sourced" else name


def _only_names(statement: ast.stmt, name: str) -> bool:
    """Return whether deleting ``statement`` keeps each name it binds, as ``X = d.aggregate(X)`` does."""
    if isinstance(statement, ast.Assign):
        targets = statement.targets
    elif isinstance(statement, ast.AnnAssign):
        targets = [statement.target]
    else:
        return True
    return all(isinstance(t, ast.Name) and t.id == name for t in targets)


def _abstract_value(plan: _Plan) -> ast.expr | None:
    """Return the ``abstract`` value that the class statement of ``plan`` gets."""
    keywords = [k for f in plan.forms for k in f.options] + plan.cls.keywords
    return next((k.value for k in keywords if k.arg == "abstract"), None)


def _left_foreign(kind: str) -> str:
    return (
        f"Left unchanged: this module binds `{kind}` to a class other than "
        f"Protean's. Import Protean's class under another name with "
        f"`from protean import {kind} as Protean{kind}`, then subclass it."
    )


def _exported(tree: ast.Module) -> set[str]:
    """Return each string in a module-level statement that names ``__all__``."""
    return {
        node.value
        for statement in tree.body
        if any(
            isinstance(node, ast.Name) and node.id == "__all__"
            for node in ast.walk(statement)
        )
        for node in ast.walk(statement)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }


def _line_of(form: OldForm) -> tuple[int, str]:
    element = form.finding.element or ""
    line = element.rpartition(":")[2]
    return (int(line) if line.isdigit() else 0), form.finding.code


# The nodes that bind the name in their ``name`` attribute.
_NAMED_BINDINGS = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.ExceptHandler,
    ast.MatchAs,
    ast.MatchStar,
)


def _binds(node: ast.AST, name: str) -> bool:
    """Return whether ``node`` itself binds ``name``."""
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return any((a.asname or a.name).split(".")[0] == name for a in node.names)
    if isinstance(node, ast.Name):
        return node.id == name and not isinstance(node.ctx, ast.Load)
    if isinstance(node, _NAMED_BINDINGS):
        return node.name == name
    if isinstance(node, ast.MatchMapping):
        return node.rest == name
    return isinstance(node, ast.arg) and node.arg == name
