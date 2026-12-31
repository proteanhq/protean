"""Settle each association together with the link declarations of its child.

A rewritten parent field makes Protean add the child's link and parent object. A
child that still declares one of them raises, and an old association needs them
as they are. Each group of related associations and declarations is therefore
rewritten together or left together, whichever module the command reads first.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from keyword import iskeyword

from protean.core.entity import BaseEntity
from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import (
    ClassRef,
    IdentifierField,
    ProjectClasses,
    is_false,
    literal_name,
)
from protean.upgrade_rewrite.custom_fields import named_identity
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
    is_class_variable,
    quoted_expression,
)
from protean.upgrade_rewrite.field_values import FieldValue, Other, Reading
from protean.upgrade_rewrite.findings import display_path
from protean.upgrade_rewrite.indexes import indexed
from protean.upgrade_rewrite.project import Project
from protean.upgrade_rewrite.scope import class_bindings, dotted
from protean.upgrade_rewrite.source import SourceFile
from protean.utils.inflection import underscore

# Returns why the field pass cannot write one association, or ``None``.
Check = Callable[["Links", ModuleContext, FieldCall], str | None]

# The old fields that store no attribute of their own, or whose call does not show that they do.
_NOT_ONE_ATTRIBUTE = {*ASSOCIATIONS, "Custom", "ValueObject", "ValueObjectFromEntity"}

# Names that the pass can write into a new field statement of any module. A field that
# takes one hides it from the statements that follow.
_WRITTEN_NAMES = {
    "Any",
    "Decimal",
    "UUID",
    "auto",
    "bool",
    "date",
    "datetime",
    "decimal",
    "dict",
    "field",
    "float",
    "int",
    "list",
    "str",
    "timestamp",
    "typing",
    "uuid",
}


# Annotations that name no type of one plain value, in lower case.
_NO_PLAIN_TYPES = {"classvar", "dict", "frozenset", "list", "set", "tuple"}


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


@dataclass(frozen=True, eq=False)
class DeclaredField:
    """A field under one name, and the class whose body declares it."""

    holder: ClassRef
    statement: ast.stmt
    name: str
    value: Reading


@dataclass(eq=False)
class Group:
    """The associations and declarations that change together."""

    associations: list[Association]
    declarations: list[Declaration] = field(default_factory=list)
    # Why a statement stops the rewrite, by statement.
    reasons: dict[ast.stmt, str] = field(default_factory=dict)

    def reason(self, statement: ast.stmt) -> str | None:
        """Return why ``statement`` stays: its own reason, else each member that stops the group."""
        if not self.reasons:
            return None
        if statement in self.reasons:
            return self.reasons[statement]
        blockers = [m for m in self._members() if m.statement in self.reasons]
        places = " and ".join(self._place(blocker) for blocker in blockers)
        # A statement with no old call has no finding of its own.
        unlisted = "".join(
            f" `{blocker.label}`: {self.reasons[blocker.statement].removeprefix('Left unchanged: ')}"
            for blocker in blockers
            if blocker.call is None
        )
        lines = "that line" if len(blockers) == 1 else "those lines"
        return f"Left unchanged: this line changes together with {places}, which the command cannot rewrite. Fix {lines}, then run the command again.{unlisted}"

    @staticmethod
    def _place(member: Association | Declaration) -> str:
        holder = member.parent if isinstance(member, Association) else member.child
        path = display_path(holder.module.source.path)
        return f"`{member.label}` at {path}:{member.statement.lineno}"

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
        # Why a field stays whose new form a later run would take for a link.
        self._held: dict[ast.stmt, str] = {}
        for source in self.classes.sources():
            self._collect(self.classes.module(source))
        for association in self._associations.values():
            self._set_links(association)
        for members in self._connected():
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
        """Return why ``statement`` stays with a parent's field, or ``None``."""
        if statement in self._held:
            return self._held[statement]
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
            return f'Left unchanged: a quoted annotation holds a class name with no path. Write `"{str(quoted).rpartition(".")[2]}"` here, then run the command again.'
        found = self.classes.resolve(module, expression, at)
        if found is None and _import_alias(module, str(quoted)):
            return f"Left unchanged: `{text}` is an import alias, and Protean looks a quoted name up among the class names. Write the name of the class statement here, then run the command again."
        if found is None:
            return f"Left unchanged: the command cannot find one class for `{text}` in the source it reads. Import the class by name from the module that declares it, or give it a name of its own, then run the command again."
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
        name = stored or f"{site.target}_{identifier.attribute}"
        if name == site.target:
            return "Left unchanged: `referenced_as` gives the link the name of the `Reference` itself. Choose another name for the attribute that holds the identifier, then write that field by hand."
        if _refused_field(name) or _hides(name, module, site.cls, site.statement):
            return f"Left unchanged: the new field takes the name `{name}`, which the new form refuses, Protean uses, or another statement can read. Write the field by hand under another name, and move the stored values to its column."
        return LinkField(name, target, identifier)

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
            if self.classes.abstract(child):
                return f"Left unchanged: `{child.name}` is abstract, and each field of `{target.name}` that holds a class extending it adds the parent object. Delete this line, then run the command again."
            if child != holder:
                return f"Left unchanged: `{child.name}` is a child of `{target.name}` and takes this `Reference` from `{holder.name}`. Declare it on `{child.name}`, then run the command again."
            return f"Left unchanged: the command finds no field of `{target.name}` that holds `{child.name}`. When `{target.name}` declares one, change that line so that the command finds `{child.name}`, and run the command again. Otherwise declare the child on `{target.name}` with `list[{child.name}]` or `{child.name} | None`, then delete this line."
        return None

    def taken(self, owner: ClassRef, name: str) -> bool:
        """Return whether ``owner``, or a project class above or below it, binds ``name`` in its body."""
        return any(
            name in names
            for each in self._family(owner)
            for _statement, names in class_bindings(each.cls)
        )

    def same_link(self, owner: ClassRef, site: FieldCall, name: str) -> str | None:
        """Return why another ``Reference`` stops ``site`` from becoming the field ``name``.

        A ``Reference`` that stays in its old form counts, and so does one of a
        project class above or below ``owner``.
        """
        use = f"the new field takes the name `{name}`"
        for each in self._family(owner):
            for call in self.calls(each.module):
                if call.kind != "Reference" or call.owner is not each.cls:
                    continue
                stores = self._stores(each, call, name) if call is not site else False
                if stores is not False:
                    return _reference_clash(each, call, use, settled=stores is True)
        return None

    def _family(self, owner: ClassRef) -> list[ClassRef]:
        above, below = self.classes.ancestors(owner), self.classes.descendants(owner)
        return [owner, *above, *below]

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
        value = self.classes.fields.statement(module, statement)
        if isinstance(value, FieldValue) and value.kind in ASSOCIATIONS:
            return  # An old field behind a name, which adds no link to the child.
        self._add(module, cls, child, statement, None, _new_via(value))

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
        return self._identifier_link(owner)

    def via(self, association: Association) -> str | None:
        """Return the ``via`` that keeps the link of an association, or ``None`` when it needs none."""
        if self._takes_default_link(association):
            return None
        return association.links[association.parent]

    @staticmethod
    def _takes_default_link(association: Association) -> bool:
        """Return whether the new form of an association states no ``via``."""
        if association.call is None:
            return association.via == ""
        link = association.links[association.parent]
        default = f"{underscore(association.parent.name)}_id"
        return link == default and not (association.via and len(association.links) > 1)

    def child_names(self) -> set[str]:
        """Return each name that a parent's field can give its link on a child."""
        found = set()
        for association in self._associations.values():
            for owner, link in association.links.items():
                found.update({link, self._query_name(association, owner)})
        return {name for name in found if name}

    # --- settling a group ---------------------------------------------------

    def _connected(self) -> list[list[Association]]:
        """Group the associations that share a child, or a class it extends, with a parent or a link."""
        associations = list(self._associations.values())
        children = {each.child for each in associations}
        groups: list[tuple[set[tuple[ClassRef, object]], list[Association]]] = []
        for association in associations:
            child = association.child
            related = [child, *children.intersection(self.classes.ancestors(child))]
            keys: set[tuple[ClassRef, object]] = set()
            for owner, link in association.links.items():
                keys.update((each, owner) for each in related)
                if link is not None:
                    keys.update((each, link) for each in related)
            members = [association]
            for group in [g for g in groups if g[0] & keys]:
                groups.remove(group)
                keys |= group[0]
                members = [*group[1], *members]
            groups.append((keys, members))
        return [members for _keys, members in groups]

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
        if group.reasons:
            for association in group.associations:
                self._hold(association)

    def _hold(self, association: Association) -> None:
        """Keep each old field of the child whose new form would declare the link's name.

        A later run reads a plain annotation with that name as the link and deletes
        it, so the field stays in its old form while the parent's field does.
        """
        child = association.child
        for call in self.calls(child.module):
            if call.cls is not child.cls or call.statement in self._declarations:
                continue
            for link in association.links.values():
                if link is not None and self._becomes(child, call, link):
                    self._held[call.statement] = (
                        f"Left unchanged: `{association.label}` can add the link `{link}` to `{child.name}`, and the new form of this line declares a field of that name. Give one of the two another name, then run the command again."
                    )

    def _becomes(self, child: ClassRef, call: FieldCall, name: str) -> bool:
        """Return whether the new form of ``call`` declares the plain field ``name``."""
        if call.kind == "Reference":
            return self._stores(child, call, name) is True
        return call.kind not in ASSOCIATIONS and call.target == name

    def _association_reason(self, group: Group, association: Association) -> str | None:
        if association.call is not None:
            module = association.parent.module
            reason = self._check(self, module, association.call)
            if reason:
                return reason
            reason = self._abstract_reason(association) or self._link_reason(
                association
            )
            if reason:
                return reason
        return self._shared_link_reason(group, association) or self._clash_reason(
            group, association
        )

    def _abstract_reason(self, association: Association) -> str | None:
        """Return why the new form cannot hold the child of an old association."""
        child = association.child
        if not self.classes.abstract(child):
            return None
        return f"Left unchanged: `{child.name}` is abstract, or its options leave that open, and the new form holds only a concrete entity. Name a concrete entity here, then run the command again."

    def _link_reason(self, association: Association) -> str | None:
        """Return why the new form cannot keep the link of an old association."""
        if association.via is None:
            return _unsettled_option("via")
        if not association.via:
            reason = self._derived_link_reason(association)
            if reason:
                return reason
        via = association.via or self.via(association)
        if via is None:
            return None
        objects = {underscore(owner.name) for owner in association.links}
        if not via.isidentifier() or "__" in via or via in objects or _reserved(via):
            return f"Left unchanged: the new form refuses `{via}` as `via`. It takes a name with no `__` that differs from the parent object's name and from each name that Protean gives an entity. Rename the link and its stored column, then write the new field statement by hand."
        return None

    def _derived_link_reason(self, association: Association) -> str | None:
        """Return why the identifiers of the parent and its subclasses give no single link."""
        parent = association.parent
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

    def _shared_link_reason(self, group: Group, association: Association) -> str | None:
        """Return why two fields of one parent cannot read one link."""
        for other in [*group.associations, *self._unlisted(association)]:
            if other is association or other.child != association.child:
                continue
            for owner, link in association.links.items():
                if link is not None and other.links.get(owner, "") in {link, None}:
                    return f"Left unchanged: `{association.label}` and `{other.label}` read or can read the same link `{link}`, which the new form refuses. Give one of them its own `via`, and move its stored links to that column."
        return None

    def _unlisted(self, association: Association) -> list[Association]:
        """Return each field of the parent that can hold the same child and that the pass does not rewrite.

        Such a field stands in an ``if`` block, takes its value from another name,
        or names a class that the command cannot find.
        """
        return [
            self._old_field(owner, association.child, statement, value)
            for owner in self._family(association.parent)
            for statement, value in self._unlisted_fields(owner)
            if self._may_name(value, statement, association.child)
        ]

    def _unlisted_fields(self, owner: ClassRef) -> list[tuple[ast.stmt, FieldValue]]:
        """Return each ``HasMany`` or ``HasOne`` of the class body that is no listed association."""
        fields = self.classes.fields
        values = [
            (statement, fields.statement(owner.module, statement))
            for statement, _names in class_bindings(owner.cls)
            if statement not in self._associations
        ]
        return [
            (statement, value)
            for statement, value in values
            if isinstance(value, FieldValue) and value.kind in ASSOCIATIONS
        ]

    def _old_field(
        self, owner: ClassRef, child: ClassRef, statement: ast.stmt, value: FieldValue
    ) -> Association:
        """Return the association that an unlisted field declares, with its links."""
        arguments = bound_arguments(value.kind, value.call)
        via = literal_name(arguments.get("via")) if arguments is not None else None
        call = FieldCall(value.kind, value.call, statement, None, None, None)
        association = Association(owner, child, statement, call, via)
        self._set_links(association)
        return association

    def _may_name(self, value: FieldValue, at: ast.stmt, child: ClassRef) -> bool:
        """Return whether the class that a field call names can be ``child``."""
        expression = element_expression(value.kind, value.call)
        if expression is None:
            return True
        parents = value.module.source.parents
        named = self.classes.resolve(
            value.module, expression, at if at in parents else value.call
        )
        if named is not None:
            return named == child
        if isinstance(expression, ast.Constant):
            return str(expression.value).rpartition(".")[2] == child.name
        parts = dotted(expression)
        scope = value.module.scope
        return not parts or bool(
            parts[-1] == child.name
            or scope.is_local(parts[0], value.call)
            or scope.bindings(parts[0], value.call)
        )

    def _clash_reason(self, group: Group, association: Association) -> str | None:
        """Return why a name of the child stops the link or the parent object."""
        child = association.child
        deleted = {d.statement for d in group.declarations}
        identifier = self.classes.identifier(child)
        for owner, link in association.links.items():
            query = self._query_name(association, owner)
            names = _new_names(owner, link, query)
            if identifier is not None and identifier.name in names:
                return _clash(child, identifier.name, names)
            if _reserved(underscore(owner.name)):
                return f"Left unchanged: the new form adds the parent object `{underscore(owner.name)}` to the child, and Protean already gives each entity that name. Rename `{owner.name}`, then write both classes by hand."
            for each in [child, *self.classes.ancestors(child)]:
                reason = self._name_clash(each, owner, names, deleted)
                if reason is None and query is None:
                    reason = self._possible_query_clash(each, owner, link, deleted)
                if reason:
                    return reason
        return None

    def _possible_query_clash(
        self,
        ref: ClassRef,
        owner: ClassRef,
        link: str | None,
        deleted: set[ast.stmt],
    ) -> str | None:
        """Return why a name of ``ref`` can be the query name of a link whose identifier is unsettled.

        The name of a field declared directly in the class body does not count.
        """
        prefix = f"{underscore(owner.name)}_"
        fields = {declared.name for declared in self._own_fields(ref)}
        found = [
            name
            for name in _kept_names(ref, deleted) - fields
            if name != link and name.startswith(prefix)
        ]
        if not found:
            return None
        return f"Left unchanged: a query names the new link `{prefix}<identifier>`, the source does not settle the identifier of `{owner.name}`, and `{ref.name}` already has `{min(found)}`. Rename `{ref.name}.{min(found)}`, then run the command again."

    def _name_clash(
        self,
        ref: ClassRef,
        owner: ClassRef,
        names: dict[str, str],
        deleted: set[ast.stmt],
    ) -> str | None:
        """Return why the body of ``ref`` stops a parent's field from taking ``names``."""
        if self._stray_reference(ref, owner, deleted):
            return f"Left unchanged: `{ref.name}` declares a `Reference` to `{owner.name}` that the command cannot delete. Delete it by hand, then run the command again."
        bound = _kept_names(ref, deleted) & names.keys()
        if bound:
            return _clash(ref, min(bound), names)
        for call in self.calls(ref.module):
            if (
                call.kind != "Reference"
                or call.owner is not ref.cls
                or call.statement in deleted
            ):
                continue
            for name, use in sorted(names.items()):
                stores = self._stores(ref, call, name)
                if stores is not False:
                    return _reference_clash(ref, call, use, settled=stores is True)
        return None

    def _stores(self, ref: ClassRef, call: FieldCall, name: str) -> bool | None:
        """Return whether a ``Reference`` of ``ref`` stores its link under ``name``, or ``None`` when it may."""
        arguments = bound_arguments(call.kind, call.call)
        stored = (
            literal_name(arguments.get("referenced_as"))
            if arguments is not None
            else None
        )
        field_name = declared_name(call.statement)
        if stored is None or (not stored and field_name is None):
            return None
        if stored:
            return stored == name
        expression = element_expression(call.kind, call.call)
        target = (
            self.classes.resolve(ref.module, expression, call.statement)
            if expression is not None
            else None
        )
        identifier = self.classes.identifier(target) if target is not None else None
        if identifier is None:
            return None if name.startswith(f"{field_name}_") else False
        return name == f"{field_name}_{identifier.attribute}"

    def _query_name(self, association: Association, owner: ClassRef) -> str | None:
        """Return the name that a query gives to the link of ``owner`` in the new form.

        That is the link's own name when the field states no ``via``, when
        another listed field of ``owner`` holds the same child, or when
        ``_child_has`` finds ``<parent>_<identifier>`` on the child. It is
        ``<parent>_<identifier>`` otherwise. The name is ``None`` when the source
        does not settle it.
        """
        if self._takes_default_link(association) or self._shares_child(
            association, owner
        ):
            return association.links[owner]
        default = self._identifier_link(owner)
        if default is not None and self._child_has(association, owner, default):
            return association.links[owner]
        return default

    def _child_has(self, association: Association, owner: ClassRef, name: str) -> bool:
        """Return whether the child has a field, or stores an attribute, named ``name``.

        These declarations do not count, because the new form replaces them: a
        ``Reference`` to ``owner``, and a link that a base class declares. A class
        does not inherit the link that Protean adds to its base class. A
        declaration that the source does not settle, such as one in an ``if``
        block, does not count either.
        """
        child = association.child
        if name in self._link_names(child, association):
            return True
        return any(
            name in self._names_taken(declared) or self._stores_link(declared, name)
            for declared in self._fields(child)
            if declared.statement
            not in {call.statement for call in self._references(declared.holder, owner)}
            and (
                declared.holder == child
                or name not in self._link_names(declared.holder, association)
            )
        )

    def _stores_link(self, declared: DeclaredField, name: str) -> bool:
        """Return whether ``declared`` is a ``Reference`` that is sure to store its link under ``name``."""
        return any(
            self._stores(declared.holder, call, name) is True
            for call in self.calls(declared.holder.module)
            if call.kind == "Reference" and call.statement is declared.statement
        )

    def _link_names(self, ref: ClassRef, but: Association) -> set[str]:
        """Return the link names that every listed field except ``but`` gives to ``ref``."""
        return {
            link
            for other in self._associations.values()
            if other is not but and other.child == ref
            for link in other.links.values()
            if link is not None
        }

    def _names_taken(self, declared: DeclaredField) -> set[str]:
        """Return the name of a field, and each other name that it is sure to store under."""
        target = self._value_object(declared)
        if target is not None:
            return {declared.name, *self._embedded_names(declared.name, target)}
        value = declared.value
        if not isinstance(value, FieldValue) or value.kind in _NOT_ONE_ATTRIBUTE:
            return {declared.name}
        return {declared.name, _stored_as(value) or declared.name}

    def _fields(self, ref: ClassRef) -> Iterator[DeclaredField]:
        """Yield each field that ``ref`` has, as the nearest class that binds its name declares it."""
        seen: set[str] = set()
        for holder in [ref, *self.classes.ancestors(ref)]:
            for declared in self._own_fields(holder):
                if declared.name not in seen:
                    yield declared
            seen |= _kept_names(holder, set())

    def _own_fields(self, ref: ClassRef) -> Iterator[DeclaredField]:
        """Yield each field that the body of ``ref`` declares, by the last statement that binds its name.

        A statement in a nested block, such as an ``if``, may not run and is left out.
        """
        last = {
            name: statement
            for statement, names in class_bindings(ref.cls)
            for name in names
        }
        for name, statement in last.items():
            annotation = (
                statement.annotation if isinstance(statement, ast.AnnAssign) else None
            )
            if statement not in ref.cls.body or (
                annotation is not None and is_class_variable(annotation)
            ):
                continue
            value = self.classes.fields.statement(ref.module, statement)
            if annotation is not None or isinstance(value, FieldValue):
                yield DeclaredField(ref, statement, name, value)

    def _embedded_names(self, name: str, target: ClassRef) -> set[str]:
        """Return each attribute that a field ``name`` of the value object ``target`` stores.

        A ``referenced_as`` that the source does not settle gives none.
        """
        stored = {
            inner.name: "" if self._shares_type(inner) else _stored_as(inner.value)
            for inner in self._fields(target)
        }
        return {
            own or f"{name}_{inner}" for inner, own in stored.items() if own is not None
        }

    def _shares_type(self, declared: DeclaredField) -> bool:
        """Return whether only a ``type`` statement, which can state no ``referenced_as``, declares a field's options."""
        statement = declared.statement
        if not isinstance(statement, ast.AnnAssign) or not isinstance(
            statement.value, ast.Constant | None
        ):
            return False
        named = plain_annotation(statement.annotation)
        if named is None:
            return False
        fields = self.classes.fields
        bindings = fields.bindings(declared.holder.module, named, statement)
        return bool(bindings) and all(
            isinstance(binding.node, ast.TypeAlias) for binding in bindings
        )

    def _value_object(self, declared: DeclaredField) -> ClassRef | None:
        """Return the value object class that a field embeds, or ``None``."""
        statement, value = declared.statement, declared.value
        module = declared.holder.module
        at: ast.AST = statement
        named: ast.expr | None = None
        if isinstance(value, FieldValue) and value.kind == "ValueObject":
            named = element_expression(value.kind, value.call)
            at = statement if value.module.source is module.source else value.call
            module = value.module
        elif isinstance(statement, ast.AnnAssign):
            named = plain_annotation(statement.annotation)
        target = self.classes.resolve(module, named, at) if named is not None else None
        if target is None or self.classes.kind(target) != "ValueObject":
            return None
        return target

    def _identifier_link(self, owner: ClassRef) -> str | None:
        """Return ``<parent>_<identifier>``, or ``None`` when the source does not settle the identifier."""
        identifier = self.classes.identifier(owner)
        if identifier is None:
            return None
        return f"{underscore(owner.name)}_{identifier.attribute}"

    def _shares_child(self, association: Association, owner: ClassRef) -> bool:
        """Return whether another listed field of ``owner`` holds the child of ``association``."""
        return any(
            other is not association
            and other.child == association.child
            and owner in other.links
            for other in self._associations.values()
        )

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
                declared_name(statement) == link
                and self._is_link_field(child.module, statement, call)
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
        reader = _reader(group, declaration)
        if reader is not None:
            return f"Left unchanged: line {reader.lineno} of the class body reads `{declaration.name}`, which the rewrite deletes. Change that line, then run the command again."
        call = declaration.call
        if call is None:
            return self._plain_reason(declaration) or self._index_reason(declaration)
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
        return _stored_name_reason(
            declaration, arguments.get("referenced_as")
        ) or self._index_reason(declaration)

    def _is_link_field(
        self, module: ModuleContext, statement: ast.stmt, call: FieldCall | None
    ) -> bool:
        """Return whether ``statement`` declares a field of one plain value, which can hold a link."""
        if call is not None:
            if call.kind != "Custom" or call.cls is None:
                return call.kind in SCALARS | IDENTITY_FIELDS
            # A type that the source does not settle can hold more than an identifier.
            type_ = element_expression(call.kind, call.call)
            return named_identity(module, type_, call.cls) is not None
        if not isinstance(statement, ast.AnnAssign):
            return False
        named = plain_annotation(statement.annotation)
        return (
            named is not None and self.classes.resolve(module, named, statement) is None
        )

    def _index_reason(self, declaration: Declaration) -> str | None:
        """Return why an index of the child stops the rewrite from deleting its link field."""
        name, owner = declaration.name, declaration.owner
        query = self._query_name(declaration.association, owner)
        if name == query:
            extending = self._indexed_below(declaration)
            if extending is None:
                return None
            query = self._query_names_on(extending, owner)[0]
        elif indexed(self.classes, declaration.child, name, keys_only=False) is False:
            return None
        new = query or f"{underscore(owner.name)}_<identifier>"
        return f"Left unchanged: an index names `{name}` or the pass cannot read `indexes`, and an index names the new link `{new}`. Name `{new}` in the index, then run the command again."

    def _indexed_below(self, declaration: Declaration) -> ClassRef | None:
        """Return a class that extends the child, when its index names a link that it does not get.

        Its link to the same parent can have another name than the child's link.
        """
        name, owner = declaration.name, declaration.owner
        for each in self.classes.descendants(declaration.child):
            if (
                name not in self._query_names_on(each, owner)
                and indexed(self.classes, each, name, keys_only=False) is not False
            ):
                return each
        return None

    def _query_names_on(self, child: ClassRef, owner: ClassRef) -> list[str | None]:
        """Return the query name of each link to ``owner`` that ``child`` gets.

        A child that no listed field of ``owner`` holds gets ``<parent>_<identifier>``.
        """
        names = [
            self._query_name(association, owner)
            for association in self._associations.values()
            if association.child == child and owner in association.links
        ]
        return names or [self._identifier_link(owner)]

    @staticmethod
    def _plain_reason(declaration: Declaration) -> str | None:
        value = field_value(declaration.statement)
        if isinstance(value, ast.Call) and any(
            keyword.arg is None
            or (keyword.arg == "identifier" and not is_false(keyword.value))
            for keyword in value.keywords
        ):
            return _identifies(declaration)
        if not isinstance(value, ast.Call):
            return None
        stored = {k.arg: k.value for k in value.keywords}.get("referenced_as")
        return _stored_name_reason(declaration, stored)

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


def plain_annotation(annotation: ast.expr) -> ast.expr | None:
    """Return the one type that an annotation such as ``str | None`` allows, or ``None`` for another shape."""
    inner: ast.expr | None
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        inner = quoted_expression(annotation.value)
    elif isinstance(annotation, ast.BinOp):
        inner = _besides_none(annotation)
    elif isinstance(annotation, ast.Subscript):
        inner = _wrapped_type(annotation)
    else:
        parts = dotted(annotation)
        return (
            annotation if parts and parts[-1].lower() not in _NO_PLAIN_TYPES else None
        )
    return plain_annotation(inner) if inner is not None else None


def _besides_none(union: ast.BinOp) -> ast.expr | None:
    """Return ``X`` for ``X | None``."""
    if not isinstance(union.op, ast.BitOr):
        return None
    sides = [s for s in (union.left, union.right) if not is_false(s)]
    return sides[0] if len(sides) == 1 else None


def _wrapped_type(annotation: ast.Subscript) -> ast.expr | None:
    """Return ``X`` for ``Optional[X]`` and for ``Annotated[X, ...]``."""
    holder, inner = dotted(annotation.value)[-1:], annotation.slice
    if holder == ["Annotated"] and isinstance(inner, ast.Tuple) and inner.elts:
        return inner.elts[0]
    return inner if holder == ["Optional"] else None


def _reader(group: Group, declaration: Declaration) -> ast.Name | None:
    """Return a node of the class body that reads the name of ``declaration`` and stays."""
    deleted = {each.statement for each in group.declarations}
    kept = [s for s in declaration.child.cls.body if s not in deleted]
    return read_of(declaration.name, kept)


def read_of(name: str, statements: list[ast.stmt]) -> ast.Name | None:
    """Return a node of ``statements`` that reads ``name`` outside a function body."""
    waiting: list[ast.AST] = [*statements]
    while waiting:
        node = waiting.pop()
        if (
            isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Load)
            and node.id == name
        ):
            return node
        # The body of a function runs after the class exists, and reads other scopes.
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            waiting.extend([*node.decorator_list, *node.type_params, node.args])
            if node.returns is not None:
                waiting.append(node.returns)
        elif isinstance(node, ast.Lambda):
            waiting.append(node.args)
        else:
            waiting.extend(ast.iter_child_nodes(node))
    return None


def _import_alias(module: ModuleContext, name: str) -> bool:
    """Return whether an import of ``module`` binds a class to ``name`` with ``as``."""
    imported = module.scope.imported.get(name)
    return imported is not None and imported[2] != name


def _reserved(name: str) -> bool:
    """Return whether Protean or Pydantic gives each entity an attribute called ``name``."""
    return hasattr(BaseEntity, name)


def _refused_field(name: str) -> bool:
    """Return whether a plain field cannot take ``name``."""
    return (
        not name.isidentifier()
        or iskeyword(name)
        or name.startswith("_")
        or name == "id"
        or name in _WRITTEN_NAMES
        or _reserved(name)
    )


def _hides(
    name: str, module: ModuleContext, cls: ast.ClassDef, statement: ast.stmt
) -> bool:
    """Return whether a field ``name`` in place of ``statement`` can hide a name the class reads."""
    if name in module.scope.imported or name in module.scope.modules:
        return True
    return read_of(name, [s for s in cls.body if s is not statement]) is not None


def _kept_names(ref: ClassRef, deleted: set[ast.stmt]) -> set[str]:
    """Return the names that the body of ``ref`` binds outside the ``deleted`` statements."""
    return {
        name
        for statement, bound in class_bindings(ref.cls)
        if statement not in deleted
        for name in bound
    }


def _new_via(value: Reading) -> str | None:
    """Return the literal ``via`` of a field in the new form, ``""`` for none and ``None`` when unsettled."""
    if not isinstance(value, FieldValue):
        return "" if value is Other.NO_FIELD else None
    arguments = {keyword.arg: keyword.value for keyword in value.call.keywords}
    return None if None in arguments else literal_name(arguments.get("via"))


def _child_annotation(annotation: ast.expr) -> ast.expr | None:
    """Return the class that an annotation of a child field names, such as ``list[X]`` or ``X | None``."""
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        return _quoted_annotation(annotation.value)
    if isinstance(annotation, ast.BinOp):
        named = _besides_none(annotation)
        return _quoted_or_named(named) if named is not None else None
    if isinstance(annotation, ast.Subscript):
        holder = dotted(annotation.value)[-1:]
        holds = holder in (["list"], ["List"], ["Optional"])
        return _quoted_or_named(annotation.slice) if holds else None
    return _quoted_or_named(annotation)


def _quoted_annotation(text: str) -> ast.expr | None:
    """Return the class that a quoted annotation names, as a quoted name."""
    parsed = quoted_expression(text)
    if parsed is None:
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


def _stored_as(value: Reading) -> str | None:
    """Return the literal ``referenced_as`` of a field, ``""`` for none and ``None`` when unsettled."""
    if not isinstance(value, FieldValue):
        return "" if value is Other.NO_FIELD else None
    options = {keyword.arg: keyword.value for keyword in value.call.keywords}
    return None if None in options else literal_name(options.get("referenced_as"))


def _stored_name_reason(
    declaration: Declaration, referenced_as: ast.expr | None
) -> str | None:
    """Return why a link field stores its value under a name that the new link does not take."""
    stored = literal_name(referenced_as)
    if stored is None:
        return _unsettled_option("referenced_as")
    if stored in {"", declaration.name}:
        return None
    parent = declaration.association
    return f"Left unchanged: `{declaration.label}` stores the link under `{stored}`, and the link that `{parent.label}` adds would be stored under `{declaration.name}`. Write the new form of `{parent.label}` by hand with `via={json.dumps(stored)}`, and delete this line."


def _identifies(declaration: Declaration) -> str:
    return f"Left unchanged: `{declaration.label}` is the identifier of `{declaration.child.name}`, and the parent's field would replace it. Give `{declaration.child.name}` another identifier, or write both classes by hand."


def _new_names(owner: ClassRef, link: str | None, query: str | None) -> dict[str, str]:
    """Return each name that a field of ``owner`` takes on its child, with what takes it."""
    parent = underscore(owner.name)
    names = {} if query is None else {query: f"a query names the new link `{query}`"}
    added = [parent] if link is None else [parent, link]
    return names | {name: f"the new form adds `{name}` to the child" for name in added}


def _clash(owner: ClassRef, name: str, names: dict[str, str]) -> str:
    return f"Left unchanged: {names[name]}, and `{owner.name}` already has that name. Rename `{owner.name}.{name}`, then run the command again."


def _reference_clash(ref: ClassRef, call: FieldCall, use: str, *, settled: bool) -> str:
    label = f"{ref.name}.{declared_name(call.statement) or '?'}"
    if settled:
        return f"Left unchanged: {use}, and the `Reference` `{label}` stores its link under that name. Give one of the two links another name, move its stored values to that column, then run the command again."
    return f"Left unchanged: {use}, and the source does not settle whether the `Reference` `{label}` stores its link under that name. Give that `Reference` a string literal in `referenced_as`, then run the command again."


def _unsettled_identifier(owner: ClassRef) -> str:
    return f"Left unchanged: the source does not settle the identifier of `{owner.name}`, so the stored link name is unknown. Write the new field statement by hand, and keep the name of the stored column."


def _unsettled_option(name: str) -> str:
    return f"Left unchanged: `{name}` is not a string literal, so the stored link name is unknown. Write the name as a string, then run the command again."
