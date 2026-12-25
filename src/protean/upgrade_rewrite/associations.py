"""Settle each association together with the link declarations of its child.

A rewritten parent field makes Protean add the child's link and parent object. A
child that still declares one of them raises, and an old association needs them
as they are. Each group of related associations and declarations is therefore
rewritten together or left together, whichever module the command reads first.
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from dataclasses import dataclass, field

from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import (
    ClassRef,
    IdentifierField,
    ProjectClasses,
    is_false,
    literal_name,
)
from protean.upgrade_rewrite.field_names import (
    ASSOCIATIONS,
    IDENTITY_FIELDS,
    SCALARS,
    FieldCall,
    bound_arguments,
    conditional_import,
    declared_name,
    element_expression,
    field_calls,
    field_value,
    resolve_new,
)
from protean.upgrade_rewrite.findings import display_path
from protean.upgrade_rewrite.project import Project
from protean.upgrade_rewrite.scope import class_bindings, dotted
from protean.upgrade_rewrite.source import SourceFile
from protean.utils.inflection import underscore

# Returns why the field pass cannot write one association, or ``None``.
Check = Callable[["Links", ModuleContext, FieldCall], str | None]


@dataclass(eq=False)
class Association:
    """A field that holds child entities, in the old or in the new form."""

    parent: ClassRef
    child: ClassRef
    statement: ast.stmt
    # The old call, or ``None`` for a field in the new form.
    call: FieldCall | None
    # The literal ``via``: ``""`` for none, ``None`` for one the source does not settle.
    via: str | None
    # The link name under each class that has the field, the subclasses of the parent included.
    links: dict[ClassRef, str | None] = field(default_factory=dict)

    @property
    def label(self) -> str:
        """Return ``Parent.field``."""
        return f"{self.parent.name}.{declared_name(self.statement) or '?'}"


@dataclass(eq=False)
class Declaration:
    """A statement of a child that declares its link or its parent object."""

    child: ClassRef
    owner: ClassRef
    association: Association
    statement: ast.stmt
    name: str
    call: FieldCall | None

    @property
    def label(self) -> str:
        """Return ``Child.field``."""
        return f"{self.child.name}.{self.name}"


@dataclass(eq=False)
class Group:
    """The associations and declarations that change together."""

    associations: list[Association]
    declarations: list[Declaration] = field(default_factory=list)
    # Why a statement stops the rewrite, by statement.
    reasons: dict[ast.stmt, str] = field(default_factory=dict)

    def reason(self, statement: ast.stmt) -> str | None:
        """Return why ``statement`` stays: its own reason, else the member that stops the group."""
        if not self.reasons:
            return None
        if statement in self.reasons:
            return self.reasons[statement]
        blocker = next(m for m in self._members() if m.statement in self.reasons)
        module = blocker.child.module
        if isinstance(blocker, Association):
            module = blocker.parent.module
        place = f"{display_path(module.source.path)}:{blocker.statement.lineno}"
        return f"Left unchanged: this line changes together with `{blocker.label}` at {place}, which the command cannot rewrite. Fix that line, then run the command again."

    def _members(self) -> list[Association | Declaration]:
        return [*self.associations, *self.declarations]

    def links_of(self, owner: ClassRef) -> set[str | None]:
        """Return the link names that the associations of ``owner`` read."""
        return {a.links[owner] for a in self.associations if owner in a.links}


@dataclass
class LinkField:
    """The plain field that replaces a ``Reference`` to another aggregate."""

    name: str
    target: ClassRef
    identifier: IdentifierField


class Links:
    """Answer what happens to each association and ``Reference`` of a project."""

    def __init__(self, project: Project, check: Check) -> None:
        self.classes = ProjectClasses(project)
        self._check = check
        self._calls: dict[SourceFile, list[FieldCall]] = {}
        self._groups: dict[ast.stmt, Group] = {}
        self._associations: dict[ast.stmt, Association] = {}
        self._declarations: dict[ast.stmt, Declaration] = {}
        for source in self.classes.sources():
            self._collect(self.classes.module(source))
        for association in self._associations.values():
            self._set_links(association)
        for members in _connected(list(self._associations.values())):
            self._settle(Group(members))

    def calls(self, module: ModuleContext) -> list[FieldCall]:
        """Return the old field calls of ``module``, read once."""
        if module.source not in self._calls:
            shared = self.classes.module(module.source)
            self._calls[module.source] = field_calls(shared)
        return self._calls[module.source]

    # --- answers for the field pass ---------------------------------------

    def association(self, statement: ast.stmt) -> Association | None:
        """Return the association that ``statement`` declares, if its child is an entity."""
        return self._associations.get(statement)

    def left(self, statement: ast.stmt) -> str | None:
        """Return why ``statement`` stays with its group, or ``None``."""
        group = self._groups.get(statement)
        return group.reason(statement) if group is not None else None

    def deleted(self, statement: ast.stmt) -> Declaration | None:
        """Return the declaration that ``statement`` holds, when the rewrite deletes it."""
        group = self._groups.get(statement)
        if group is None or group.reasons:
            return None
        return self._declarations.get(statement)

    def plain_deletions(self, module: ModuleContext) -> list[Declaration]:
        """Return the deleted declarations of ``module`` that hold no old field call."""
        return [
            declaration
            for statement, declaration in self._declarations.items()
            if declaration.call is None
            and declaration.child.module.source is module.source
            and self.deleted(statement) is not None
        ]

    def element(
        self, module: ModuleContext, kind: str, call: ast.Call, at: ast.AST
    ) -> ClassRef | str:
        """Return the class that an element field names, or the reason to leave the call.

        The class is a value object for ``ValueObject`` and an entity for an
        association.
        """
        expression = element_expression(kind, call)
        if expression is None:
            return f"Left unchanged: the pass cannot read the class that this `{kind}` names. Write the new field statement by hand."
        text = module.source.segment(expression)
        quoted = expression.value if isinstance(expression, ast.Constant) else ""
        if "." in str(quoted) and kind != "Reference":
            return f"Left unchanged: a quoted annotation holds a class name with no path. Import the class of `{text}`, then name it here."
        found = self.classes.resolve(module, expression, at)
        if found is None:
            return f"Left unchanged: the command cannot find one class for `{text}` in the source it reads. Import the class or give it a name of its own, then run the command again."
        wanted = "ValueObject" if kind == "ValueObject" else "Entity"
        if kind == "Reference":
            return found
        return self._kind_reason(found, wanted) or found

    def _kind_reason(self, found: ClassRef, wanted: str) -> str | None:
        kind = self.classes.kind(found)
        if kind == wanted:
            return None
        if kind is None:
            return f"Left unchanged: the source does not state the element kind of `{found.name}`. Write the new field statement by hand."
        if kind == "Aggregate":
            return f"Left unchanged: `{found.name}` is an aggregate, and an annotation cannot name one. Hold its identifier in a plain field, or make `{found.name}` an entity of this aggregate."
        return f"Left unchanged: `{found.name}` is a `{kind}`, and this field needs a class of kind `{wanted}`. Write the new field statement by hand."

    def link_field(self, module: ModuleContext, site: FieldCall) -> LinkField | str:
        """Return the plain field for a ``Reference`` to another aggregate, or the reason to leave it."""
        assert site.cls is not None and site.target is not None
        target = self.element(module, "Reference", site.call, site.statement)
        if isinstance(target, str):
            return target
        reason = self._parent_reason(ClassRef(module, site.cls), target)
        if reason:
            return reason
        kind = self.classes.kind(target)
        if kind != "Aggregate":
            stated = f"is a `{kind}`" if kind else "has no element kind in the source"
            return f"Left unchanged: `{target.name}` {stated}, and only an aggregate's identity can stand in a plain field. Hold the identifier of its aggregate, or write the new field statement by hand."
        identifier = self.classes.identifier(target)
        if identifier is None:
            return _unsettled_identifier(target)
        arguments = bound_arguments("Reference", site.call) or {}
        stored = literal_name(arguments.get("referenced_as"))
        if stored is None:
            return _unsettled_option("referenced_as")
        return LinkField(
            stored or f"{site.target}_{identifier.attribute}", target, identifier
        )

    def _parent_reason(self, holder: ClassRef, target: ClassRef) -> str | None:
        """Return why a ``Reference`` stays when ``target`` is or may be the parent of its class.

        A class that an entity extends passes the ``Reference`` on to that entity.
        """
        for child in [holder, *self.classes.descendants(holder)]:
            if self.classes.kind(child) != "Entity":
                continue
            part_of = self.classes.elements(child.module).option(child.cls, "part_of")
            parent = (
                self.classes.resolve(child.module, part_of, child.cls)
                if part_of is not None
                else None
            )
            if parent is None:
                return f"Left unchanged: the command cannot find the parent of `{child.name}` in the source. Name it with `part_of=` on the class statement, then run the command again."
            if parent != target:
                continue
            if child != holder:
                return f"Left unchanged: `{child.name}` is a child of `{target.name}` and takes this `Reference` from `{holder.name}`. Declare it on `{child.name}`, then run the command again."
            return f"Left unchanged: the command finds no field of `{target.name}` that holds `{child.name}`. Declare the child on `{target.name}` with `list[{child.name}]` or `{child.name} | None`, then delete this line."
        return None

    def taken(self, owner: ClassRef, name: str) -> bool:
        """Return whether ``owner`` or a project class it extends binds ``name`` in its body."""
        return any(
            name in names
            for each in [owner, *self.classes.ancestors(owner)]
            for _statement, names in class_bindings(each.cls)
        )

    # --- reading the associations ------------------------------------------

    def _collect(self, module: ModuleContext) -> None:
        """Record each association that ``module`` declares, in the old and in the new form."""
        calls = self.calls(module)
        for call in calls:
            if call.kind in ASSOCIATIONS and call.cls is not None:
                self._collect_old(module, call.cls, call)
        old = {call.statement for call in calls}
        for node in ast.walk(module.source.tree):
            for statement in node.body if isinstance(node, ast.ClassDef) else []:
                if isinstance(statement, ast.AnnAssign) and statement not in old:
                    self._collect_new(module, node, statement)  # type: ignore[arg-type]

    def _collect_old(
        self, module: ModuleContext, cls: ast.ClassDef, call: FieldCall
    ) -> None:
        child = self.element(module, call.kind, call.call, call.statement)
        if isinstance(child, ClassRef):
            arguments = bound_arguments(call.kind, call.call) or {}
            via = literal_name(arguments.get("via"))
            self._add(module, cls, child, call.statement, call, via)

    def _collect_new(
        self, module: ModuleContext, cls: ast.ClassDef, statement: ast.AnnAssign
    ) -> None:
        """Record a field whose annotation holds a child entity."""
        named = _child_annotation(statement.annotation)
        if named is None or declared_name(statement) is None:
            return
        child = self.classes.resolve(module, named, statement)
        if child is None or self.classes.kind(child) != "Entity":
            return
        if self.classes.kind(ClassRef(module, cls)) not in {"Aggregate", "Entity"}:
            return
        via: str | None = ""
        value = statement.value
        if isinstance(value, ast.Call) and resolve_new(module, value.func) == "field":
            arguments = {k.arg: k.value for k in value.keywords}
            via = None if None in arguments else literal_name(arguments.get("via"))
        self._add(module, cls, child, statement, None, via)

    def _add(
        self,
        module: ModuleContext,
        cls: ast.ClassDef,
        child: ClassRef,
        statement: ast.stmt,
        call: FieldCall | None,
        via: str | None,
    ) -> None:
        self._associations[statement] = Association(
            ClassRef(module, cls), child, statement, call, via
        )

    def _set_links(self, association: Association) -> None:
        parent = association.parent
        for owner in [parent, *self.classes.descendants(parent)]:
            association.links[owner] = self._link(association, owner)

    def _link(self, association: Association, owner: ClassRef) -> str | None:
        """Return the child attribute that holds the identifier of ``owner``."""
        if association.via != "":
            return association.via
        if association.call is None:
            return f"{underscore(owner.name)}_id"
        identifier = self.classes.identifier(owner)
        if identifier is None:
            return None
        return f"{underscore(owner.name)}_{identifier.attribute}"

    def via(self, association: Association) -> str | None:
        """Return the ``via`` that keeps the link of an association, or ``None`` when it needs none."""
        link = association.links[association.parent]
        default = f"{underscore(association.parent.name)}_id"
        if link == default and not (association.via and len(association.links) > 1):
            return None
        return link

    # --- settling a group ---------------------------------------------------

    def _settle(self, group: Group) -> None:
        for association in group.associations:
            self._groups[association.statement] = group
        for association in group.associations:
            for owner, link in association.links.items():
                self._find_declarations(group, association, owner, link)
        for declaration in group.declarations:
            reason = self._declaration_reason(group, declaration)
            if reason:
                group.reasons.setdefault(declaration.statement, reason)
        for association in group.associations:
            reason = self._association_reason(group, association)
            if reason:
                group.reasons[association.statement] = reason

    def _association_reason(self, group: Group, association: Association) -> str | None:
        if association.call is not None:
            module = association.parent.module
            reason = self._check(self, module, association.call)
            if reason:
                return reason
            reason = self._link_reason(association)
            if reason:
                return reason
        return self._shared_link_reason(group, association) or self._clash_reason(
            group, association
        )

    def _link_reason(self, association: Association) -> str | None:
        """Return why the new form cannot keep the link of an old association."""
        parent = association.parent
        if association.via is None:
            return _unsettled_option("via")
        if association.via:
            objects = {underscore(owner.name) for owner in association.links}
            via = association.via
            if not via.isidentifier() or "__" in via or via in objects:
                return f"Left unchanged: the new form refuses `{via}` as `via`. It takes a name with no `__` that differs from the parent object's name. Rename the link and its stored column, then write the new field statement by hand."
            return None
        for owner, link in association.links.items():
            if link is None:
                return _unsettled_identifier(owner)
        varies = len(association.links) > 1 or self.classes.abstract(parent)
        if varies and any(
            link != f"{underscore(owner.name)}_id"
            for owner, link in association.links.items()
        ):
            return f"Left unchanged: each class that extends `{parent.name}` stores this link under its own name, and one `via` cannot keep them all. Declare the field on each of those classes, then run the command again."
        return None

    @staticmethod
    def _shared_link_reason(group: Group, association: Association) -> str | None:
        """Return why two fields of one parent cannot read one link."""
        for other in group.associations:
            if other is association or other.child != association.child:
                continue
            for owner, link in association.links.items():
                if link is not None and other.links.get(owner) == link:
                    return f"Left unchanged: `{association.label}` and `{other.label}` read the same link `{link}`, which the new form refuses. Give one of them its own `via`, and move its stored links to that column."
        return None

    def _clash_reason(self, group: Group, association: Association) -> str | None:
        """Return why a name of the child stops the link or the parent object."""
        child = association.child
        deleted = {d.statement for d in group.declarations}
        identifier = self.classes.identifier(child)
        for owner, link in association.links.items():
            names = {underscore(owner.name), link}
            if identifier is not None and identifier.name in names:
                return _clash(child, identifier.name)
            for each in [child, *self.classes.ancestors(child)]:
                bound = _kept_names(each, deleted) & names
                if bound:
                    return _clash(each, min(name for name in bound if name))
                if self._stray_reference(each, owner, deleted):
                    return f"Left unchanged: `{each.name}` declares a `Reference` to `{owner.name}` that the command cannot delete. Delete it by hand, then run the command again."
        return None

    def _stray_reference(
        self, child: ClassRef, owner: ClassRef, deleted: set[ast.stmt]
    ) -> bool:
        return any(
            call.statement not in deleted for call in self._references(child, owner)
        )

    def _references(self, child: ClassRef, owner: ClassRef) -> list[FieldCall]:
        """Return each ``Reference`` to ``owner`` in the body of ``child``."""
        found = []
        for call in self.calls(child.module):
            if call.kind != "Reference" or call.owner is not child.cls:
                continue
            expression = element_expression(call.kind, call.call)
            if (
                expression is not None
                and self.classes.resolve(child.module, expression, call.statement)
                == owner
            ):
                found.append(call)
        return found

    # --- the declarations of a child ----------------------------------------

    def _find_declarations(
        self, group: Group, association: Association, owner: ClassRef, link: str | None
    ) -> None:
        """Record the statements of the child that the new parent field replaces."""
        child = association.child
        calls = {c.statement: c for c in self.calls(child.module) if c.cls is child.cls}
        parents = {call.statement for call in self._references(child, owner)}
        for statement in child.cls.body:
            if statement in self._declarations:
                continue
            call = calls.get(statement)
            if statement in parents or (
                declared_name(statement) == link and _is_link_field(statement, call)
            ):
                name = declared_name(statement) or "?"
                declaration = Declaration(
                    child, owner, association, statement, name, call
                )
                group.declarations.append(declaration)
                self._groups[statement] = group
                self._declarations[statement] = declaration

    def _declaration_reason(self, group: Group, declaration: Declaration) -> str | None:
        """Return why the rewrite cannot delete a declaration."""
        call = declaration.call
        if call is None:
            return self._plain_reason(declaration)
        if call.several or call.target is None:
            return "Left unchanged: this statement holds more than one declaration. Write one field in each statement, then run the command again."
        if conditional_import(declaration.child.module, call.call.func):
            return "Left unchanged: a conditional import binds this field function. Make the import unconditional, then run the command again."
        arguments = bound_arguments(call.kind, call.call)
        if arguments is None:
            return "Left unchanged: the call unpacks arguments or passes too many of them by position. Write each option as a keyword, then run the command again."
        flag = arguments.get("identifier")
        if flag is not None and not is_false(flag):
            return _identifies(declaration)
        if call.kind == "Reference":
            return self._reference_reason(group, declaration, arguments)
        return None

    @staticmethod
    def _plain_reason(declaration: Declaration) -> str | None:
        value = field_value(declaration.statement)
        if isinstance(value, ast.Call) and any(
            keyword.arg is None
            or (keyword.arg == "identifier" and not is_false(keyword.value))
            for keyword in value.keywords
        ):
            return _identifies(declaration)
        return None

    def _reference_reason(
        self, group: Group, declaration: Declaration, arguments: dict[str, ast.expr]
    ) -> str | None:
        """Return why a child's ``Reference`` to its parent differs from the one Protean adds."""
        owner = declaration.owner
        parent_object = underscore(owner.name)
        if declaration.name != parent_object:
            return f"Left unchanged: Protean names the parent object `{parent_object}`, and this `Reference` is named `{declaration.name}`. Rename it to `{parent_object}` and update the code that reads it, then run the command again."
        stored = literal_name(arguments.get("referenced_as"))
        if stored is None:
            return _unsettled_option("referenced_as")
        if not stored:
            identifier = self.classes.identifier(owner)
            if identifier is None:
                return _unsettled_identifier(owner)
            stored = f"{parent_object}_{identifier.attribute}"
        links = group.links_of(owner)
        if stored not in links:
            read = ", ".join(sorted(f"`{link}`" for link in links if link))
            return f"Left unchanged: this `Reference` stores the link under `{stored}`, and `{owner.name}` reads {read or 'another name'}. Make the two names match with `via=` or `referenced_as=`, then run the command again."
        return None


def _is_link_field(statement: ast.stmt, call: FieldCall | None) -> bool:
    """Return whether ``statement`` declares a plain field, which can hold a link."""
    if call is not None:
        return call.kind in SCALARS | IDENTITY_FIELDS
    if not isinstance(statement, ast.AnnAssign):
        return False
    annotation = statement.annotation
    if isinstance(annotation, ast.Subscript):
        annotation = annotation.value
    return dotted(annotation)[-1:] != ["ClassVar"]


def _connected(associations: list[Association]) -> list[list[Association]]:
    """Group the associations that share a child with a parent or a link."""
    groups: list[tuple[set[tuple[ClassRef, object]], list[Association]]] = []
    for association in associations:
        keys: set[tuple[ClassRef, object]] = set()
        for owner, link in association.links.items():
            keys.add((association.child, owner))
            if link is not None:
                keys.add((association.child, link))
        members = [association]
        for group in [g for g in groups if g[0] & keys]:
            groups.remove(group)
            keys |= group[0]
            members = [*group[1], *members]
        groups.append((keys, members))
    return [members for _keys, members in groups]


def _kept_names(ref: ClassRef, deleted: set[ast.stmt]) -> set[str | None]:
    """Return the names that the body of ``ref`` binds outside the ``deleted`` statements."""
    return {
        name
        for statement, bound in class_bindings(ref.cls)
        if statement not in deleted
        for name in bound
    }


def _child_annotation(annotation: ast.expr) -> ast.expr | None:
    """Return the class that an annotation of a child field names, such as ``list[X]`` or ``X | None``."""
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        return _quoted_annotation(annotation.value)
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        sides = [s for s in (annotation.left, annotation.right) if not is_false(s)]
        return _quoted_or_named(sides[0]) if len(sides) == 1 else None
    if isinstance(annotation, ast.Subscript):
        holder = dotted(annotation.value)[-1:]
        holds = holder in (["list"], ["List"], ["Optional"])
        return _quoted_or_named(annotation.slice) if holds else None
    return _quoted_or_named(annotation)


def _quoted_annotation(text: str) -> ast.expr | None:
    """Return the class that a quoted annotation names, as a quoted name."""
    try:
        parsed = ast.parse(text, mode="eval").body
    except SyntaxError:
        return None
    named = None if isinstance(parsed, ast.Constant) else _child_annotation(parsed)
    parts = dotted(named) if named is not None else []
    return ast.Constant(".".join(parts)) if parts else None


def _quoted_or_named(expression: ast.expr) -> ast.expr | None:
    return (
        expression
        if isinstance(expression, ast.Constant | ast.Name | ast.Attribute)
        else None
    )


def _identifies(declaration: Declaration) -> str:
    return f"Left unchanged: `{declaration.label}` is the identifier of `{declaration.child.name}`, and the parent's field would replace it. Give `{declaration.child.name}` another identifier, or write both classes by hand."


def _clash(owner: ClassRef, name: str) -> str:
    return f"Left unchanged: the new form adds `{name}` to the child, and `{owner.name}` already has that name. Rename `{owner.name}.{name}`, then run the command again."


def _unsettled_identifier(owner: ClassRef) -> str:
    return f"Left unchanged: the source does not settle the identifier of `{owner.name}`, so the stored link name is unknown. Write the new field statement by hand, and keep the name of the stored column."


def _unsettled_option(name: str) -> str:
    return f"Left unchanged: `{name}` is not a string literal, so the stored link name is unknown. Write the name as a string, then run the command again."
