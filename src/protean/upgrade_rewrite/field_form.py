"""Rewrite type-named field functions as annotations.

An annotation takes a ``field()``, ``auto()`` or ``timestamp()`` call where it needs one.
"""

from __future__ import annotations

import ast
import builtins
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, override

from protean.upgrade_rewrite import findings as codes
from protean.upgrade_rewrite.associations import Declaration, Links, read_of
from protean.upgrade_rewrite.class_form import (
    ModuleContext,
    _exported,
    class_form_imports,
)
from protean.upgrade_rewrite.classes import ClassRef, ProjectClasses, is_false
from protean.upgrade_rewrite.copied_fields import Copy, Translation
from protean.upgrade_rewrite.custom_fields import (
    PLAIN_WRAPPERS,
    PYDANTIC_MODULES,
    CustomFunctions,
    CustomType,
    called_function,
    kind_takes,
    outside_field_reason,
    read_functions,
    read_type,
    return_annotation_to_add,
    stores_other_than_text,
    takes_one_value,
)
from protean.upgrade_rewrite.database_models import Moves
from protean.upgrade_rewrite.field_defaults import DefaultSorter
from protean.upgrade_rewrite.field_names import (
    ELEMENT_FIELDS,
    FIELD_MODULES,
    GONE_MODULES,
    IDENTITY_FIELDS,
    OTHER_FIELDS,
    POSITIONAL,
    SCALARS,
    SUPPORTED,
    TEXT_FIELDS,
    FieldCall,
    bound_arguments,
    conditional_import,
    element_expression,
    entity_projections,
    error_messages_text,
    extends,
    field_value,
    quoted_annotations,
    quoted_calls,
    resolve_field,
    value_object_reads,
)
from protean.upgrade_rewrite.field_roles import (
    STORED,
    FieldSite,
    Role,
    held_type,
    identifier_default_reason,
    identifier_role,
    linked_identity,
    may_hold_identity,
    surrogate_role,
    time_role,
    unreadable_reference_settings,
    unset_identifier_reason,
    unsorted_identifier_default_reason,
)
from protean.upgrade_rewrite.field_types import (
    EnumInfo,
    EnumResolver,
    TypeNames,
    mixes_values,
    refused_enum_reason,
    shadows,
)
from protean.upgrade_rewrite.findings import OldForm, guide, old_form
from protean.upgrade_rewrite.identifier_length import length_fix, new_identifiers
from protean.upgrade_rewrite.identity import identity_settings
from protean.upgrade_rewrite.imports import BASE_NAMES, ImportChanges
from protean.upgrade_rewrite.indexes import indexed
from protean.upgrade_rewrite.model_text import quoted
from protean.upgrade_rewrite.moved_names import FIELD
from protean.upgrade_rewrite.project import Project
from protean.upgrade_rewrite.scope import FUNCTIONS, dotted
from protean.upgrade_rewrite.source import Edit
from protean.upgrade_rewrite.written_value_objects import (
    FUNCTION,
    FUNCTION_MODULES,
    Projection,
    WrittenClasses,
    entity_calls,
    written_classes,
)

# Scalars whose new type an identifier accepts.
IDENTIFIER_SCALARS = {"String", "Text", "Integer"}
# The module that defines each function the pass writes.
WRITTEN_FUNCTIONS = {
    "auto": "protean.fields.spec",
    "field": "protean.fields.spec",
    "timestamp": "protean.fields.spec",
}
ALLOWED_OPTIONS = {
    "choices",
    "default",
    "default_factory",
    "deprecated",
    "description",
    "error_messages",
    "frozen",
    "greater_than",
    "init",
    "less_than",
    "max_length",
    "max_value",
    "min_length",
    "min_value",
    "pattern",
    "pickled",
    "precision",
    "referenced_as",
    "renamed_from",
    "required",
    "sanitize",
    "scale",
    "transitions",
    "unique",
    "validators",
    "identifier",
    "auto_now",
    "auto_now_add",
}
CHECK_OPTIONS = {
    "choices",
    "frozen",
    "greater_than",
    "less_than",
    "max_length",
    "max_value",
    "min_length",
    "min_value",
    "pattern",
    "precision",
    "scale",
    "transitions",
    "unique",
}
# The fields that hold a value object.
_VALUE_OBJECTS = {"ValueObject", "ValueObjectFromEntity"}
# Options that the rewrite of a ``Status`` call, or of a call with an Enum in ``choices``, leaves out.
_DROPPED_BY_ENUM = {"choices", "max_length", "min_length", "sanitize"}
# The kind whose options fit the annotation of each identity type. ``_FITTING_KINDS``
# never names ``UUID``, so ``kind_takes`` refuses every option it lists on a UUID.
_IDENTITY_KINDS = {"string": "Text", "integer": "Integer", "uuid": "UUID"}
STRUCTURAL_OPTIONS = {"enum_cls", "content_type", "value_type"}
IDENTITY_OPTIONS = {"identity_function", "identity_strategy", "identity_type"}


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float))


# Whether each option, given its literal value, refuses the literal default before it.
_REFUSES_DEFAULT: dict[str, Callable[[Any, Any], bool]] = {
    "choices": lambda value, allowed: (
        isinstance(value, (str, int, float))
        and isinstance(allowed, (list, tuple))
        and value not in allowed
    ),
    "greater_than": lambda value, limit: (
        _is_number(value) and _is_number(limit) and value <= limit
    ),
    "less_than": lambda value, limit: (
        _is_number(value) and _is_number(limit) and value >= limit
    ),
    "max_length": lambda value, limit: (
        isinstance(value, str) and isinstance(limit, int) and len(value) > limit
    ),
    "max_value": lambda value, limit: (
        _is_number(value) and _is_number(limit) and value > limit
    ),
    "min_length": lambda value, limit: (
        isinstance(value, str) and isinstance(limit, int) and len(value) < limit
    ),
    "min_value": lambda value, limit: (
        _is_number(value) and _is_number(limit) and value < limit
    ),
}
# Options that choose a role when true and have no effect when false.
ROLE_FLAGS = {"auto_now", "auto_now_add", "identifier", "increment"}


@dataclass
class _Option:
    name: str
    value: ast.expr | None = None
    rendered: str | None = None

    def source(self, module: ModuleContext) -> str:
        if self.rendered is not None:
            return self.rendered
        assert self.value is not None
        text = module.source.segment(self.value)
        return f"({text})" if isinstance(self.value, ast.NamedExpr) else text


@dataclass
class _Result:
    changes: ImportChanges = field(default_factory=ImportChanges)
    text: str | None = None
    reason: str | None = None
    # The code that lists the call when a reason leaves it.
    code: str = codes.OLD_FIELD_FUNCTION
    # The function the new statement calls, if it calls one.
    uses: str | None = None
    behaviours: list[tuple[str, str]] = field(default_factory=list)
    # The value object class of a field that names an entity.
    projection: Projection | None = None


class FieldFormPass:
    """Rewrite old field calls directly declared in class bodies."""

    def run(
        self, module: ModuleContext
    ) -> tuple[list[Edit], list[OldForm], ImportChanges]:
        """Return statement edits, findings and import changes for one module."""
        project = module.project
        links = project_links(project)
        if project.moves is None:
            project.moves = Moves(project, links, _local_reason)
        return _Rewriter(module, links, project.moves).run()


def project_links(project: Project) -> Links:
    """Return the links of ``project``, building them once."""
    if project.links is None:
        project.links = Links(project, _local_reason)
    return project.links


def _local_reason(links: Links, module: ModuleContext, site: FieldCall) -> str | None:
    """Return why the pass cannot write ``site``, apart from what its child declares."""
    return _Rewriter(module, links).statement(site).reason


class _Rewriter:
    def __init__(
        self, module: ModuleContext, links: Links, moves: Moves | None = None
    ) -> None:
        self.module = module
        self.links = links
        self.moves = moves
        self.source = module.source
        self.changes = ImportChanges()
        self.edits: list[Edit] = []
        self.forms: list[OldForm] = []
        self.elements = links.classes.elements(module)
        self.needed: set[str] = set()
        self.bindings = {name: self._binding(name) for name in WRITTEN_FUNCTIONS}
        self.names = {
            name: binding[0] if binding else name
            for name, binding in self.bindings.items()
        }

    @cached_property
    def written(self) -> WrittenClasses:
        """The value object classes that the pass adds to the module."""
        binding = self.bindings["field"]
        name = binding[0] if binding is not None else None
        form = class_form_imports(self.module)
        required = ImportChanges()
        if self._needs_import("field"):
            required.require("protean.fields", "field")
        if ("ValueObject", None) in form.add.get("protean", []):
            required.require("protean", "ValueObject")

        def others() -> ImportChanges:
            found = ImportChanges()
            for changes in (form, self.module.added, self.changes):
                found.extend(changes)
            for function in self.needed:
                found.require("protean.fields", function)
            return found

        return written_classes(
            self.module, self.links, self._copied, name, required, others
        )

    def run(self) -> tuple[list[Edit], list[OldForm], ImportChanges]:
        deleted = self.links.plain_deletions(self.module)
        sites: list[FieldCall | ast.Call] = [
            *self.links.calls(self.module),
            *entity_calls(self.module),
        ]
        # The other fields take their imports before a written class takes a name. The
        # first site in the source that needs a written class sets its place.
        for site in sorted(
            sites,
            key=lambda each: (self._projects(each), self.source.start(_call(each))),
        ):
            if isinstance(site, ast.Call):
                self._rewrite_call(site)
                continue
            declaration = self.links.deleted(site.statement)
            if declaration is not None:
                deleted.append(declaration)
            else:
                self._rewrite_site(site)
        for quoted_site in quoted_calls(self.module):
            result = self._quoted(quoted_site)
            code = self._code(quoted_site, result)
            self._form(quoted_site.statement, code, result.reason or "", left=True)
        for read in value_object_reads(self.module):
            reason = _value_object_read_reason(extends(self.module, read))
            self._form(read, codes.OLD_FIELD_FUNCTION, reason, left=True)
        if "written" in self.__dict__:
            self._write_classes()
        for statement, fix in new_identifiers(self.links.classes, self.module):
            self._form(statement, codes.IDENTIFIER_NEEDS_MAX_LENGTH, fix, left=True)
        self._delete_declarations(deleted)
        for name in sorted(self.needed):
            self.changes.require("protean.fields", name)
        if self.module.rewritten_fields:
            self._remove_imports()
        if "written" in self.__dict__:
            self.edits.extend(self.written.register_edits())
        self.forms.sort(
            key=lambda form: (_line(form), form.behaviour, form.finding.code)
        )
        return self.edits, self.forms, self.changes

    def _projects(self, site: FieldCall | ast.Call) -> bool:
        """Return whether ``site`` can need a written value object class."""
        return isinstance(site, ast.Call) or bool(
            entity_projections(self.module, site.call)
        )

    def _rewrite_site(self, site: FieldCall) -> None:
        """Rewrite one call, or list it as left unchanged."""
        result = self.statement(site)
        code = self._code(site, result)
        kept = self._kept_name(site)
        left = result.reason
        if result.code == codes.OLD_FIELD_FUNCTION:
            left = self.links.left(site.statement) or left or kept
        if left or result.text is None:
            reason = left or "Left unchanged: rewrite this field by hand."
            self._leave(site, code, reason, kept)
            return
        if result.uses is not None and self._needs_import(result.uses):
            self.needed.add(result.uses)
        self._replaces(site.statement)
        self.edits.append(
            Edit(
                self.source.start(site.statement),
                self.source.end(site.statement),
                result.text,
            )
        )
        self.changes.extend(result.changes)
        fix = result.text
        if result.projection is not None:
            self.written.commit(result.projection, site.cls)
            fix = f"{fix}{self.source.newline}{result.projection.note()}"
        self._form(site.statement, code, fix)
        if result.projection is not None:
            self._changed_values(site.statement, result.projection)
        moved = self.moves.fix(site.statement) if self.moves is not None else None
        if moved is not None:
            self._form(site.statement, codes.OLD_REFERENCED_AS, moved)
        for code, fix in result.behaviours:
            self._form(site.statement, code, fix, behaviour=True)

    def _leave(self, site: FieldCall, code: str, reason: str, kept: str | None) -> None:
        """List ``site`` as left unchanged, with the reason ``kept`` for its stored name."""
        # Several ``Custom`` calls outside a field can share one long statement.
        outside = site.kind == "Custom" and site.target is None
        place = site.call if outside else site.statement
        self._form(place, code, reason, left=True)
        if kept is not None:
            self._form(place, codes.OLD_REFERENCED_AS, kept, left=True)

    def _code(self, site: FieldCall, result: _Result) -> str:
        """Return the code that lists ``site``."""
        if result.code == codes.OLD_FIELD_FUNCTION and entity_projections(
            self.module, site.call
        ):
            return codes.OLD_VALUE_OBJECT_FROM_ENTITY
        return result.code

    # --- value object classes made from an entity ---------------------------

    def _rewrite_call(self, call: ast.Call) -> None:
        """Rewrite one ``value_object_from_entity()`` call, or list it as left unchanged."""
        found = self.written.for_call(call)
        code = codes.OLD_VALUE_OBJECT_FROM_ENTITY
        if isinstance(found, str):
            self._form(call, code, found, left=True)
            return
        assert found.replaces is not None
        self.written.commit(found, None)
        self._replaces(found.replaces)
        newline = self.source.newline
        fix = f"{found.text(newline)}{newline}{found.note()}"
        self._form(found.replaces, code, fix)
        self._changed_values(found.replaces, found)

    def _changed_values(self, statement: ast.stmt, projection: Projection) -> None:
        """List the fields of the classes of ``projection`` whose values change."""
        for code, fix in (
            (codes.FIELD_REFUSES_EMPTY, projection.refused()),
            (codes.FIELD_HOLDS_ENUM_MEMBER, projection.members()),
        ):
            if fix is not None:
                self._form(statement, code, fix, behaviour=True)

    def _write_classes(self) -> None:
        """Add the edits and the imports of the written value object classes."""
        self.edits.extend(self.written.class_edits())
        self.changes.extend(self.written.changes)
        if self.written.uses_field and self._needs_import("field"):
            self.needed.add("field")

    def _copied(
        self, module: ModuleContext, site: FieldCall, copy: Copy
    ) -> Translation:
        """Return the statement that copies ``site``, a field of an entity in ``module``."""
        if conditional_import(module, site.call.func):
            return Translation(reason=_conditional_import_reason())
        names = dict.fromkeys(WRITTEN_FUNCTIONS, FIELD)
        form = _FORMS.get(site.kind, _Statement)
        statement = form(module, site, self.links, names, copy=copy)
        result = statement.run()
        return Translation(
            result.text,
            result.reason,
            result.changes,
            statement.newly_refused(),
            statement.enum is not None,
        )

    def _kept_name(self, site: FieldCall) -> str | None:
        """Return why the call of ``site`` keeps its ``referenced_as``, or ``None``."""
        arguments = bound_arguments(site.kind, site.call) or {}
        if self.moves is None or "referenced_as" not in arguments:
            return None
        return self.moves.left(site.statement)

    def statement(self, site: FieldCall) -> _Result:
        """Return the new statement of ``site``, or the reason its own module gives to leave it."""
        if site.kind == "Custom" and site.target is None:
            return _Result(reason=outside_field_reason())
        if _database_assigned(site):
            return self._increment(site)
        if site.several:
            return _Result(reason=_several_calls_reason())
        if site.kind == "ValueObject" and _in_value_object_list(self.module, site):
            return _Result(reason=_value_object_list_reason())
        if site.cls is None or site.target is None:
            return _Result(reason=_shared_type_reason(site.kind))
        if conditional_import(self.module, site.call.func):
            return _Result(reason=_conditional_import_reason())
        result = self._new_statement(site, site.cls)
        if result.reason is not None:
            fix = length_fix(self.links.classes, self.module, site)
            if fix is not None:
                return _Result(reason=fix, code=codes.IDENTIFIER_NEEDS_MAX_LENGTH)
        return result

    def _quoted(self, site: FieldCall) -> _Result:
        """Return the reason to leave a field whose quoted annotation holds the call."""
        if _database_assigned(site):
            return self._increment(site)
        return _Result(reason=_quoted_reason())

    def _increment(self, site: FieldCall) -> _Result:
        reason = _increment_fix(self.links.classes, self.module, site)
        return _Result(reason=reason, code=codes.INCREMENT_REMOVED)

    def _new_statement(self, site: FieldCall, cls: ast.ClassDef) -> _Result:
        form = _FORMS.get(site.kind, _Statement)
        result = form(
            self.module, site, self.links, self.names, written=lambda: self.written
        ).run()
        if result.uses is not None and self._clashes(result.uses, cls):
            return _Result(reason=_function_clash_reason(result.uses, self.names))
        return result

    def _clashes(self, function: str, cls: ast.ClassDef) -> bool:
        """Return whether another binding takes the name of ``function`` in ``cls``."""
        binding = self.bindings[function]
        return binding is None or shadows(self.module, cls, binding[0])

    def _needs_import(self, function: str) -> bool:
        binding = self.bindings[function]
        return binding is not None and binding[1]

    def _replaces(self, statement: ast.stmt) -> None:
        """Record that the pass writes over ``statement``."""
        self.module.rewritten_fields.append(
            (self.source.start(statement), self.source.end(statement))
        )

    # --- the link declarations of a child ----------------------------------

    def _delete_declarations(self, deleted: list[Declaration]) -> None:
        """Delete each declaration that a parent's new field replaces."""
        by_class: dict[ast.ClassDef, list[ast.stmt]] = {}
        for declaration in deleted:
            statement = declaration.statement
            by_class.setdefault(declaration.child.cls, []).append(statement)
            self._replaces(statement)
            field_name = declaration.association.label
            self._form(
                statement,
                codes.OLD_FIELD_FUNCTION,
                f"Delete this line. `{field_name}` now adds the link and the parent object to `{declaration.child.name}`.{_lost_options(declaration)}",
            )
        for cls, statements in by_class.items():
            self.edits.extend(self._deletions(cls, statements))

    def _deletions(self, cls: ast.ClassDef, statements: list[ast.stmt]) -> list[Edit]:
        """Return the edits that delete ``statements`` and leave ``cls`` a body."""
        statements = sorted(statements, key=lambda each: each.lineno)
        edits = []
        if len(statements) == len(cls.body):
            first = statements.pop(0)
            end = self.source.end(first)
            if self.source.fills_lines(first):
                line_end = self.source.statement_lines(first)[1]
                end = self.source.start(first) + len(
                    self.source.text[self.source.start(first) : line_end].rstrip()
                )
            edits.append(Edit(self.source.start(first), end, "pass"))
        runs: list[tuple[int, int]] = []
        for statement in statements:
            if not self.source.fills_lines(statement):
                span = self.source.start(statement), self.source.end(statement)
                edits.append(Edit(*span, "pass"))
                continue
            first_line, last_line = statement.lineno, _end_line(statement)
            if runs and self._blank_between(runs[-1][1], first_line):
                first_line = runs.pop()[0]
            runs.append((first_line, last_line))
        edits.extend(self._delete_run(cls, *run) for run in runs)
        return edits

    def _delete_run(self, cls: ast.ClassDef, first: int, last: int) -> Edit:
        """Return the edit that deletes a run of lines, with the blank lines it leaves at the top of the body."""
        if first == cls.body[0].lineno and last < _end_line(cls):
            while not self.source.line(last + 1).strip():
                last += 1
        return self.source.delete_lines(first, last)

    def _blank_between(self, last: int, first: int) -> bool:
        return not any(self.source.line(n).strip() for n in range(last + 1, first))

    def _binding(self, function: str) -> tuple[str, bool] | None:
        """Return the usable spelling of ``function`` and whether it needs an import."""
        scope = self.module.scope
        protean_imports = {
            ("protean.fields", 0, function),
            (WRITTEN_FUNCTIONS[function], 0, function),
        }
        imported = next(
            (
                local
                for local, binding in scope.imported.items()
                if binding in protean_imports
                and local not in scope.module_names
                and local not in scope.conditional_imports
            ),
            None,
        )
        if imported is not None:
            return imported, False
        if (
            function in scope.imported
            or function in scope.module_names
            or function in scope.modules
        ):
            return None
        if function == "auto" and any(
            module == "enum" and not level for module, level, _ in scope.star_imports
        ):
            return None
        if any(
            module == "protean.fields" and not level and not conditional
            for module, level, conditional in scope.star_imports
        ):
            return function, False
        return function, True

    def _remove_imports(self) -> None:
        rewritten, remaining = self._names_read()
        remaining.update(_replacement_names(self.edits))
        remaining.update(_exported(self.source.tree))
        aliases: dict[tuple[str, str], set[str]] = {}
        for statement in self.source.tree.body:
            if not isinstance(statement, ast.ImportFrom) or statement.module is None:
                continue
            for alias in statement.names:
                key = (statement.module, alias.name)
                aliases.setdefault(key, set()).add(alias.asname or alias.name)
        # ``discard`` removes every alias of a name, so one that stays keeps them all.
        for (module, name), local_names in aliases.items():
            if _replaced_import(
                module, name, local_names, rewritten
            ) and local_names.isdisjoint(remaining):
                self._discard(module, name)
        self._remove_module_imports(remaining)

    def _remove_module_imports(self, remaining: set[str]) -> None:
        """Remove each top-level ``import`` of a module that is gone and that no name in ``remaining`` reads."""
        for statement in self.source.tree.body:
            if not isinstance(statement, ast.Import):
                continue
            unused = {
                (alias.name, alias.asname)
                for alias in statement.names
                if alias.name in GONE_MODULES
                and (alias.asname or alias.name.split(".")[0]) not in remaining
            }
            if unused:
                self.changes.dropped[statement] = unused

    def _discard(self, module: str, name: str) -> None:
        """Remove ``name`` from the imports of ``module``."""
        if any(
            isinstance(statement, ast.ImportFrom)
            and statement.module == module
            and any(alias.name in BASE_NAMES for alias in statement.names)
            for statement in self.source.tree.body
        ):
            # The class-form pass writes that import.
            self.module.unused_beside_base.add(name)
        else:
            self.changes.discard(module, name)

    def _names_read(self) -> tuple[set[str], set[str]]:
        """Return the names read inside the rewritten statements, and those read outside them."""
        spans = self.module.rewritten_fields
        rewritten: set[str] = set()
        remaining: set[str] = set()
        places = [(node, node) for node in ast.walk(self.source.tree)]
        places += [
            (text, node)
            for text, held in quoted_annotations(self.source.tree)
            for node in ast.walk(held)
        ]
        for place, node in places:
            if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Store):
                at = self.source.start(place)
                inside = any(start <= at < end for start, end in spans)
                (rewritten if inside else remaining).add(node.id)
        return rewritten, remaining

    def _form(
        self,
        node: ast.stmt | ast.expr,
        code: str,
        remediation: str,
        *,
        left: bool = False,
        behaviour: bool = False,
    ) -> None:
        """List ``node`` under ``code``."""
        self.forms.append(
            old_form(
                code,
                self.source.path,
                node.lineno,
                detail=self.source.segment(node),
                remediation=remediation,
                left=left,
                behaviour=behaviour,
            )
        )


def _replaced_import(
    module: str, name: str, local_names: set[str], rewritten: set[str]
) -> bool:
    """Return whether the pass replaces the imported ``name``, given the names it rewrote."""
    if module in FIELD_MODULES:
        return name in SUPPORTED or f"{module}.{name}" in GONE_MODULES
    if module in FUNCTION_MODULES and name == FUNCTION:
        return local_names <= rewritten
    return (
        module in PYDANTIC_MODULES
        and name in PLAIN_WRAPPERS
        and local_names <= rewritten
    )


class _Statement:
    def __init__(
        self,
        module: ModuleContext,
        site: FieldCall,
        links: Links,
        names: dict[str, str],
        *,
        copy: Copy | None = None,
        written: Callable[[], WrittenClasses] | None = None,
    ) -> None:
        self.module = module
        self.site = site
        # The field function whose rules apply to the call.
        self.kind = site.kind
        self.links = links
        self.elements = links.classes.elements(module)
        # The name of the new field.
        self.name = site.target or ""
        # The local name of each function the pass writes.
        self.names = names
        # Set when a value object class copies the field.
        self.copy = copy
        self.written = written
        self.source = module.source
        self.result = _Result()
        assert site.cls is not None
        self.types = TypeNames(module, site.cls, self.result.changes)
        self.enums = EnumResolver(module)
        self.defaults = DefaultSorter(module, site.statement)
        self.options: list[_Option] = []
        self.by_name: dict[str, ast.expr] = {}
        self.enum: EnumInfo | None = None
        self.item_type: str | None = None
        # The arguments that follow the options of the source.
        self.trailing: list[str] = []
        self.required = False
        self.has_default = False
        self.default_text: str | None = None
        self.default_factory = False
        self.annotation = ""
        self.flags: set[str] = set()
        self.role: Role | None = None
        self.identity_findings: list[tuple[str, str]] = []

    @property
    def identifier(self) -> bool:
        return "identifier" in self.flags

    def run(self) -> _Result:
        for step in (
            self._arguments,
            self._decimal_digits,
            self._set_role,
            self._early_guard,
            self._set_enum,
            self._set_annotation,
            self._misfit_option,
            self._misfit_choice,
            self._set_default,
        ):
            reason = step()
            if reason:
                return self._leave(reason)
        return self._render()

    def _arguments(self) -> str | None:
        options, reason = self._bind_arguments()
        if reason:
            return reason
        self.options = options
        self.by_name = {
            option.name: option.value for option in options if option.value is not None
        }
        if len(self.by_name) != len(options):
            return _repeated_argument_reason()
        present = {option.name for option in options}
        factory = self.by_name.get("default_factory")
        if (
            "default" in present
            and factory is not None
            and not (isinstance(factory, ast.Constant) and factory.value is None)
        ):
            return "Left unchanged: the call declares both `default=` and `default_factory=`. Keep one, then write the new field statement by hand."
        reason = self._refused_option(present)
        if reason:
            return reason
        required = self.by_name.get("required")
        if required is not None and (
            not isinstance(required, ast.Constant)
            or not any(required.value is value for value in (True, False, None))
        ):
            return "Left unchanged: the pass cannot settle `required`. Write the annotation and its default by hand."
        self.required = bool(required and required.value is True)
        return self._settle_flags()

    def _decimal_digits(self) -> str | None:
        """Return why a ``Decimal`` with only one of its digit counts must stay."""
        if self.kind != "Decimal":
            return None
        counts = {name: self.by_name.get(name) for name in ("precision", "scale")}
        missing = [
            name
            for name, value in counts.items()
            if value is None or self.defaults.is_none(value)
        ]
        if len(missing) != 1:
            return None
        return f"Left unchanged: a `Decimal` declares `precision` and `scale` together, and this call has no `{missing[0]}`. Add `{missing[0]}=` to the call, then run the command again."

    def _refused_option(self, present: set[str]) -> str | None:
        """Return why an argument that the new form does not take stops the rewrite."""
        unknown = present - ALLOWED_OPTIONS - STRUCTURAL_OPTIONS
        if self.kind == "Auto":
            unknown -= IDENTITY_OPTIONS | {"increment"}
        if unknown:
            name = min(unknown)
            return f"Left unchanged: `field()` does not declare `{name}`. Write the new field statement by hand."
        return None

    def _settle_flags(self) -> str | None:
        """Read each role option as true or false, and take it out of the arguments."""
        for name in sorted(ROLE_FLAGS & set(self.by_name)):
            value = self.by_name.pop(name)
            if not isinstance(value, ast.Constant) or not (
                value.value is None or isinstance(value.value, bool)
            ):
                return f"Left unchanged: the pass cannot settle `{name}`. Write `{name}=True` or remove the argument, then run the command again."
            if value.value:
                self.flags.add(name)
        self.options = [
            option for option in self.options if option.name not in ROLE_FLAGS
        ]
        return None

    def _set_role(self) -> str | None:
        """Choose the new form of an identifier, a surrogate key or a time field."""
        if self.copy is not None:
            return None
        if self.kind in IDENTITY_FIELDS:
            return self._set_identity_role()
        if self.identifier and self.kind in SCALARS - IDENTIFIER_SCALARS:
            return f"Left unchanged: an identifier is `str`, `int` or `uuid.UUID`, and `{self.kind}` holds another type. Choose one of these types, then write `field(identifier=True)` on it by hand."
        times = self.flags & {"auto_now", "auto_now_add"}
        if times:
            return self._set_time_role(times)
        if self.identifier and self.kind not in SCALARS:
            return f"Left unchanged: `{self.kind}` cannot be an identifier. Remove `identifier=True`, then write the new field statement by hand."
        return None

    def _set_identity_role(self) -> str | None:
        if self.flags & {"auto_now", "auto_now_add"}:
            return _not_a_time_reason(self.kind)
        site = self._field_site()
        settings = identity_settings(self.module.project, self.source.path)
        if self.identifier:
            return self._take(identifier_role(site, settings))
        if self.kind == "Auto":
            return self._take(surrogate_role(site, settings))
        if settings is None:
            return unreadable_reference_settings(site)
        self.identity_findings = may_hold_identity(settings)
        return None

    def _set_time_role(self, times: set[str]) -> str | None:
        if self.kind not in {"Date", "DateTime"}:
            return _not_a_time_reason(self.kind)
        if len(times) > 1:
            return "Left unchanged: the call sets both `auto_now` and `auto_now_add`. Keep one, then run the command again."
        on = "save" if "auto_now" in times else "create"
        return self._take(time_role(self._field_site(), on))

    def _field_site(self) -> FieldSite:
        assert self.site.cls is not None and self.site.target is not None
        return FieldSite(
            self.site.target, self.site.cls, self.by_name, self.elements, self.defaults
        )

    def _take(self, role: Role | str) -> str | None:
        """Keep a role, or return the reason that stands in its place."""
        if isinstance(role, str):
            return role
        self.role = role
        return None

    def _bind_arguments(self) -> tuple[list[_Option], str | None]:
        """Bind positional and keyword arguments to their old parameter names."""
        names = POSITIONAL.get(self.site.kind, ())
        if len(self.site.call.args) > len(names):
            return (
                [],
                "Left unchanged: the call passes too many positional arguments. Write the new field statement by hand.",
            )
        options = []
        for name, value in zip(names, self.site.call.args, strict=False):
            if isinstance(value, ast.Starred):
                return (
                    [],
                    "Left unchanged: the call unpacks arguments with `*`. Write the new field statement by hand.",
                )
            options.append(_Option(name, value))
        for keyword in self.site.call.keywords:
            if keyword.arg is None:
                return (
                    [],
                    "Left unchanged: the call unpacks arguments with `**`. Write the new field statement by hand.",
                )
            options.append(_Option(keyword.arg, keyword.value))
        return options, None

    def _early_guard(self) -> str | None:
        if self.copy is not None:
            # A value object has no stored key.
            return None
        maximum = self.by_name.get("max_length")
        unbounded = maximum is None or (
            isinstance(maximum, ast.Constant) and maximum.value is None
        )
        if not unbounded:
            return None
        if self.role is not None:
            return self._unbounded_generated_text()
        return self._unbounded_text() if self.kind in TEXT_FIELDS else None

    def _unbounded_generated_text(self) -> str | None:
        """Return why generated text with no length must stay, if a stored key needs one."""
        assert self.role is not None and self.site.cls is not None
        if self.role.identity_type != "string":
            return None
        if not self.identifier:
            if self._unique_or_indexed():
                return "Left unchanged: add `auto(max_length=..., unique=True)` and choose the length."
            return None
        if self.elements.kind(self.site.cls) in STORED and isinstance(
            self.by_name.get("choices"), (ast.List, ast.Tuple)
        ):
            return "Left unchanged: a stored identifier with `choices` needs a length. Add `max_length=` to the call, then run the command again."
        return None

    def _unique_or_indexed(self) -> bool:
        """Return whether the field is unique, or an index names it or may name it."""
        unique = self.by_name.get("unique")
        return (
            isinstance(unique, ast.Constant) and unique.value is True
        ) or self._indexed(self.name) is not False

    def _unbounded_text(self) -> str | None:
        """Return why a text field with no length must stay, if a stored key needs one."""
        assert self.site.cls is not None
        if self.identifier:
            if (self.elements.kind(self.site.cls) or "Aggregate") not in STORED:
                return None
            fix = "Left unchanged: add `field(identifier=True, max_length=...)` and choose the length."
        elif self._unique_or_indexed():
            fix = "Left unchanged: add `field(max_length=..., unique=True)` and choose the length."
        else:
            return None
        if self.kind == "String":
            fix += " The stored column holds 255 characters on the old form."
        return fix

    def _indexed(self, name: str, *, keys_only: bool = True) -> bool | None:
        """Return whether an index names ``name``, or ``None`` when one may.

        The indexes of the class and of each project class that extends it count.
        With ``keys_only=False``, so do the ``include`` and ``where`` of an index.
        """
        assert self.site.cls is not None
        holder = ClassRef(self.module, self.site.cls)
        return indexed(self.links.classes, holder, name, keys_only=keys_only)

    def _set_enum(self) -> str | None:
        expression = self.by_name.get("enum_cls")
        if expression is None and "choices" in self.by_name:
            choices = self.by_name["choices"]
            if not isinstance(choices, (ast.List, ast.Tuple)):
                expression = choices
        if expression is None:
            return None
        assert self.site.cls is not None
        root = dotted(expression)
        if root and not shadows(self.module, self.site.cls, root[0]):
            self.enum = self.enums.resolve(expression)
        if self.enum is None:
            return "Left unchanged: the pass cannot resolve this Enum and its members. Import it from a readable project module, then write the Enum annotation and default by hand."
        if mixes_values(self.enum.scope, self.enum.cls):
            return refused_enum_reason(self.enum.annotation)
        return None

    def _misfit_option(self) -> str | None:
        """Return why an option that the new annotation refuses stops the rewrite."""
        if self.role is not None:
            return None  # The role checks the options of its own type.
        kind = "Text" if self.kind in TEXT_FIELDS else self.kind
        if self.copy is not None and self.copy.identity is not None:
            kind = _IDENTITY_KINDS[self.copy.identity]
        elif self.enum is not None:
            kind = "Enum"
        for option in self.options:
            # The rewrite drops these beside an Enum, and reports the change.
            dropped = self.enum is not None and option.name in _DROPPED_BY_ENUM
            if (
                dropped
                or option.value is None
                or self.defaults.is_none(option.value)
                or kind_takes(kind, option.name, enum=self.enum is not None)
            ):
                continue
            return f"Left unchanged: `field()` takes no `{option.name}` on `{self.annotation}`. Remove it, then run the command again."
        return None

    def _misfit_choice(self) -> str | None:
        """Return why ``choices`` that the new annotation refuses stop the rewrite."""
        choices = self.by_name.get("choices")
        if choices is None:
            return None
        if self.kind in {"Dict", "List"}:
            return f"Left unchanged: a `{self.kind}` field takes no `choices` in the new form. Write the annotation by hand with an Enum or a shared field type as the type of each item, or remove `choices=`, then run the command again."
        if not isinstance(choices, (ast.List, ast.Tuple)):
            return None  # An Enum, which ``_set_enum`` checks.
        if not choices.elts:
            return "Left unchanged: `field()` refuses an empty `choices`. List the values or remove `choices=`, then run the command again."
        for choice in choices.elts:
            try:
                value = ast.literal_eval(choice)
            except (ValueError, TypeError):
                continue
            if type(value).__name__ != self.annotation:
                text = self.source.segment(choice)
                return f"Left unchanged: each choice needs the type of the field, `{self.annotation}`, and `{text}` has another type. Change `choices=`, then run the command again."
        return None

    def _set_annotation(self) -> str | None:
        identity_type = self.role.identity_type if self.role is not None else None
        if self.copy is not None:
            identity_type = self.copy.identity
        if self.enum is not None and (self.identifier or identity_type is not None):
            return "Left unchanged: an identifier or a generated value takes no Enum `choices`. Write `choices=` as a list of values or remove it, then run the command again."
        if identity_type is not None:
            self.annotation = self.types.identity(identity_type)
            return None
        if self.enum is not None:
            self.annotation = self.enum.annotation
            return None
        if self.kind == "List":
            annotation, item, reason = self._list_annotation()
            self.annotation, self.item_type = annotation or "", item
            return reason
        if self.kind == "Dict":
            return self._set_dict_annotation()
        self.annotation = self.types.scalar(self.kind)
        return None

    def _set_dict_annotation(self) -> str | None:
        value = self.by_name.get("value_type")
        if value is None:
            any_type = self.types.any()
            self.annotation = f"dict[str, {any_type}] | list[{any_type}]"
            return None
        if self._field_kind(value) not in _VALUE_OBJECTS:
            return "Left unchanged: the new form of a `Dict` takes a value object as its value type. Write `dict[str, Any]`, or a shared value-object type, by hand."
        item, reason = self._value_object_item(value)
        self.annotation, self.item_type = f"dict[str, {item}]", item
        return reason

    def _field_kind(self, expression: ast.expr) -> str | None:
        """Return the Protean field that an item type names or calls."""
        called = isinstance(expression, ast.Call)
        return resolve_field(self.module, expression.func if called else expression)  # type: ignore[attr-defined]

    def _value_object_item(self, item: ast.expr) -> tuple[str | None, str | None]:
        """Return the value object that an item names or gets from an entity, or the reason to leave it."""
        kind = self._field_kind(item)
        if not isinstance(item, ast.Call) or kind is None:
            return None, _unmapped_item_reason()
        arguments = bound_arguments(kind, item)
        if arguments is None or set(arguments) != set(POSITIONAL[kind]):
            return None, _item_options_reason()
        if "choices" in self.by_name:
            return (
                None,
                "Left unchanged: a value object takes no `choices`. Check the value in an invariant of the value object, then remove `choices=`.",
            )
        return self._element_name(kind, item)

    def _element_name(self, kind: str, call: ast.Call) -> tuple[str | None, str | None]:
        """Return the class that ``call`` names as an annotation writes it, or the reason to leave it."""
        if kind == "ValueObjectFromEntity":
            return self._written_name(call)
        found = self.links.element(self.module, kind, call, self.site.statement)
        if isinstance(found, str):
            return None, found
        expression = element_expression(kind, call)
        assert expression is not None
        if isinstance(expression, ast.Constant):
            return f'"{expression.value!s}"', None
        return self.source.segment(expression), None

    def _written_name(self, call: ast.Call) -> tuple[str | None, str | None]:
        """Return the value object class that the command writes for the entity of ``call``."""
        expression = element_expression("ValueObjectFromEntity", call)
        if expression is None or self.written is None or self.site.cls is None:
            return None, _unmapped_item_reason()
        found = self.written().for_field(expression, self.site.statement, self.site.cls)
        if isinstance(found, str):
            return None, found
        self.result.projection = found
        return found.name, None

    def _list_annotation(self) -> tuple[str | None, str | None, str | None]:
        content = self.by_name.get("content_type")
        if content is None:
            item = self.types.any()
            return f"list[{item}]", None, None
        if isinstance(content, ast.Name) and content.id == "list":
            return (
                None,
                None,
                "Left unchanged: a collection inside a collection is not a field. Write the item as a shared value-object type.",
            )
        kind = self._field_kind(content)
        if kind is not None:
            return self._protean_item(content, kind)
        return self._python_item(content)

    def _protean_item(
        self, content: ast.expr, kind: str
    ) -> tuple[str | None, str | None, str | None]:
        """Return the annotation of a Protean field used as a list item."""
        if kind in _VALUE_OBJECTS:
            item, reason = self._value_object_item(content)
            return f"list[{item}]", item, reason
        if kind in OTHER_FIELDS | IDENTITY_FIELDS | ELEMENT_FIELDS | {"Custom", "List"}:
            return (
                None,
                None,
                "Left unchanged: an annotation has no form for a list of this field. Write a shared item type by hand.",
            )
        if kind == "Status":
            return (
                None,
                None,
                "Left unchanged: an Enum item type needs a shared field type.",
            )
        if isinstance(content, ast.Call) and (content.args or content.keywords):
            return None, None, _item_options_reason()
        if kind == "Dict":
            any_type = self.types.any()
            item = f"dict[str, {any_type}]"
            return f"list[{item}]", item, None
        if kind in SCALARS:
            item = self.types.scalar(kind)
            return f"list[{item}]", item, None
        return self._unmapped_item()

    def _python_item(
        self, content: ast.expr
    ) -> tuple[str | None, str | None, str | None]:
        """Return the annotation of a builtin Python list item."""
        if isinstance(content, ast.Name) and content.id in {
            "str",
            "int",
            "float",
            "bool",
        }:
            return f"list[{content.id}]", content.id, None
        if isinstance(content, ast.Name) and content.id == "dict":
            any_type = self.types.any()
            item = f"dict[str, {any_type}]"
            return f"list[{item}]", item, None
        return self._unmapped_item()

    @staticmethod
    def _unmapped_item() -> tuple[None, None, str]:
        return (
            None,
            None,
            _unmapped_item_reason(),
        )

    def _set_default(self) -> str | None:
        if self.role is not None:
            self.default_text = self.role.factory
            self.has_default = self.default_factory = self.role.factory is not None
            return self._unset_identifier()
        reason = self._read_default()
        if reason:
            return reason
        if self.identifier:
            constant = self.has_default and not self.default_factory
            return identifier_default_reason() if constant else self._unset_identifier()
        if self.required and self._empty_text_default():
            return 'Left unchanged: the old field is required and refuses its own default `""`. Remove `default=` to keep the field required, or remove `required=True` to allow an empty value.'
        if self._optional(self.by_name.get("default")) and (
            self.has_default or self.kind not in {"List", "Dict"}
        ):
            self.annotation = _or_none(self.annotation)
        return None

    def _unset_identifier(self) -> str | None:
        """Return why an ``init=False`` identifier must stay, if nothing would fill it."""
        generated = self.role is not None and self.role.function == "auto"
        init = self.by_name.get("init")
        if (
            self.identifier
            and not generated
            and not self.has_default
            and isinstance(init, ast.Constant)
            and init.value is False
        ):
            return unset_identifier_reason()
        return None

    def _read_default(self) -> str | None:
        """Set the default of the new field, or return the reason to leave the call."""
        default = self.by_name.get("default")
        factory = self.by_name.get("default_factory")
        if isinstance(factory, ast.Constant) and factory.value is None:
            factory = None
        self.has_default = default is not None or factory is not None
        if default is not None:
            sorted_default = self.defaults.sort(default, self.enum)
            if sorted_default is None:
                if self.identifier:
                    return unsorted_identifier_default_reason()
                return "Left unchanged: the pass cannot sort this default. Choose `default=` for a value or `default_factory=` for a function."
            self.default_text, self.default_factory = sorted_default
            broken = self._broken_check(default)
            if broken is not None:
                return f"Left unchanged: `field()` refuses the default `{self.default_text}`, because it breaks `{broken}`. Change one of the two, then run the command again."
        elif factory is not None:
            self.default_text = self.source.segment(factory)
            self.default_factory = True
        elif not self.identifier:
            self._implicit_default()
        return None

    def _broken_check(self, default: ast.expr) -> str | None:
        """Return the option whose literal value refuses the literal value of ``default``."""
        if self.enum is not None:
            return None
        value = self.defaults.literal(default)
        for name, refuses in _REFUSES_DEFAULT.items():
            option = self.by_name.get(name)
            if option is not None and refuses(value, self.defaults.literal(option)):
                return f"{name}={self.source.segment(option)}"
        return None

    def _implicit_default(self) -> None:
        """Give an optional field the empty default its old function creates."""
        if self.required:
            return
        if self.kind in {"List", "Dict", "HasMany"}:
            self.default_text = "dict" if self.kind == "Dict" else "list"
            self.default_factory = True
        else:
            self.default_text = "None"

    def _optional(self, default: ast.expr | None) -> bool:
        """Return whether the old field accepts ``None``."""
        return (not self.required and not self.has_default) or (
            default is not None and self.defaults.is_none(default)
        )

    def _render(self) -> _Result:
        options, error_keys, reason = self._field_options()
        if reason:
            return self._leave(reason)
        reason = self._validate_error_keys(
            error_keys, self._declared_error_checks(options)
        )
        if reason:
            return self._leave(reason)
        function = self.role.function if self.role is not None else "field"
        arguments = [
            *self._leading_arguments(),
            *(f"{option.name}={option.source(self.module)}" for option in options),
            *self.trailing,
        ]
        assignment = ""
        if arguments or self.default_factory or self.role is not None:
            if self.default_text is not None:
                name = "default_factory" if self.default_factory else "default"
                arguments.append(f"{name}={self.default_text}")
            assignment = f" = {self.names[function]}({', '.join(arguments)})"
            self.result.uses = function
        elif self.default_text is not None:
            assignment = f" = {self.default_text}"
        text = f"{self.name}: {self.annotation}{assignment}"
        if not _is_statement(text):
            return self._leave(
                "Left unchanged: the pass cannot copy an argument of this call into one valid statement. Write the argument on one line, then run the command again."
            )
        shadowed = self._shadowed_builtin(text)
        if shadowed is not None:
            return self._leave(
                f"Left unchanged: this class, a function around it or the module rebinds `{shadowed}`, which the new field statement needs as the builtin. Rename that binding, then write this field statement by hand."
            )
        self.result.text = text
        self.result.behaviours = self._behaviours()
        return self.result

    def _leading_arguments(self) -> Iterable[str]:
        """Yield the arguments that state the field's role."""
        leading = self.role.leading if self.role is not None else None
        if leading is not None:
            yield leading
        if self.identifier and leading != "identifier=True":
            yield "identifier=True"

    def _shadowed_builtin(self, text: str) -> str | None:
        """Return a builtin name that ``text`` loads and the class, a function around it or the module rebinds."""
        scope = self.module.scope
        assert self.site.cls is not None
        shadowed = {
            node.id
            for node in ast.walk(ast.parse(text))
            if isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Load)
            and hasattr(builtins, node.id)
            and (
                node.id in scope.imported
                or node.id in scope.modules
                or node.id in scope.module_names
                or shadows(self.module, self.site.cls, node.id)
            )
        }
        return min(shadowed) if shadowed else None

    def _field_options(self) -> tuple[list[_Option], list[str], str | None]:
        options = []
        error_keys: list[str] = []
        for option in self.options:
            mapped, keys, reason = self._field_option(option)
            if reason:
                return [], [], reason
            error_keys.extend(keys)
            if mapped is not None:
                options.append(mapped)
        if self._adds_empty_floor() and not any(
            option.name == "min_length" for option in options
        ):
            options.append(_Option("min_length", rendered="0"))
        elif self._keeps_required_floor():
            options.append(_Option("min_length", rendered="1"))
        return options, error_keys, None

    def _field_option(
        self, option: _Option
    ) -> tuple[_Option | None, list[str], str | None]:
        """Map one old argument to its ``field()`` argument."""
        name = option.name
        if name in {
            "required",
            "default",
            "default_factory",
            "pickled",
            "enum_cls",
            "content_type",
            "value_type",
            "to_cls",
            "value_object_cls",
            "entity_cls",
            # ``Moves`` writes the stored name in a database model.
            "referenced_as",
            *IDENTITY_OPTIONS,
        }:
            return None, [], None
        if self.enum is not None and name in _DROPPED_BY_ENUM:
            return None, [], None
        value = option.value
        if name == "choices" and isinstance(value, ast.Tuple):
            rendered = (
                "["
                + ", ".join(self.source.segment(element) for element in value.elts)
                + "]"
            )
            return _Option(name, rendered=rendered), [], None
        if name == "transitions" and self.enum is not None:
            assert value is not None
            states = self.defaults.transition_map(value, self.enum)
            if states is None:
                return None, [], _unsettled_transitions_reason(self.enum)
            return _Option(name, rendered=states), [], None
        if name == "error_messages":
            assert value is not None
            messages, keys, reason = error_messages_text(self.module, value)
            if reason:
                return None, [], reason
            return _Option(name, rendered=messages), keys, None
        return _Option(name, value), [], None

    def _adds_empty_floor(self) -> bool:
        return not self.required and self._empty_text_default()

    def _empty_text_default(self) -> bool:
        """Return whether a string with no ``min_length`` defaults to ``""``."""
        if (
            self.enum is not None
            or self.role is not None
            or self.kind not in TEXT_FIELDS
            or "min_length" in self.by_name
        ):
            return False
        if self.default_factory:
            return self.default_text == "str"
        default = self.by_name.get("default")
        return default is not None and self.defaults.is_empty_text(default)

    def _keeps_required_floor(self) -> bool:
        """Return whether a required string needs ``min_length=1`` to keep refusing ``""``.

        The old required string refuses ``""`` even with a default. A plain
        ``str`` annotation keeps that floor, and ``str | None`` drops it.
        """
        return (
            (self.required or (self.copy is not None and self.copy.refuses_empty))
            and self.enum is None
            and self.kind in TEXT_FIELDS
            and "min_length" not in self.by_name
            and self.annotation.endswith(" | None")
        )

    def _declared_error_checks(self, options: list[_Option]) -> set[str]:
        """Return the checks that the rewritten arguments actually enable."""
        declared = {"unique"} if self.identifier else set()
        declared.update(
            option.name
            for option in options
            if option.name in CHECK_OPTIONS and self._enables_check(option)
        )
        return declared

    def _enables_check(self, option: _Option) -> bool:
        value = self.by_name.get(option.name)
        if value is None:
            return option.rendered is not None
        if option.name in {"unique", "frozen"}:
            return isinstance(value, ast.Constant) and value.value is True
        return not (isinstance(value, ast.Constant) and value.value is None)

    def _validate_error_keys(self, keys: list[str], declared: set[str]) -> str | None:
        for key in keys:
            if key == "required":
                if not self._required_message_allowed():
                    return "Left unchanged: the rewritten field does not declare the `required` error message. Remove that key, or add the argument that keeps the empty-value check."
            elif key != "type" and key not in declared:
                return f"Left unchanged: the rewritten field does not declare the `{key}` error message. Remove that key or add the matching `field()` argument."
        return None

    def _required_message_allowed(self) -> bool:
        if self.role is not None:
            return self.role.takes_required_message
        if self.identifier:
            return not self.has_default
        if self.required and not self.has_default:
            return True
        if self.kind == "List" and self.item_type == "str":
            return True
        if not self.has_default:
            return False
        if self.annotation == "str" and self.default_text not in {"None", '""', "''"}:
            minimum = self.by_name.get("min_length")
            if self._adds_empty_floor():
                return False
            return not (isinstance(minimum, ast.Constant) and minimum.value == 0)
        return False

    def _behaviours(self) -> list[tuple[str, str]]:
        if self.role is not None:
            return self.role.behaviours
        if self.identifier:
            return []
        return [*self.identity_findings, *self._value_behaviours()]

    def _value_behaviours(self) -> list[tuple[str, str]]:
        """Return the changes in the values that a field with no role holds."""
        found = []
        if (
            self.kind == "String"
            and "max_length" not in self.by_name
            and self.enum is None
        ):
            found.append(
                (
                    codes.FIELD_LENGTH_LIMIT_DROPPED,
                    "Add `field(max_length=...)` to keep a length limit. The stored column keeps 255 characters until a migration widens it.",
                )
            )
        empty = self._empty_values()
        if empty:
            values = " and ".join(empty)
            found.append(
                (
                    codes.FIELD_REFUSES_EMPTY,
                    f"The new form refuses {values}. Add `field(min_length=0)` for an empty field value, or a shared field type with `min_length=0` for an empty item.",
                )
            )
        return [*found, *self._enum_behaviours()]

    def _enum_behaviours(self) -> list[tuple[str, str]]:
        """Return the change in a field that held the value of an Enum member."""
        if self.enum is None:
            return []
        dropped = [
            name
            for name in ("max_length", "min_length", "sanitize")
            if name in self.by_name
        ]
        suffix = (
            f" The rewrite drops {', '.join(f'`{name}`' for name in dropped)}."
            if dropped
            else ""
        )
        return [
            (
                codes.FIELD_HOLDS_ENUM_MEMBER,
                f"The field now holds an Enum member instead of its value.{suffix}",
            )
        ]

    def _empty_values(self) -> list[str]:
        values = []
        if self.required and not self.has_default and self.kind == "List":
            values.append("`[]`")
        elif self.required and not self.has_default and self.kind == "Dict":
            # A dict of value objects takes no list in the old form either.
            values.extend(("`{}`",) if self.item_type else ("`{}`", "`[]`"))
        if self.kind == "List" and self.item_type == "str":
            values.append('an item `""`')
        if (
            self.kind in TEXT_FIELDS
            and self.enum is None
            and not self.required
            and self.has_default
            and "min_length" not in self.by_name
            and not self._adds_empty_floor()
            and self.default_text not in {"None", '""', "''"}
        ):
            values.append('`""`')
        return values

    def newly_refused(self) -> list[str]:
        """Return the empty values that a copy refuses, and the entity and the generated class accepted."""
        # The generated class checked ``choices`` too.
        if self.role is not None or self.identifier or "choices" in self.by_name:
            return []
        return self._empty_values()

    def _leave(self, reason: str) -> _Result:
        self.result.reason = reason
        self.result.text = None
        self.result.changes = ImportChanges()
        self.result.projection = None
        return self.result


# Options that the pass reads on a ``ValueObject`` call. A true ``identifier`` leaves the
# call unchanged.
_EMBEDDED_OPTIONS = {
    "default",
    "deprecated",
    "description",
    "error_messages",
    "identifier",
    "renamed_from",
    "required",
    "unique",
    "validators",
}
# Options that ``field()`` takes on a value object, beside those of ``_EMBEDDED_OPTIONS``.
_ANNOTATED_OPTIONS = {"default_factory", "frozen", "init"}
# Options that a field holding child entities takes.
_CHILD_OPTIONS = {
    "deprecated",
    "description",
    "error_messages",
    "frozen",
    "init",
    "renamed_from",
    "validators",
}


class _ElementStatement(_Statement):
    """The new statement of a field that names an element class."""

    options_taken: set[str] = _EMBEDDED_OPTIONS

    @override
    def _refused_option(self, present: set[str]) -> str | None:
        refused = present - self.options_taken - set(POSITIONAL[self.site.kind])
        if not refused:
            return None
        return f"Left unchanged: the new form of `{self.site.kind}` takes no `{min(refused)}`. Remove it, then run the command again."

    @override
    def _misfit_option(self) -> str | None:
        return None  # ``_refused_option`` checks each option.


class _ValueObjectStatement(_ElementStatement):
    """``address = ValueObject(Address)`` as ``address: Address | None = None``."""

    options_taken = _EMBEDDED_OPTIONS | {"referenced_as"}

    @override
    def _set_annotation(self) -> str | None:
        name, reason = self._element_name(self.site.kind, self.site.call)
        self.annotation = name or ""
        return reason


class _AssociationStatement(_ElementStatement):
    """``HasMany`` as a list of children, and ``HasOne`` as one optional child."""

    options_taken = _CHILD_OPTIONS

    @override
    def _bind_arguments(self) -> tuple[list[_Option], str | None]:
        options, reason = super()._bind_arguments()
        # The old form ignores ``required`` and ``referenced_as``. ``Links`` reads ``via``.
        ignored = {"required", "referenced_as", "via"}
        return [each for each in options if each.name not in ignored], reason

    @override
    def _refused_option(self, present: set[str]) -> str | None:
        if self.site.kind == "HasMany":
            present = present - {"min_length", "max_length"}
        return super()._refused_option(present)

    @override
    def _set_annotation(self) -> str | None:
        name, reason = self._element_name(self.site.kind, self.site.call)
        if reason:
            return reason
        self.annotation = f"list[{name}]" if self.site.kind == "HasMany" else name or ""
        association = self.links.association(self.site.statement)
        via = self.links.via(association) if association is not None else None
        if via is not None:
            self.trailing.append(f"via={quoted(via, self.source.encoding)}")
        return None

    @override
    def _optional(self, default: ast.expr | None) -> bool:
        return self.site.kind == "HasOne"

    @override
    def _validate_error_keys(self, keys: list[str], declared: set[str]) -> str | None:
        if "type" in keys:
            return "Left unchanged: a field that holds child entities takes no `invalid` error message. Remove that key, then run the command again."
        return super()._validate_error_keys(keys, declared)


class _ReferenceStatement(_ElementStatement):
    """A ``Reference`` to another aggregate as a plain field of its identifier type."""

    options_taken = _EMBEDDED_OPTIONS - {"renamed_from"}

    @override
    def _bind_arguments(self) -> tuple[list[_Option], str | None]:
        options, reason = super()._bind_arguments()
        # ``Links`` reads ``referenced_as`` for the name of the new field.
        return [each for each in options if each.name != "referenced_as"], reason

    @override
    def _set_annotation(self) -> str | None:
        link = self.links.link_field(self.module, self.site)
        if isinstance(link, str):
            return link
        self.name = link.name
        path = link.target.module.source.path
        settings = identity_settings(self.module.project, path)
        found = linked_identity(link.identifier, settings)
        if found is None:
            return f"Left unchanged: the source does not settle the identifier type of `{link.target.name}`. Write `{link.name}` by hand with that type: `str`, `int` or `uuid.UUID`."
        identity_type, held_text = found
        reason = self._name_reason() or self._length_reason(identity_type)
        if reason:
            return reason
        self.annotation = self.types.identity(identity_type)
        self.identity_findings = [
            (
                codes.REFERENCE_ATTRIBUTE_REMOVED,
                self._removed_fix(link.target, self.annotation),
            ),
            *(held_type(identity_type) if held_text else []),
        ]
        return None

    def _name_reason(self) -> str | None:
        """Return why the class cannot take the new field name."""
        assert self.site.cls is not None and self.site.target is not None
        holder = ClassRef(self.module, self.site.cls)
        reason = self.links.same_link(holder, self.site, self.name)
        if reason is not None:
            return reason
        kept = [s for s in self.site.cls.body if s is not self.site.statement]
        reader = read_of(self.site.target, kept)
        if reader is not None:
            return f"Left unchanged: line {reader.lineno} of the class body reads `{self.site.target}`, which the rewrite removes. Change that line, then run the command again."
        if self.links.taken(holder, self.name):
            return f"Left unchanged: the new field takes the name `{self.name}`, and this class, or a class above or below it, already has it. Rename the other one, then run the command again."
        if self._indexed(self.site.target, keys_only=False) is not False:
            return f"Left unchanged: an index names `{self.site.target}` or the pass cannot read `indexes`. Name `{self.name}` in the index, then run the command again."
        return None

    def _length_reason(self, identity_type: str) -> str | None:
        """Return why a text link in a stored key needs a length."""
        if identity_type != "string" or not self._unique_or_indexed():
            return None
        return f"Left unchanged: a stored `str` that is unique or indexed needs a length. Write `{self.name}` by hand with `field(max_length=...)`, and choose the length."

    @override
    def _set_default(self) -> str | None:
        default = self.by_name.get("default")
        if default is not None and not self.defaults.is_none(default):
            return "Left unchanged: the old default is an aggregate, and the new field holds its identifier. Write the new field statement by hand."
        return super()._set_default()

    def _removed_fix(self, target: ClassRef, annotation: str) -> str:
        """Return the fix that names the new field and what the class no longer has."""
        old = self.site.target
        checked = (
            " Each validator now receives the identifier."
            if "validators" in self.by_name
            else ""
        )
        return f"Use `{self.name}`. The `{old}` attribute and the `{old}` constructor keyword are removed: pass the identifier, and load the `{target.name}` from its repository.{checked} A fact event of this class now holds `{self.name}` too, and so does a value object from a `value_object_from_entity()` call that stays. A value object class that this command writes in the same run leaves it out. To state which aggregate the field names, declare `type {target.name}Id = {annotation}` and annotate both fields with it."


class _CustomStatement(_Statement):
    """``brand = Custom(Color, validators=[PlainValidator(parse)])`` as ``brand: Color | None = field(converter=parse, default=None)``."""

    type: CustomType
    # The type as the call writes it.
    type_name: str
    functions: CustomFunctions

    @override
    def _bind_arguments(self) -> tuple[list[_Option], str | None]:
        """Read the type and the Pydantic functions, and return the other arguments."""
        options, reason = super()._bind_arguments()
        consumed = {"python_type", "validators", "serializers"}
        arguments = {
            each.name: each.value
            for each in options
            if each.name in consumed and each.value is not None
        }
        if reason is None and len({each.name for each in options}) != len(options):
            reason = _repeated_argument_reason()
        if reason is None:
            reason = self._read_custom(arguments)
        return [each for each in options if each.name not in consumed], reason

    def _read_custom(self, arguments: dict[str, ast.expr]) -> str | None:
        """Set the type and the functions, or return the reason to leave the call."""
        expression = arguments.get("python_type")
        if expression is None:
            return "Left unchanged: the call names no type. Write the new field statement by hand."
        functions = read_functions(self.module, arguments)
        if isinstance(functions, str):
            return functions
        assert self.site.cls is not None
        found = read_type(
            self.module,
            self.links.classes,
            expression,
            self.site.cls,
            self.site.statement,
            self.name,
        )
        if isinstance(found, str):
            return found
        self.type, self.functions = found, functions
        self.kind, self.enum = found.kind, found.enum
        self.annotation = self.type_name = ".".join(dotted(expression))
        return self._argument_count_reason()

    def _argument_count_reason(self) -> str | None:
        """Return why a function that Protean cannot call with one value stops the rewrite."""
        for option, value in (
            ("converter", self.functions.converter),
            ("serializer", self.functions.serializer),
        ):
            function = self._function(value)
            if function is not None and not takes_one_value(function):
                text = self.source.segment(value) if value is not None else ""
                return f"Left unchanged: Protean calls the function in `{option}=` with the value alone, and `{text}` needs other arguments. Write a function that takes one value, then run the command again."
        return None

    def _function(self, value: ast.expr | None) -> ast.Lambda | ast.FunctionDef | None:
        """Return the function that ``value`` is or names, when the module shows it."""
        assert self.site.cls is not None
        if value is None or (
            isinstance(value, ast.Name)
            and shadows(self.module, self.site.cls, value.id)
        ):
            return None
        return called_function(self.source, value, self.defaults.callables)

    @override
    def _early_guard(self) -> str | None:
        if (
            self.copy is None
            and self.type.needs_functions
            and self.functions.serializer is not None
            and self._unique_or_indexed()
            and not self._stores_other_than_text()
        ):
            return "Left unchanged: the field is unique or an index can name it, and the source does not show that its serializer returns a type other than `str`. A `str` key needs a length, and a field with a `serializer` takes no `max_length`. Hold the key in a `str` field of its own, declared with `field(max_length=...)`. When the serializer returns another type, such as `int`, write the new field statement by hand."
        return super()._early_guard()

    def _stores_other_than_text(self) -> bool:
        """Return whether the source shows that the serializer returns a scalar other than ``str``."""
        assert self.site.cls is not None
        function = self._function(self.functions.serializer)
        returned = (
            function.returns
            if isinstance(function, ast.FunctionDef)
            else self.functions.return_type
        )
        return stores_other_than_text(self.module, returned, self.site.cls)

    @override
    def _refused_option(self, present: set[str]) -> str | None:
        set_options = {
            name
            for name in present
            if name not in self.by_name or not self.defaults.is_none(self.by_name[name])
        }
        if "choices" in set_options:
            return "Left unchanged: `Custom` takes no `choices`. Remove it, or use an Enum as the type, then run the command again."
        unknown = present - ALLOWED_OPTIONS
        if self.type.value_object:
            unknown |= set_options - _EMBEDDED_OPTIONS - _ANNOTATED_OPTIONS
        unknown |= {name for name in set_options if not self.type.takes(name)}
        if unknown:
            return f"Left unchanged: `field()` takes no `{min(unknown)}` on `{self.type_name}`. Remove it, then run the command again."
        return super()._refused_option(present)

    @override
    def _set_role(self) -> str | None:
        if self.identifier and not self.type.identifies:
            return f"Left unchanged: an identifier is `str`, `int` or `uuid.UUID`, and this field holds `{self.type_name}`. Choose one of these types, then write `field(identifier=True)` on it by hand."
        if self.flags & {"auto_now", "auto_now_add"}:
            if self.kind not in {"Date", "DateTime"}:
                return _not_a_time_reason(self.type_name)
            if self.functions.converter or self.functions.serializer:
                return "Left unchanged: `timestamp()` takes no converter and no serializer. Remove `validators=` and `serializers=`, then run the command again."
        elif self.kind == "Custom":
            return None
        return super()._set_role()

    @override
    def _set_enum(self) -> str | None:
        return None

    @override
    def _misfit_option(self) -> str | None:
        return None  # ``_refused_option`` checks each option.

    @override
    def _set_annotation(self) -> str | None:
        return None

    @override
    def _read_default(self) -> str | None:
        default = self.by_name.get("default")
        if default is not None and self.defaults.is_none(default):
            self.has_default, self.default_text = True, "None"
            return None
        return super()._read_default()

    @override
    def _field_options(self) -> tuple[list[_Option], list[str], str | None]:
        options, error_keys, reason = super()._field_options()
        functions = [
            _Option(name, value)
            for name, value in (
                ("converter", self.functions.converter),
                ("serializer", self.functions.serializer),
            )
            if value is not None
        ]
        if self._skipped_domain_sanitizer():
            # A field with ``sanitize`` unset follows ``[field_defaults] sanitize``.
            options = [
                _Option("sanitize", rendered="False"),
                *(option for option in options if option.name != "sanitize"),
            ]
        return [*functions, *options], error_keys, reason

    def _skipped_domain_sanitizer(self) -> bool:
        """Return whether the old field holds text that the domain's ``sanitize`` setting never cleaned."""
        sanitize = self.by_name.get("sanitize")
        return self.kind == "Text" and (
            sanitize is None or self.defaults.is_none(sanitize)
        )

    @override
    def _render(self) -> _Result:
        result = super()._render()
        if result.text is not None and self._holds_comment():
            return self._leave(
                f"Left unchanged: the rewrite would lose the comment inside this statement. Write `{result.text}` by hand, and move the comment to a line of its own."
            )
        return result

    def _holds_comment(self) -> bool:
        start = self.source.start(self.site.statement)
        end = self.source.end(self.site.statement)
        return self.source.holds_comment(start, end)

    @override
    def _behaviours(self) -> list[tuple[str, str]]:
        return [*self._custom_behaviours(), *super()._behaviours()]

    @override
    def _enum_behaviours(self) -> list[tuple[str, str]]:
        # The old field held the member of each value passed to it too. The docs state
        # the exception, a default written as the value.
        return []

    def _custom_behaviours(self) -> list[tuple[str, str]]:
        """Return the changes that come from the type and the functions of the call."""
        found = []
        written = {
            "converter": self.functions.converter,
            "serializer": self.functions.serializer,
        }
        missing = [f"`{name}`" for name, value in written.items() if value is None]
        if self.type.needs_functions and missing:
            found.append((codes.CUSTOM_OPTION_MISSING, self._missing_fix(missing)))
        if not self.type.needs_functions and len(missing) < len(written):
            found.append(
                (
                    codes.CONVERTER_ON_LEGAL_TYPE,
                    f"The class raises, because `{self.type_name}` is a field type that needs no `converter=` and no `serializer=`. Remove them, and check the value with `validators=[...]`.",
                )
            )
        found.extend(self._serializer_behaviours())
        if self.type.value_object and not self._on_message():
            found.append(
                (
                    codes.CUSTOM_VALUE_OBJECT_EMBEDDED,
                    f"The stored shape changes. Protean 0.18 stored `{self.type_name}` in one column, which holds a pickled dictionary on a SQL database. The field now has one column for each field of `{self.type_name}`. Move the stored values to the new columns.",
                )
            )
        return found

    def _missing_fix(self, missing: list[str]) -> str:
        subject = "is a custom type"
        if not self.type.resolved:
            subject = "counts as a custom type"
        fix = f"The class raises until `field()` has {' and '.join(missing)}, because `{self.type_name}` {subject}."
        if self.functions.serializer is None:
            fix += " Protean 0.18 wrote the value with the type's `to_dict()` when it had one, so pass a `serializer` that returns the same value."
            return fix + self._type_notes()
        return fix

    def _type_notes(self) -> str:
        """Return the notes on the class and the converter of a custom type, or an empty text."""
        notes = ""
        if self.type.needs_functions and not self.type.resolved:
            notes += f" The source does not show the class `{self.type_name}`, or one of its base classes. When `{self.type_name}` is an Enum, a value object or another name for a type such as `int`, it takes neither option. The class raises until you remove any that this statement has."
        if self.type.needs_functions and self.functions.converter is not None:
            notes += f" Protean calls the function in `converter=` only with a value that is neither `None` nor an instance of `{self.type_name}`. The old field called it with an instance too, and with `None` when the field was required. Move a check of an instance into `validators=[...]`."
        return notes

    def _serializer_behaviours(self) -> list[tuple[str, str]]:
        """Return the changes that the function in ``serializer=`` brings."""
        serializer = self.functions.serializer
        if serializer is None:
            return []
        old = (
            "the result of the type's `to_dict()` when it had one"
            if self.type.needs_functions or self.type.value_object
            else "the value and never called the serializer"
        )
        found = [
            (
                codes.SERIALIZER_FORM_CHANGED,
                f"The stored and published value is now what the function in `serializer=` returns. Protean 0.18 wrote {old}. Rows and events written before the upgrade keep the old form.{self._type_notes()}",
            )
        ]
        unannotated = self._unannotated_fix(serializer)
        if unannotated is not None:
            found.append((codes.SERIALIZER_RETURN_UNANNOTATED, unannotated))
        return found

    def _unannotated_fix(self, serializer: ast.expr) -> str | None:
        """Return the text of ``SERIALIZER_RETURN_UNANNOTATED``, or ``None`` when it does not apply."""
        assert self.site.cls is not None
        stated = self.functions.return_type
        if isinstance(serializer, ast.Lambda):
            annotation = return_annotation_to_add(self.module, stated, self.site.cls)
            return f"The class raises, because a lambda cannot state its return type. Replace it with a function that has {annotation}."
        if not isinstance(serializer, ast.Name):
            return None
        function = self._unannotated_function(serializer)
        if function is None:
            return None
        parts = dotted(stated) if stated is not None else []
        if parts and self.module.scope.is_local(parts[0], self.site.cls):
            # A module-level function cannot read a name of the function around the class.
            stated = None
        annotation = return_annotation_to_add(self.module, stated, self.site.cls)
        name = serializer.id
        if isinstance(function, ast.Lambda):
            return f"The class raises, because `{name}` is a lambda, which cannot state its return type. Replace it with a function that has {annotation}."
        return f"The class raises, because the function `{name}` has no return annotation. Declare `{name}` with {annotation}."

    def _unannotated_function(
        self, serializer: ast.Name
    ) -> ast.Lambda | ast.FunctionDef | None:
        """Return the module-level lambda or unannotated function that ``serializer`` names.

        ``None`` means that the source does not show one, or that the class raises for
        another reason: the type takes no serializer, or the function is a generator or
        an ``async def``.
        """
        assert self.site.cls is not None
        if (
            not self.type.needs_functions
            or shadows(self.module, self.site.cls, serializer.id)
            or self.module.scope.class_around_binds(serializer.id, self.site.statement)
        ):
            return None
        assigned = self.defaults.assigned.get(serializer.id)
        function = (
            assigned if isinstance(assigned, ast.Lambda) else self._function(serializer)
        )
        if function is None or (
            isinstance(function, ast.FunctionDef) and function.returns is not None
        ):
            return None
        # A star import below the function can bind the name again.
        stars = self.module.scope.bindings("*", self.site.cls)
        if any(star.lineno > function.lineno for star in stars):
            return None
        return None if _is_generator(function) else function

    def _on_message(self) -> bool:
        assert self.site.cls is not None
        holder = ClassRef(self.module, self.site.cls)
        return self.links.classes.kind(holder) in {"Command", "Event", "Query"}


# The statement class of each kind that has rules of its own.
_FORMS: dict[str, type[_Statement]] = {
    "Custom": _CustomStatement,
    "HasMany": _AssociationStatement,
    "HasOne": _AssociationStatement,
    "Reference": _ReferenceStatement,
    "ValueObject": _ValueObjectStatement,
    "ValueObjectFromEntity": _ValueObjectStatement,
}


def _is_generator(function: ast.Lambda | ast.FunctionDef) -> bool:
    """Return whether ``function`` is a generator function.

    A ``yield`` in the body of a nested function does not count. One in the defaults or
    the decorators of that function, or in the source of a comprehension, does.
    """
    stack: list[ast.AST] = (
        [function.body] if isinstance(function, ast.Lambda) else [*function.body]
    )
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            return True
        if isinstance(node, ast.Lambda):
            stack.append(node.args)
        elif isinstance(node, FUNCTIONS):
            stack.extend(
                part
                for part in ast.iter_child_nodes(node)
                if not isinstance(part, ast.stmt)
            )
        else:
            stack.extend(ast.iter_child_nodes(node))
    return False


def _call(site: FieldCall | ast.Call) -> ast.Call:
    return site if isinstance(site, ast.Call) else site.call


def _lost_options(declaration: Declaration) -> str:
    """Return the part of the fix that names the options a deleted line set."""
    value = field_value(declaration.statement)
    arguments: dict[str, ast.expr] = {}
    if declaration.call is not None:
        call = declaration.call
        arguments = bound_arguments(call.kind, call.call) or {}
    elif isinstance(value, ast.Call):
        arguments = {k.arg: k.value for k in value.keywords if k.arg is not None}
    lost = [
        f"`{name}`"
        for name, option in arguments.items()
        if name not in {"python_type", "referenced_as", "to_cls"}
        and not is_false(option)
    ]
    if not lost:
        return ""
    return f" The rewrite drops {', '.join(lost)}, and the new link does not apply what the line set there."


def _replacement_names(edits: list[Edit]) -> set[str]:
    """Return the names loaded by statements that replace old field calls."""
    return {
        node.id
        for edit in edits
        for node in ast.walk(ast.parse(edit.text))
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }


def _is_statement(text: str) -> bool:
    """Return whether ``text`` parses as one statement."""
    try:
        return len(ast.parse(text).body) == 1
    except SyntaxError:
        return False


def _or_none(annotation: str) -> str:
    """Return ``annotation`` with ``None`` allowed. A quoted name takes it inside the quotes."""
    if annotation.startswith('"'):
        return f'{annotation[:-1]} | None"'
    return f"{annotation} | None"


def _end_line(statement: ast.stmt) -> int:
    return statement.end_lineno or statement.lineno


def _database_assigned(site: FieldCall) -> bool:
    """Return whether ``site`` is an ``Auto`` with a literal true ``increment``."""
    arguments = bound_arguments(site.kind, site.call) or {}
    increment = arguments.get("increment")
    return (
        site.kind == "Auto"
        and isinstance(increment, ast.Constant)
        and increment.value is True
    )


def _increment_fix(
    classes: ProjectClasses, module: ModuleContext, site: FieldCall
) -> str:
    """Return the fix for a field whose value the database assigned."""
    flag = (bound_arguments(site.kind, site.call) or {}).get("identifier")
    refused = site.owner is not None and classes.refuses_unique(
        ClassRef(module, site.owner)
    )
    unique = "" if refused else ", unique=True"
    key = "`field(identifier=True, default_factory=...)`"
    form = f"`field(default_factory=...{unique})`"
    if isinstance(flag, ast.Constant) and flag.value is True:
        form = key
    elif flag is not None and not is_false(flag):
        form = f"{key} when `identifier` is true, or {form} when it is false,"
    place = "by hand" if site.owner else "on each class that declares the field"
    return f"Left unchanged: the new form has no `increment`, because no database assigns a field's value. Write {form} {place}, with a function that returns the next number. The `increment` entry of the migration guide gives the DDL step for each database. {guide('autoincrementtrue-is-removed')}"


def _shared_type_reason(kind: str) -> str:
    if kind == "ValueObjectFromEntity":
        return "Left unchanged: this `ValueObjectFromEntity` call is neither the value of a class field nor the item of a `List` or `Dict` field. Write the annotation on each class that declares the field."
    if kind in ELEMENT_FIELDS:
        return f"Left unchanged: this `{kind}` call is outside a class field statement. Write the annotation on each class that declares the field."
    return "Left unchanged: a field call outside a class field statement becomes a shared field type. Declare that type, then reference it here."


def _in_value_object_list(module: ModuleContext, site: FieldCall) -> bool:
    """Return whether the call of ``site`` is an argument of a ``ValueObjectList`` call."""
    node = module.source.parents.get(site.call)
    while node is not None and node is not site.statement:
        if (
            isinstance(node, ast.Call)
            and resolve_field(module, node.func) == "ValueObjectList"
        ):
            return True
        node = module.source.parents.get(node)
    return False


def _value_object_list_reason() -> str:
    return "Left unchanged: `ValueObjectList` no longer holds value objects. Write a list annotation, such as `list[Address] = field(default_factory=list)`, by hand."


def _value_object_read_reason(extended: bool) -> str:
    if extended:
        return "Left unchanged: this class extends the removed `ValueObject` field. Remove the class, and annotate each field that uses it with the value object class."
    return "Left unchanged: this name still reads the removed `ValueObject` field. Use the value object class in its place."


def _unsettled_transitions_reason(enum: EnumInfo) -> str:
    return f"Left unchanged: the source does not show that each state in `transitions` is a member of `{enum.annotation}`. Write the map in the call, with each state as a member such as `{enum.annotation}.{next(iter(enum.members), '...')}`, then run the command again."


def _unmapped_item_reason() -> str:
    return "Left unchanged: the pass cannot map this item type. Write a shared field type by hand."


def _item_options_reason() -> str:
    return "Left unchanged: an item type with options needs a shared field type. Declare the limits on that type."


def _function_clash_reason(function: str, names: dict[str, str]) -> str:
    return f"Left unchanged: this class, a function around it or the module already binds `{names[function]}` to another function. Rename that binding, import `protean.fields.{function}` under a free name, then write this field statement by hand."


def _not_a_time_reason(kind: str) -> str:
    return f"Left unchanged: `{kind}` holds no time, so `auto_now` and `auto_now_add` have no new form on it. Remove the option, then run the command again."


def _repeated_argument_reason() -> str:
    return "Left unchanged: the call repeats an argument. Write the new field statement by hand."


def _quoted_reason() -> str:
    return "Left unchanged: a quoted annotation holds this field call. Remove the quotes, then run the command again."


def _several_calls_reason() -> str:
    return "Left unchanged: this statement holds more than one field call. Write one annotation and one default by hand."


def _conditional_import_reason() -> str:
    return "Left unchanged: a conditional import binds this field function. Make the import unconditional, then write the new field statement by hand."


def _line(form: OldForm) -> int:
    element = form.finding.element or ""
    line = element.rpartition(":")[2]
    return int(line) if line.isdigit() else 0
