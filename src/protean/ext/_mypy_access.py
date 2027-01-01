"""Type the use of an element's fields for the mypy plugin.

mypy calls these callbacks while it checks code, after it has read every class. A
field with a shared type is a descriptor by then, and a field with ``choices`` is a
``Literal``.
"""

from collections.abc import Callable
from functools import partial

from mypy.errorcodes import ATTR_DEFINED
from mypy.messages import format_type
from mypy.nodes import Context, Expression, MemberExpr, NameExpr, TypeInfo, Var
from mypy.plugin import AttributeContext, FunctionSigContext, MethodSigContext
from mypy.subtypes import is_subtype
from mypy.types import (
    AnyType,
    FunctionLike,
    Instance,
    Type,
    TypeOfAny,
    UnionType,
    get_proper_type,
)

from protean.ext._mypy_fields import SHARED_FIELD_FULLNAME, plain_field_type
from protean.ext._mypy_links import identifier_name
from protean.ext._mypy_nominal import (
    holds_another_shared_type,
    is_shared,
    plain_type,
    union_items,
)


class FieldAccess:
    """Gives each use of a field the type that the use needs."""

    def __init__(self) -> None:
        # The last assignment to a shared-type field, and what the field then holds.
        self._assigned: tuple[Context, Type] | None = None
        # The last protocol member that mypy read, by name.
        self._protocol_member: tuple[str, Type] | None = None

    def hook(self, owner: TypeInfo, name: str) -> Callable[[AttributeContext], Type]:
        """Return the callback that types one attribute of *owner*."""
        return partial(self._read, owner=owner, name=name)

    def _read(self, ctx: AttributeContext, *, owner: TypeInfo, name: str) -> Type:
        declared = ctx.default_attr_type
        # mypy passes no syntax node when it matches a class with a protocol. It
        # reads the protocol's member first.
        matches_protocol = type(ctx.context) is Context
        if owner.is_protocol:
            if matches_protocol:
                self._protocol_member = (name, declared)
            return declared
        if matches_protocol:
            return self._matched_type(owner, name, declared)
        if isinstance(ctx.context, (NameExpr, TypeInfo, Var)):
            # mypy compares the field with the same name on another class.
            return plain_field_type(owner, declared, name)
        if (
            self._assigned is not None
            and self._assigned[0] is ctx.context
            and not ctx.is_lvalue
            and _reads_the_assigned_field(ctx.context, owner, name)
        ):
            return self._assigned[1]
        return declared

    def _matched_type(self, owner: TypeInfo, name: str, declared: Type) -> Type:
        """Return the type that a protocol sees: the plain one, unless it names a shared type."""
        if self._protocol_member is None or self._protocol_member[0] != name:
            return declared
        wanted = self._protocol_member[1]
        if any(is_shared(item) for item in union_items(wanted)):
            return declared
        return plain_field_type(owner, declared, name)

    def check_assignment(self, ctx: MethodSigContext) -> FunctionLike:
        """Give the value of a field its shared type when the code assigns another one."""
        signature = ctx.default_signature
        shared = _shared_type(ctx.type)
        if shared is None:
            return signature
        values = _argument_types(ctx, ctx.args[1])
        if isinstance(ctx.context, MemberExpr):
            self._assigned = (ctx.context, _held_items(shared, values))
        if not any(holds_another_shared_type(value, shared) for value in values):
            return signature
        return signature.copy_modified(arg_types=[signature.arg_types[0], shared])


def check_arguments(ctx: FunctionSigContext) -> FunctionLike:
    """Give a constructor parameter its shared type when the call passes another one.

    The parameter otherwise has the base type, so a plain value passes.
    """
    signature = ctx.default_signature
    made = get_proper_type(signature.ret_type)
    if (
        not signature.is_type_obj()
        or not isinstance(made, Instance)
        or not _has_generated_constructor(made.type)
    ):
        return signature
    types = list(signature.arg_types)
    for index, (name, args) in enumerate(
        zip(signature.arg_names, ctx.args, strict=True)
    ):
        shared = _shared_field_type(made.type, name) if name else None
        if shared is not None and any(
            holds_another_shared_type(value, shared)
            for value in _argument_types(ctx, args)
        ):
            types[index] = shared
    return signature.copy_modified(arg_types=types)


def check_id_access(ctx: AttributeContext) -> Type:
    """Report ``id`` on a class whose identifier has another name."""
    owner = get_proper_type(ctx.type)
    if isinstance(owner, Instance) and identifier_name(owner.type) not in (None, "id"):
        ctx.api.fail(
            f'{format_type(owner, ctx.api.options)} has no attribute "id"',
            ctx.context,
            code=ATTR_DEFINED,
        )
        return AnyType(TypeOfAny.from_error)
    return ctx.default_attr_type


def _reads_the_assigned_field(target: Context, owner: TypeInfo, name: str) -> bool:
    """Tell whether *name* is the field that *target* assigns, and has a shared type.

    The daemon checks the same assignment again after an edit to the class. The field
    may be gone by then, and mypy reads ``__setattr__`` for the assignment.
    """
    return (
        isinstance(target, MemberExpr)
        and target.name == name
        and _shared_field_type(owner, name) is not None
    )


def _has_generated_constructor(info: TypeInfo) -> bool:
    """Tell whether mypy built ``__init__`` from the fields of the class."""
    symbol = info.get("__init__")
    return symbol is not None and symbol.plugin_generated


def _shared_type(typ: Type | None) -> Type | None:
    """Return the type a field with a shared type reads as, or ``None`` for any other field."""
    proper = get_proper_type(typ)
    if isinstance(proper, Instance) and proper.type.fullname == SHARED_FIELD_FULLNAME:
        return proper.args[0]
    return None


def _shared_field_type(info: TypeInfo, name: str) -> Type | None:
    """Return the type that the field *name* of a class reads as, when it has a shared type."""
    symbol = info.get(name)
    if symbol is None or not isinstance(symbol.node, Var):
        return None
    return _shared_type(symbol.node.type)


def _argument_types(
    ctx: FunctionSigContext | MethodSigContext, args: list[Expression]
) -> list[Type]:
    # mypy reports an error inside the argument when it checks the call itself.
    with ctx.api.msg.filter_errors():
        return [ctx.api.get_expression_type(arg) for arg in args]


def _held_items(shared: Type, values: list[Type]) -> Type:
    """Return the items of the union *shared* that can hold one of *values*."""
    items = [item for value in values for item in union_items(value)]
    if any(isinstance(item, AnyType) for item in items):
        return shared
    held = [
        part
        for part in union_items(shared)
        if any(is_subtype(item, plain_type(part)) for item in items)
    ]
    return UnionType.make_union(held) if held else shared
