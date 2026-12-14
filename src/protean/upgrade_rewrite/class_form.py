"""The class-form pass: rewrite each old element declaration as a class statement.

The rules follow ADR-0051 decisions 1 to 4. The pass reads one module and
returns the edits that rewrite it and one finding per old form.
"""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from protean.upgrade_rewrite import findings as codes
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
    left_late,
    left_other_module,
    left_several,
    left_unpacked,
)
from protean.upgrade_rewrite.imports import (
    BASE_NAMES,
    FIELD_ALIAS,
    FIELD_MODULES,
    LINE_LIMIT,
    Alias,
    merge,
    render_from,
)
from protean.upgrade_rewrite.project import Project
from protean.upgrade_rewrite.scope import FUNCTIONS, Scope
from protean.upgrade_rewrite.source import COMPOUND, Edit, SourceFile


@dataclass
class ModuleContext:
    """One parsed module of a project, as a pass reads it."""

    source: SourceFile
    project: Project
    scope: Scope = field(init=False)

    def __post_init__(self) -> None:
        self.scope = Scope(self.source, self.project)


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


class ClassFormPass:
    """Rewrite decorators, ``register()`` options and ``Base*`` names."""

    def run(self, module: ModuleContext) -> tuple[list[Edit], list[OldForm]]:
        """Return the edits for ``module`` and the old forms it holds."""
        return _Rewriter(module).run()


class _Rewriter:
    def __init__(self, module: ModuleContext) -> None:
        self.source = module.source
        self.scope = module.scope
        self.project = module.project
        self.placer = Placer(self.scope, self.project)
        self.edits: list[Edit] = []
        self.base_renames: list[Edit] = []
        self.field_renames: list[Edit] = []
        self.found: list[OldForm] = []
        self.needed: dict[Alias, None] = {}
        self.rename_nodes: dict[int, ast.Name] = {}
        # Each local name a ``Base*`` import binds, with the name it stands for.
        self.base_bindings: dict[str, str] = {}
        # Each ``Base*`` import, its new text (``None`` when deleted) and the short names it moves.
        self.base_imports: list[tuple[ast.ImportFrom, str | None, list[Alias]]] = []
        self.alias_field = False
        self.protean_line: str | None = None

    def run(self) -> tuple[list[Edit], list[OldForm]]:
        forms = collect(self.scope)
        self._base_imports()
        plans = self._plans(forms)
        self._field_alias()
        self._protean_import()
        for plan in plans:
            self._write_plan(plan)
        self._base_import_findings()
        final = self._final_edits()
        self._rename_findings(final)
        self._attribute_findings(final)
        final.extend(self._domain_imports(final))
        self.found.sort(key=lambda f: _line_of(f))
        return final, self.found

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
        if kind is not None and self._foreign(kind):
            for form in declaring:
                self._leave(form, _left_foreign(kind))
            return None
        plan = _Plan(cls, declaring, kind)
        decorator = next((f for f in declaring if f.is_decorator), None)
        if decorator is not None:
            self._place_plan(plan, decorator)
        if not self._settle_abstract(plan):
            return None
        for form in plain:
            self._plan_plain(plan, form)
        if not plan.forms:
            return None
        if plan.kind and not self._has_kind(cls, plan.kind):
            self._need(plan.kind)
        return plan

    def _settle_abstract(self, plan: _Plan) -> bool:
        """Drop the fixture rule's ``register()`` line for an abstract class.

        Returns ``False``, and lists each form as left, when no constant says
        whether the class is abstract.
        """
        if plan.register is None:
            return True
        abstract = _abstract(plan)
        if abstract is None:
            for form in plan.forms:
                self._leave(form, left_abstract(plan.cls.name))
            return False
        if abstract:
            # ``register()`` refuses an abstract class.
            plan.register = None
        return True

    def _plan_plain(self, plan: _Plan, form: Form) -> None:
        """Add a ``register()`` call with no options to ``plan`` when the rewrite deletes it."""
        registered = plan.domain is not None or plan.register is not None
        placement = self.placer.place(form)
        if placement is Placement.FOLDER or (
            registered and isinstance(placement, Placement)
        ):
            form.placement = placement
            plan.forms.append(form)
        elif isinstance(placement, str):
            self._leave_in_folder(form, placement)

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
                    self._leave(form, left_several(cls.name))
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
        late = self._late_options(form)
        if late:
            self._leave(form, left_late(form.class_name, late))
            return False
        placement = self.placer.place(form)
        if isinstance(placement, str):
            self._leave(form, placement)
            return False
        form.placement = placement
        return True

    def _late_options(self, form: Form) -> list[str]:
        """Return the names in the options of a call that the class statement cannot read."""
        if form.is_decorator or form.class_node is None:
            return []
        return [
            name
            for keyword in form.options
            for name in self.scope.late_names(keyword.value, form.class_node, form.node)
        ]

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
        stays listed when the command cannot find the class's module.
        """
        if form.unpacked:
            self._leave(form, left_unpacked(form.class_name))
        elif form.options or form.kind is not None:
            self._leave(form, left_other_module(form))
        else:
            placement = self.placer.place(form)
            if isinstance(placement, str):
                self._leave_in_folder(form, placement)
            elif placement is Placement.FOLDER:
                origin = self._class_file(form.class_name)
                folder = self.project.folder_domains(self.source.path)
                if origin is None:
                    form.code = codes.OLD_REGISTER_IN_FOLDER
                    self._leave(form, left_other_module(form))
                elif self.project.folder_domains(origin) == folder:
                    form.placement = Placement.FOLDER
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

    def _base_short(self, base: ast.expr) -> str | None:
        """Return the Protean class that ``base`` names, or ``None`` for any other class."""
        if isinstance(base, ast.Name):
            if base.id in self.base_bindings:
                return self.base_bindings[base.id]
            binding = self._module_binding(base.id)
            if binding is not None and _is_protean(binding[0]):
                return BASE_NAMES.get(binding[1], binding[1])
            return None if self._foreign(base.id) else base.id
        if isinstance(base, ast.Attribute):
            root = base.value
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name) and root.id in self._protean_module_names:
                return BASE_NAMES.get(base.attr, base.attr)
        return None

    def _foreign(self, name: str) -> bool:
        """Return whether the module binds ``name`` to something other than a Protean name."""
        if name in self.base_bindings:
            return False
        imported = self.scope.imported.get(name)
        if imported is not None:
            module, level, _ = imported
            return bool(level) or not _is_protean(module)
        return name in self.scope.module_names or name in self.scope.modules

    def _has_kind(self, cls: ast.ClassDef, kind: str) -> bool:
        accepted = {kind, *EQUIVALENT_BASES.get(kind, ())}
        return any(self._base_short(base) in accepted for base in cls.bases)

    def _module_binding(self, name: str) -> tuple[str | None, str] | None:
        """Return the module and name a module-level ``from`` import binds to ``name``."""
        imported = self.scope.imported.get(name)
        if imported is None or imported[1]:
            return None
        return imported[0], imported[2]

    def _need(self, name: str, asname: str | None = None) -> None:
        """Ask for ``name`` in the module's ``from protean import ...`` line."""
        local = asname or name
        if (name, asname) in self.needed:
            return
        binding = self._module_binding(local)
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
            and self._foreign(BASE_NAMES[alias.name])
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
            if alias.name not in BASE_NAMES or alias in clashes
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
        self.base_bindings[alias.asname or alias.name] = short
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
        """Import the ``ValueObject`` field as ``ValueObjectField`` once the module needs the base."""
        if not self.alias_field:
            return
        for statement in self.source.tree.body:
            if not (
                isinstance(statement, ast.ImportFrom)
                and statement.module in FIELD_MODULES
                and any(
                    a.name == "ValueObject" and not a.asname for a in statement.names
                )
            ):
                continue
            # The alias gets its own statement, as isort writes ``as`` imports.
            module = statement.module or ""
            newline = self.source.newline
            kept = [
                (a.name, a.asname)
                for a in statement.names
                if a.name != "ValueObject" or a.asname
            ]
            text = render_from(module, [("ValueObject", FIELD_ALIAS)], "", newline)
            if kept:
                text = f"{render_from(module, kept, '', newline)}{newline}{text}"
            self.edits.append(Edit(*self._span(statement), text))
        self._rename_loads("ValueObject", FIELD_ALIAS, None, self.field_renames)

    # --- the protean import ----------------------------------------------

    def _protean_import(self) -> None:
        if not self.needed:
            return
        added = list(self.needed)
        newline = self.source.newline
        for statement in self.source.tree.body:
            if (
                isinstance(statement, ast.ImportFrom)
                and statement.module == "protean"
                and statement.level == 0
            ):
                existing = [(a.name, a.asname) for a in statement.names]
                text = render_from("protean", merge(existing, added), "", newline)
                self.protean_line = text
                self.edits.append(Edit(*self._span(statement), text))
                return
        text = render_from("protean", merge([], added), "", newline)
        self.protean_line = text
        self.edits.append(self._insert_import(text))

    def _insert_import(self, text: str) -> Edit:
        """Return the edit that adds ``text`` before the first top-level import outside the standard library.

        That import is the first one that is neither ``__future__`` nor a
        standard library module. With none, ``text`` follows the last top-level
        import, or the module docstring, after a blank line. A module with
        neither gets ``text`` before its first statement, followed by the blank
        lines that ruff's formatter puts after an import.
        """
        body = self.source.tree.body
        imports = [s for s in body if isinstance(s, (ast.Import, ast.ImportFrom))]
        newline = self.source.newline
        later = [s for s in imports if not _sorts_before_protean(s)]
        if later:
            offset = self.source.line_start(later[0].lineno)
            return Edit(offset, offset, text + newline)
        if imports:
            return self._insert_after(imports[-1].end_lineno, newline + text + newline)  # type: ignore[arg-type]
        if body and _is_docstring(body[0]):
            return self._insert_after(body[0].end_lineno, newline + text + newline)  # type: ignore[arg-type]
        if body:
            first = body[0]
            lines = [
                first.lineno,
                *(d.lineno for d in getattr(first, "decorator_list", [])),
            ]
            offset = self.source.line_start(min(lines))
            blank = 2 if isinstance(first, (*FUNCTIONS[:2], ast.ClassDef)) else 1
            return Edit(offset, offset, text + newline * (1 + blank))
        return self._insert_after(len(self.source.text.splitlines()), text + newline)

    def _insert_after(self, lineno: int, text: str) -> Edit:
        offset = self.source.line_start(lineno + 1)
        if (
            offset == len(self.source.text)
            and not self.source.text.endswith(("\n", "\r"))
            and self.source.text
        ):
            text = self.source.newline + text
        return Edit(offset, offset, text)

    # --- writing a plan --------------------------------------------------

    def _write_plan(self, plan: _Plan) -> None:
        header = self._write_header(plan)
        # A class that states its domain, or gets the fixture rule's
        # ``register()`` line, needs no other call to register it.
        registered = plan.domain is not None or plan.register is not None
        for form in plan.forms:
            if form.is_decorator:
                self._write_decorator(form, header or "")
            elif form.placement is Placement.FOLDER or registered:
                self._delete_call(form)
            else:
                self._write_register_call(form)
                registered = True
        if plan.register is not None:
            cls = plan.cls
            indent = self.source.indent(cls.lineno)
            newline = self.source.newline
            # A blank line before, or two at module level, as ruff and black write them.
            blank = newline if indent else newline * 2
            line = f"{blank}{indent}{plan.register}.{REGISTER}({cls.name}){newline}"
            self.edits.append(self._insert_after(cls.end_lineno or cls.lineno, line))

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
            else:
                texts.append(self._node_text(keyword))
        return texts

    def _write_decorator(self, form: Form, header: str) -> None:
        lineno = form.node.lineno  # type: ignore[attr-defined]
        end = form.node.end_lineno  # type: ignore[attr-defined]
        self.edits.append(
            Edit(self.source.line_start(lineno), self.source.line_start(end + 1), "")
        )
        self._add(form.code, *self._form_span(form), header)

    def _delete_call(self, form: Form) -> None:
        """Delete the call of ``form``, or put the class name in its place when it is assigned."""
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
        """Return the edit that deletes ``statement``, with its lines when it fills them."""
        start, end = self._span(statement)
        line_start, line_end = self.source.statement_lines(statement)
        before = self.source.text[line_start:start]
        after = self.source.text[end:line_end].strip()
        if self._sole_statement(statement):
            return Edit(start, end, "pass")
        if before.strip() or (after and not after.startswith("#")):
            return Edit(start, end, "pass")
        end_lineno = statement.end_lineno or statement.lineno
        return Edit(self._deleted_start(statement.lineno, end_lineno), line_end, "")

    def _deleted_start(self, lineno: int, end_lineno: int) -> int:
        """Return where the deletion of lines ``lineno`` to ``end_lineno`` starts.

        When a blank line or the end of the file follows, the deletion takes the
        blank lines before it too, so the code around it keeps the blank lines
        it had before the deleted statement.
        """
        first = lineno
        if not self.source.line(end_lineno + 1).strip():
            while first > 1 and not self.source.line(first - 1).strip():
                first -= 1
        return self.source.line_start(first)

    def _sole_statement(self, statement: ast.stmt) -> bool:
        parent = self.source.parents.get(statement)
        if parent is None or isinstance(parent, ast.Module):
            return False
        for name in ("body", "orelse", "finalbody"):
            block = getattr(parent, name, None)
            if isinstance(block, list) and statement in block:
                return len(block) == 1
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
        modules = self._protean_module_names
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

    @cached_property
    def _protean_module_names(self) -> set[str]:
        """Return the names that an ``import protean...`` or ``from protean... import`` binds."""
        names = set()
        for node in ast.walk(self.source.tree):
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

    def _domain_imports(self, final: list[Edit]) -> list[Edit]:
        """Return the edits that drop each domain-object import the rewrite left unused."""
        try:
            rewritten = ast.parse(self.source.apply(final))
        except SyntaxError:
            # The scan parses the rewritten text again and leaves the file unwritten.
            return []
        after = {n.id for n in ast.walk(rewritten) if isinstance(n, ast.Name)}
        before = {n.id for n in ast.walk(self.source.tree) if isinstance(n, ast.Name)}
        unused = before - after - _exported(self.source.tree)
        edits = []
        for statement in self.source.tree.body:
            if not isinstance(statement, ast.ImportFrom):
                continue
            dropped = [
                a for a in statement.names if self._unused_domain(statement, a, unused)
            ]
            if dropped:
                edits.append(self._drop_aliases(statement, dropped))
        return edits

    def _unused_domain(
        self, statement: ast.ImportFrom, alias: ast.alias, unused: set[str]
    ) -> bool:
        if (alias.asname or alias.name) not in unused:
            return False
        file = self.project.resolve_import(
            self.source.path, statement.module, statement.level
        )
        return file is not None and self.project.domain(file, alias.name) is not None

    def _drop_aliases(
        self, statement: ast.ImportFrom, dropped: list[ast.alias]
    ) -> Edit:
        kept = [(a.name, a.asname) for a in statement.names if a not in dropped]
        if not kept:
            return self._delete(statement)
        module = "." * statement.level + (statement.module or "")
        text = render_from(module, kept, "", self.source.newline)
        return Edit(*self._span(statement), text)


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


def _is_protean(module: str | None) -> bool:
    return module == "protean" or (module or "").startswith("protean.")


def _abstract(plan: _Plan) -> bool | None:
    """Return whether the options make the class of ``plan`` abstract, or ``None`` when no constant says."""
    keywords = [k for f in plan.forms for k in f.options] + plan.cls.keywords
    values = [k.value for k in keywords if k.arg == "abstract"]
    if not values:
        return False
    if isinstance(values[-1], ast.Constant):
        return bool(values[-1].value)
    return None


def _left_foreign(kind: str) -> str:
    return (
        f"Left unchanged: this module binds `{kind}` to a class other than "
        f"Protean's. Import Protean's class under another name with "
        f"`from protean import {kind} as Protean{kind}`, then subclass it."
    )


def _exported(tree: ast.Module) -> set[str]:
    """Return the names a module-level ``__all__`` list or tuple holds."""
    names: set[str] = set()
    for statement in tree.body:
        if (
            isinstance(statement, ast.Assign)
            and any(
                isinstance(t, ast.Name) and t.id == "__all__" for t in statement.targets
            )
            and isinstance(statement.value, (ast.List, ast.Tuple))
        ):
            names.update(
                e.value
                for e in statement.value.elts
                if isinstance(e, ast.Constant) and isinstance(e.value, str)
            )
    return names


def _sorts_before_protean(statement: ast.Import | ast.ImportFrom) -> bool:
    """Return whether ``statement`` imports only ``__future__`` or standard library modules."""
    if isinstance(statement, ast.ImportFrom):
        if statement.level:
            return False
        names = [statement.module or ""]
    else:
        names = [alias.name for alias in statement.names]
    tops = {name.split(".")[0] for name in names}
    return all(top in sys.stdlib_module_names or top == "__future__" for top in tops)


def _is_docstring(statement: ast.stmt) -> bool:
    return (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Constant)
        and isinstance(statement.value.value, str)
    )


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
