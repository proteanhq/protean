"""Give each shared type of a project a type of its own in mypy.

A shared type is a ``type`` statement that names a class, such as
``type CustomerId = str``. mypy replaces the name with ``str`` wherever it stands,
so a ``CustomerId`` passes for an ``OrderId``. The plugin gives the name a subclass
of ``str`` in its place.
"""

from collections.abc import Callable
from pathlib import Path
from typing import override

from mypy.nodes import (
    GDEF,
    Block,
    ClassDef,
    MypyFile,
    SymbolTable,
    SymbolTableNode,
    TypeAlias,
    TypeInfo,
)
from mypy.plugin import AnalyzeTypeContext
from mypy.subtypes import is_subtype
from mypy.type_visitor import TypeTranslator
from mypy.typeanal import TypeAnalyser
from mypy.types import (
    Instance,
    ProperType,
    Type,
    TypeAliasType,
    UnionType,
    get_proper_type,
)

# Ends the full name of each class the plugin makes for a shared type. mypy finds a
# class in its cache by full name, and the ``type`` statement already holds the name
# without the space. ``reveal_type`` prints the full name. Error messages print the
# short name, which has no space.
_NOMINAL_SUFFIX = " "

_LIBRARY_FOLDERS = frozenset({"site-packages", "dist-packages", "typeshed"})


def shared_type_hook(
    modules: dict[str, MypyFile], node: object
) -> Callable[[AnalyzeTypeContext], Type] | None:
    """Return the callback that types an annotation naming *node*, when it is a shared type."""
    if not isinstance(node, TypeAlias) or not _is_shared_type(modules, node):
        return None
    alias = node

    def callback(ctx: AnalyzeTypeContext) -> Type:
        if isinstance(ctx.api, TypeAnalyser):
            # mypy records the use of an alias only when no plugin types it. The
            # daemon reads the record to recheck the code that uses the alias.
            ctx.api.aliases_used.add(alias.fullname)
        info = _nominal_class(modules, alias)
        return Instance(info, [], line=ctx.type.line, column=ctx.type.column)

    return callback


def add_nominal_classes(modules: dict[str, MypyFile], module: str) -> None:
    """Put the class of each shared type that *module* declares in its symbol table.

    mypy caches a module before it reads a module that uses the shared type.
    """
    tree = modules.get(module)
    if tree is None:
        return
    for symbol in list(tree.names.values()):
        node = symbol.node
        if (
            isinstance(node, TypeAlias)
            and node.module == module
            and _is_shared_type(modules, node)
        ):
            _nominal_class(modules, node)


def _is_shared_type(modules: dict[str, MypyFile], alias: TypeAlias) -> bool:
    """Tell whether *alias* is a ``type`` statement of the project that names one class.

    A class counts when a subclass of it can stand in for it. mypy reads every
    member of an enum from the enum itself, and the two values of ``bool`` from
    ``bool``. A protocol, and ``object``, take a value that subclasses neither. An
    alias of a shared type is another name for it.
    """
    if not alias.python_3_12_type_alias or alias.alias_tvars or alias.eager:
        return False
    if alias.module == "protean" or alias.module.startswith("protean."):
        return False
    target = alias.target
    if not isinstance(target, Instance) or target.args or target.last_known_value:
        return False
    base = target.type
    if (
        base.is_enum
        or base.is_protocol
        or base.fullname in ("builtins.object", "builtins.bool")
        or is_shared(target)
        or base.tuple_type is not None
        or base.typeddict_type is not None
        or base.defn.type_vars
    ):
        return False
    tree = modules.get(alias.module)
    return (
        tree is not None
        and alias.fullname == f"{alias.module}.{alias.name}"
        and _LIBRARY_FOLDERS.isdisjoint(Path(tree.path).parts)
    )


def _nominal_class(modules: dict[str, MypyFile], alias: TypeAlias) -> TypeInfo:
    """Return the class of a shared type, and make it when its module has none."""
    target = get_proper_type(alias.target)
    assert isinstance(target, Instance)
    names = modules[alias.module].names
    name = alias.name + _NOMINAL_SUFFIX
    existing = names.get(name)
    if (
        existing is not None
        and isinstance(existing.node, TypeInfo)
        and existing.node.bases == [target]
    ):
        return existing.node
    defn = ClassDef(alias.name, Block([]))
    defn.fullname = alias.fullname + _NOMINAL_SUFFIX
    defn.line = alias.line
    defn.column = alias.column
    info = TypeInfo(SymbolTable(), defn, alias.module)
    defn.info = info
    info.bases = [target]
    info.mro = [info, *target.type.mro]
    info.metaclass_type = info.calculate_metaclass_type()
    names[name] = SymbolTableNode(GDEF, info, plugin_generated=True)
    return info


def is_shared(typ: ProperType) -> bool:
    return isinstance(typ, Instance) and typ.type.fullname.endswith(_NOMINAL_SUFFIX)


def union_items(typ: Type) -> list[ProperType]:
    """Return the items of a union, or the type itself."""
    proper = get_proper_type(typ)
    if isinstance(proper, UnionType):
        return [item for part in proper.items for item in union_items(part)]
    return [proper]


def plain_type(typ: Type) -> Type:
    """Return *typ* with each shared type in it replaced by its base type."""
    return typ.accept(_PlainTypes())


class _PlainTypes(TypeTranslator):
    @override
    def visit_instance(self, t: Instance, /) -> Type:
        if is_shared(t):
            return t.type.bases[0].accept(self)
        return super().visit_instance(t)

    @override
    def visit_type_alias_type(self, t: TypeAliasType, /) -> Type:
        if t.is_recursive:
            return t
        target = get_proper_type(t)
        plain = target.accept(self)
        return t if plain == target else plain


def holds_another_shared_type(value: Type, expected: Type) -> bool:
    """Tell whether *value* is of a shared type that *expected* does not take."""
    return any(
        is_shared(item)
        and not any(is_subtype(item, taken) for taken in union_items(expected))
        for item in union_items(value)
    )
