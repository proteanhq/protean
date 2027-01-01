"""Give a child entity its link to the parent, and the parent object, in mypy.

A parent holds its children in a field such as ``items: list[OrderItem]``. Each
``OrderItem`` then has an ``order_id`` and an ``order`` at runtime.
"""

from collections.abc import Callable, Iterable, Iterator

from inflection import underscore
from mypy.nodes import (
    MDEF,
    AssignmentStmt,
    Decorator,
    FuncDef,
    MypyFile,
    NameExpr,
    OverloadedFuncDef,
    StrExpr,
    SymbolTableNode,
    TypeInfo,
    Var,
)
from mypy.plugin import SemanticAnalyzerPluginInterface
from mypy.semanal_shared import has_placeholder
from mypy.server.trigger import make_wildcard_trigger
from mypy.types import AnyType, Instance, NoneType, Type, TypeOfAny, get_proper_type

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
            facts.append([child.fullname, _via(declared)])
            children[child.fullname] = child
    return children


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
    """Add the link to each child of *parent*.

    ``parent_modules`` returns the modules that mypy reads before it finishes a
    child's module. A child gets no link to a parent outside them, because a run
    that finds the child in mypy's cache would give another result.
    """
    for child_name, via in _children(parent):
        child = find_class(child_name)
        if child is not None and parent.module_name in parent_modules(
            child.module_name
        ):
            _add_link(api, parent, child, via)


def link_to_parents(
    api: SemanticAnalyzerPluginInterface,
    child: TypeInfo,
    parent_modules: Iterable[MypyFile],
) -> None:
    """Add to *child* the link to each parent that *parent_modules* declare.

    The daemon can read a child again and leave the parent's module as it is.
    """
    for tree in parent_modules:
        for symbol in list(tree.names.values()):
            parent = symbol.node
            if not isinstance(parent, TypeInfo) or parent.module_name != tree.fullname:
                continue
            for child_name, via in _children(parent):
                if child_name == child.fullname:
                    _add_link(api, parent, child, via)


def is_child_kind(info: TypeInfo) -> bool:
    return info.has_base(_ENTITY) and not info.has_base(_AGGREGATE)


def _children(parent: TypeInfo) -> Iterator[tuple[str, str | None]]:
    """Yield each child class of a concrete parent, including those of its base classes."""
    if is_abstract(parent):
        return
    for entry in parent.mro:
        yield from metadata(entry).get(_CHILDREN_KEY, [])


def _child_class(annotation: Type) -> TypeInfo | None:
    """Return the entity in ``list[Child]``, ``Child`` or ``Child | None``."""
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
    call = field_call(declared)
    if call is not None and "via" in call.arg_names:
        value = call.args[call.arg_names.index("via")]
        if isinstance(value, StrExpr):
            return value.value
    return None


def _add_link(
    api: SemanticAnalyzerPluginInterface,
    parent: TypeInfo,
    child: TypeInfo,
    via: str | None,
) -> None:
    parent_name = underscore(parent.name.partition("@")[0])
    any_type = AnyType(TypeOfAny.special_form)
    parent_type = Instance(parent, [any_type] * len(parent.defn.type_vars))
    _add_attribute(child, via or f"{parent_name}_id", _identifier_type(parent))
    _add_attribute(child, parent_name, parent_type)
    api.add_plugin_dependency(make_wildcard_trigger(parent.fullname), child.module_name)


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


def _add_attribute(child: TypeInfo, name: str, typ: Type) -> None:
    """Give *child* an attribute, unless the author declares the name."""
    existing = child.get(name)
    if (existing and not existing.plugin_generated) or _body_declares(child, name):
        return
    var = Var(name, typ)
    var.info = child
    var._fullname = f"{child.fullname}.{name}"
    child.names[name] = SymbolTableNode(MDEF, var, plugin_generated=True)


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
