"""Give a child entity its link to the parent, and the parent object, in mypy.

A parent holds its children in a field such as ``items: list[OrderItem]``. Each
``OrderItem`` then has an ``order_id`` and an ``order`` at runtime.
"""

from collections.abc import Callable, Iterable

from inflection import underscore
from mypy.nodes import (
    MDEF,
    AssignmentStmt,
    Decorator,
    FuncDef,
    MypyFile,
    NameExpr,
    OverloadedFuncDef,
    RefExpr,
    StrExpr,
    SymbolTableNode,
    TypeInfo,
    Var,
)
from mypy.plugin import SemanticAnalyzerPluginInterface
from mypy.semanal_shared import has_placeholder
from mypy.server.trigger import make_trigger, make_wildcard_trigger
from mypy.types import (
    AnyType,
    Instance,
    LiteralType,
    NoneType,
    Type,
    TypeOfAny,
    get_proper_type,
)

from protean.ext._mypy_fields import (
    DeclaredField,
    body_statements,
    field_call,
    is_abstract,
    metadata,
)
from protean.ext._mypy_nominal import plain_type, union_items

_AGGREGATE = "protean.core.aggregate.Aggregate"
_ENTITY = "protean.core.entity.Entity"

_CHILDREN_KEY = "children"
_IDENTIFIER_KEY = "identifier"
# The attributes that each parent gave a child, by the parent's full name.
_LINKS_KEY = "links"

# Stands for a ``via`` whose value mypy does not know. The child then gets no link.
_UNKNOWN_VIA = ""

# A symbol of a parent whose type names the facts that its children's links come
# from. mypy's daemon compares the symbols of a class and never its metadata, so this
# symbol makes it read each child again. No code can write a name with a space.
_LINK_FACTS = "link facts"


def record_children(
    info: TypeInfo, fields: Iterable[DeclaredField]
) -> dict[str, TypeInfo]:
    """Record each child class that *fields* hold, with the name ``via`` gives its link.

    Returns the child classes by full name.
    """
    children = {}
    facts = metadata(info)[_CHILDREN_KEY] = []
    for declared in fields:
        child = _child_class(declared.annotation)
        if child is not None:
            facts.append([declared.name, child.fullname, _via(declared)])
            children[child.fullname] = child
    _publish_link_facts(info)
    return children


def _publish_link_facts(info: TypeInfo) -> None:
    if not is_child_kind(info) and not info.has_base(_AGGREGATE):
        return
    facts = repr([identifier_name(info), is_abstract(info), _children(info)])
    _put_attribute(info, _LINK_FACTS, LiteralType(facts, _object_type(info)))


def remove_links(child: TypeInfo) -> None:
    """Drop each attribute that a parent gave *child* in an earlier pass."""
    for names in metadata(child).get(_LINKS_KEY, {}).values():
        _drop(child, names)


def _drop(child: TypeInfo, names: list[str]) -> None:
    for name in names:
        symbol = child.names.get(name)
        if symbol is not None and symbol.plugin_generated:
            del child.names[name]


def record_identifier(info: TypeInfo, name: str) -> None:
    metadata(info)[_IDENTIFIER_KEY] = name


def identifier_name(info: TypeInfo) -> str | None:
    """Return the field that the class or an ancestor declares as its identifier."""
    return next(
        (name for entry in info.mro if (name := metadata(entry).get(_IDENTIFIER_KEY))),
        None,
    )


def link_children(
    api: SemanticAnalyzerPluginInterface,
    parent: TypeInfo,
    find_class: Callable[[str], TypeInfo | None],
    parent_modules: Callable[[str], list[str]],
) -> None:
    """Add to each child of *parent* its links.

    ``parent_modules`` returns the modules that mypy reads before it finishes a
    child's module. A child gets no link to a parent outside them, because a run
    that finds the child in mypy's cache would give another result.
    """
    for child_name, vias in _children(parent).items():
        child = find_class(child_name)
        if child is not None and parent.module_name in parent_modules(
            child.module_name
        ):
            _add_links(api, parent, child, vias)


def link_to_parents(
    api: SemanticAnalyzerPluginInterface,
    child: TypeInfo,
    parent_modules: Iterable[MypyFile],
) -> None:
    """Add to *child* the links to each parent that *parent_modules* declare.

    The daemon can read a child again and leave the parent's module as it is.
    """
    for tree in parent_modules:
        for symbol in list(tree.names.values()):
            parent = symbol.node
            if not isinstance(parent, TypeInfo) or parent.module_name != tree.fullname:
                continue
            vias = _children(parent).get(child.fullname)
            if vias:
                _add_links(api, parent, child, vias)


def is_child_kind(info: TypeInfo) -> bool:
    return info.has_base(_ENTITY) and not info.has_base(_AGGREGATE)


def _children(parent: TypeInfo) -> dict[str, list[str | None]]:
    """Return the ``via`` of each field that holds a child, by the child's full name.

    Includes the fields that a concrete parent inherits. An abstract class has none.
    """
    children: dict[str, list[str | None]] = {}
    if is_abstract(parent):
        return children
    for position, entry in enumerate(parent.mro):
        for name, child_name, via in metadata(entry).get(_CHILDREN_KEY, []):
            if not any(_redeclares(nearer, name) for nearer in parent.mro[:position]):
                children.setdefault(child_name, []).append(via)
    return children


def _redeclares(info: TypeInfo, name: str) -> bool:
    # ``names`` lacks a field whose annotation mypy has not resolved yet, and a class
    # from mypy's cache has no body.
    return name in info.names or _body_declares(info, name)


def _child_class(annotation: Type) -> TypeInfo | None:
    """Return the entity in ``list[Child]`` or ``Child``, each with or without ``| None``."""
    items = [
        item
        for item in union_items(plain_type(annotation))
        if not isinstance(item, NoneType)
    ]
    if len(items) != 1 or not isinstance(items[0], Instance):
        return None
    held = items[0]
    if held.type.fullname == "builtins.list":
        item = get_proper_type(held.args[0])
        if not isinstance(item, Instance):
            return None
        held = item
    return held.type if is_child_kind(held.type) else None


def _via(declared: DeclaredField) -> str | None:
    """Return the link name that ``via`` gives, or ``None`` for the default name.

    Returns ``_UNKNOWN_VIA`` when mypy does not know the value.
    """
    call = field_call(declared)
    if call is None or "via" not in call.arg_names:
        return None
    value = call.args[call.arg_names.index("via")]
    if isinstance(value, StrExpr):
        return value.value or None
    if isinstance(value, RefExpr):
        if value.fullname == "builtins.None":
            return None
        if isinstance(value.node, Var) and isinstance(value.node.final_value, str):
            return value.node.final_value or None
    return _UNKNOWN_VIA


def _add_links(
    api: SemanticAnalyzerPluginInterface,
    parent: TypeInfo,
    child: TypeInfo,
    vias: Iterable[str | None],
) -> None:
    parent_name = underscore(parent.name.partition("@")[0])
    any_type = AnyType(TypeOfAny.special_form)
    parent_type = Instance(parent, [any_type] * len(parent.defn.type_vars))
    links = metadata(child).setdefault(_LINKS_KEY, {})
    _drop(child, links.get(parent.fullname, []))
    link_types: dict[str, Type] = {parent_name: parent_type}
    for via in vias:
        if via != _UNKNOWN_VIA:
            link_types[via or f"{parent_name}_id"] = _identifier_type(parent)
    links[parent.fullname] = [
        name for name, typ in link_types.items() if _add_attribute(child, name, typ)
    ]
    for changed in (make_trigger, make_wildcard_trigger):
        trigger = changed(parent.fullname)
        api.add_plugin_dependency(trigger, child.module_name)
        for name in link_types:
            # The code that reads the link, in any module.
            api.add_plugin_dependency(trigger, make_trigger(f"{child.fullname}.{name}"))


def _identifier_type(parent: TypeInfo) -> Type:
    symbol = parent.get(identifier_name(parent) or "id")
    if (
        symbol is None
        or not isinstance(symbol.node, Var)
        or symbol.node.type is None
        or has_placeholder(symbol.node.type)
    ):
        return AnyType(TypeOfAny.special_form)
    return symbol.node.type


def _add_attribute(child: TypeInfo, name: str, typ: Type) -> bool:
    """Give *child* an attribute, unless the author declares the name."""
    existing = child.get(name)
    if (existing and not existing.plugin_generated) or _body_declares(child, name):
        return False
    _put_attribute(child, name, typ)
    return True


def _put_attribute(info: TypeInfo, name: str, typ: Type) -> None:
    var = Var(name, typ)
    var.info = info
    var._fullname = f"{info.fullname}.{name}"
    info.names[name] = SymbolTableNode(MDEF, var, plugin_generated=True)


def _object_type(info: TypeInfo) -> Instance:
    return Instance(info.mro[-1], [])


def _body_declares(info: TypeInfo, name: str) -> bool:
    """Tell whether the class body declares *name*. mypy may not have analysed the body yet."""
    return any(
        isinstance(target, NameExpr) and target.name == name
        for _, stmt in body_statements(info.defn.defs)
        if isinstance(stmt, AssignmentStmt)
        for target in stmt.lvalues
    ) or any(
        isinstance(stmt, (FuncDef, Decorator, OverloadedFuncDef)) and stmt.name == name
        for stmt in info.defn.defs.body
    )
