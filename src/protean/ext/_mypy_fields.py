"""Type the fields of a Protean class for the mypy plugin.

Each function here runs after mypy has analysed the class body, and before mypy's
dataclass transform reads it. mypy analyses a class again when one of its names was
not known yet, and the daemon does so after an edit. ``remove_added_statements``
then takes the class body back to what its author wrote.
"""

from collections.abc import Iterator
from dataclasses import dataclass

from mypy.errorcodes import ASSIGNMENT
from mypy.messages import format_type
from mypy.nodes import (
    MDEF,
    AssignmentStmt,
    Block,
    CallExpr,
    CastExpr,
    ClassDef,
    Context,
    EllipsisExpr,
    Expression,
    IfStmt,
    IntExpr,
    JsonDict,
    ListExpr,
    NameExpr,
    RefExpr,
    StrExpr,
    TempNode,
    TypeInfo,
    UnaryExpr,
    Var,
)
from mypy.plugin import ClassDefContext
from mypy.semanal_shared import has_placeholder
from mypy.subtypes import is_subtype
from mypy.types import (
    AnyType,
    Instance,
    LiteralType,
    LiteralValue,
    NoneType,
    Type,
    TypeOfAny,
    UnionType,
    get_proper_type,
)

from protean.ext._mypy_nominal import is_shared, plain_type, union_items
from protean.utils import IdentityType

SHARED_FIELD_FULLNAME = "protean.ext._mypy_shared.SharedField"

# mypy resolves each re-export, such as ``protean.fields.field``, to these names.
_FIELD_FUNCTION_FULLNAME = "protean.fields.spec.field"
_AUTO_FUNCTION_FULLNAME = "protean.fields.spec.auto"

_METADATA_KEY = "protean"
_ABSTRACT_KEY = "abstract"
# The fields that the plugin gave the ``Literal`` of their ``choices``.
_CHOICES_KEY = "choices"

# The annotations an ``auto`` field takes on a domain of each identity type.
_AUTO_ANNOTATIONS = {
    IdentityType.STRING: ("str",),
    IdentityType.INTEGER: ("int",),
    IdentityType.UUID: ("uuid.UUID", "str"),
}
_ANY_AUTO_ANNOTATION = ("str", "int", "uuid.UUID")

# The arguments of ``field()`` that decide the constructor argument of a field.
_CONSTRUCTOR_ARGUMENTS = frozenset({"default", "default_factory", "init"})


@dataclass(frozen=True)
class DeclaredField:
    """A field that a class body declares with an annotation."""

    name: str
    block: Block
    stmt: AssignmentStmt
    var: Var
    # The type of the annotation.
    annotation: Type


def field_call(declared: DeclaredField) -> CallExpr | None:
    """Return the field's value when it is a call to ``field()``."""
    return _call_to(declared, _FIELD_FUNCTION_FULLNAME)


def auto_call(declared: DeclaredField) -> CallExpr | None:
    """Return the field's value when it is a call to ``auto()``."""
    return _call_to(declared, _AUTO_FUNCTION_FULLNAME)


def _call_to(declared: DeclaredField, fullname: str) -> CallExpr | None:
    value = declared.stmt.rvalue
    if (
        isinstance(value, CallExpr)
        and isinstance(value.callee, RefExpr)
        and value.callee.fullname == fullname
    ):
        return value
    return None


def metadata(info: TypeInfo) -> JsonDict:
    """Return the facts the plugin keeps on a class. mypy caches them with the class."""
    return info.metadata.get(_METADATA_KEY, {})


def reset_metadata(info: TypeInfo, *, abstract: bool) -> None:
    """Drop what an earlier pass recorded on a class."""
    info.metadata[_METADATA_KEY] = {_ABSTRACT_KEY: abstract}


def is_abstract(info: TypeInfo) -> bool:
    """Tell whether the class statement has ``abstract=True``."""
    return bool(metadata(info).get(_ABSTRACT_KEY))


def start_typing(info: TypeInfo) -> bool:
    """Tell whether the fields of the class still need their types, and mark them as typed."""
    facts = metadata(info)
    if _CHOICES_KEY in facts:
        return False
    facts[_CHOICES_KEY] = []
    return True


def body_statements(block: Block) -> Iterator[tuple[Block, AssignmentStmt]]:
    """Yield each assignment of a class body with its block, including those inside an ``if``.

    Leaves out a branch that mypy finds unreachable, such as one for another
    Python version. mypy's dataclass transform reads the same statements.
    """
    for stmt in block.body:
        if isinstance(stmt, AssignmentStmt):
            yield block, stmt
        elif isinstance(stmt, IfStmt):
            branches = [*stmt.body, *([stmt.else_body] if stmt.else_body else [])]
            for branch in branches:
                if not branch.is_unreachable:
                    yield from body_statements(branch)


def declared_fields(cls: ClassDef) -> list[DeclaredField]:
    """Return the fields of the class body whose annotations mypy has resolved."""
    fields = []
    for block, stmt in body_statements(cls.defs):
        if not stmt.new_syntax or not isinstance(stmt.lvalues[0], NameExpr):
            continue
        name = stmt.lvalues[0].name
        symbol = cls.info.names.get(name)
        var = symbol.node if symbol else None
        if (
            isinstance(var, Var)
            and stmt.lvalues[0].node is var
            and not var.is_classvar
            and not var.is_final
            and var.type is not None
            and not has_placeholder(var.type)
        ):
            fields.append(DeclaredField(name, block, stmt, var, var.type))
    return fields


def add_statement(
    block: Block, index: int, var: Var, typ: Type, value: Expression, context: Context
) -> None:
    """Insert ``<var>: <typ> = <value>`` into a class body, at the line of *context*."""
    target = NameExpr(var.name)
    target.node = var
    target.kind = MDEF
    target.fullname = var.name
    stmt = AssignmentStmt([target], value, type=typ, new_syntax=True)
    for node in (target, value, stmt):
        node.set_line(context)
    block.body.insert(index, stmt)


def any_value() -> Expression:
    """Return an expression of type ``Any``, which mypy accepts as a value of every type."""
    return CastExpr(EllipsisExpr(), AnyType(TypeOfAny.special_form))


def remove_added_statements(cls: ClassDef) -> None:
    """Undo each change that the plugin made to the statements of a class body."""
    info = cls.info
    for block, stmt in list(body_statements(cls.defs)):
        target = stmt.lvalues[0]
        if not isinstance(target, NameExpr):
            continue
        if not _is_added(stmt):
            _restore(info, stmt, target)
            continue
        block.body.remove(stmt)
        symbol = info.names.get(target.name)
        if target.name == "id" and symbol and symbol.plugin_generated:
            del info.names["id"]


def _restore(info: TypeInfo, stmt: AssignmentStmt, target: NameExpr) -> None:
    if target.node is None or stmt.unanalyzed_type is None:
        return
    symbol = info.names.get(target.name)
    if symbol is not None and isinstance(symbol.node, Var):
        target.node = symbol.node
        symbol.node.line = target.line
        stmt.type = stmt.unanalyzed_type


def _is_added(stmt: AssignmentStmt) -> bool:
    """Tell whether ``add_statement`` made *stmt*.

    Its type was resolved from the start. mypy's parser leaves the names in an
    author's annotation unresolved.
    """
    typ = stmt.unanalyzed_type
    first = typ.items[0] if isinstance(typ, UnionType) else typ
    return isinstance(first, (Instance, LiteralType, AnyType))


def check_auto_annotation(
    ctx: ClassDefContext, declared: DeclaredField, identity: IdentityType
) -> None:
    """Report an ``auto`` field whose annotation the domain's identity type does not take.

    An abstract class takes the annotation of every identity type, because its
    subclasses can belong to different domains.
    """
    accepted = (
        _ANY_AUTO_ANNOTATION
        if is_abstract(ctx.cls.info)
        else _AUTO_ANNOTATIONS[identity]
    )
    items = [
        item
        for item in union_items(plain_type(declared.annotation))
        if not isinstance(item, NoneType)
    ]
    if any(isinstance(item, AnyType) for item in items) or (
        len(items) == 1
        and isinstance(items[0], Instance)
        and items[0].type.fullname.removeprefix("builtins.") in accepted
    ):
        return
    written = format_type(declared.annotation, ctx.api.options)
    takes = " or ".join(f'"{name}"' for name in accepted)
    ctx.api.fail(
        f'"auto()" field "{declared.name}" is annotated {written}, and the domain\'s '
        f'identity_type is "{identity.value}". Annotate it {takes}',
        declared.stmt,
        code=ASSIGNMENT,
    )


def type_field(ctx: ClassDefContext, declared: DeclaredField) -> None:
    """Give a field with ``choices`` or with a shared type the type the plugin adds."""
    plain = plain_type(declared.annotation)
    choices = _choices_type(ctx, declared, plain)
    if choices is not None:
        metadata(ctx.cls.info)[_CHOICES_KEY].append(declared.name)
        _replace_type(declared, choices, plain)
    elif any(is_shared(item) for item in union_items(declared.annotation)):
        # A shared type below the top level, as in ``CustomerId | list[OrderId]``,
        # stays in the type that the field reads as.
        descriptor = ctx.api.named_type_or_none(
            SHARED_FIELD_FULLNAME, [declared.annotation, plain]
        )
        if descriptor is None:
            return
        _replace_type(declared, descriptor, plain)
    elif plain != declared.annotation:
        # ``list[CustomerId]`` takes no ``list[str]``, so the field is a ``list[str]``.
        declared.var.type = declared.stmt.type = plain
        return
    else:
        _skip_override_check(ctx.cls.info, declared)
        return
    _skip_override_check(ctx.cls.info, declared)


def _replace_type(declared: DeclaredField, typ: Type, plain: Type) -> None:
    """Make *typ* the type of the field, and keep mypy's check of its default against *plain*."""
    stmt, var = declared.stmt, declared.var
    var.type = typ
    if isinstance(stmt.rvalue, TempNode):
        stmt.type = typ
        return
    # mypy checks a default against the type of its target, and the default has
    # the plain type. So the author's statement gets a variable of that type, and
    # a second statement declares the field. The dataclass transform reads only
    # the statement whose variable is the class's own.
    target = stmt.lvalues[0]
    assert isinstance(target, NameExpr)
    shadow = Var(var.name, plain)
    shadow.info = var.info
    shadow._fullname = var.fullname
    target.node = shadow
    stmt.type = plain
    index = declared.block.body.index(stmt) + 1
    add_statement(declared.block, index, var, typ, _field_value(declared), stmt)


def _field_value(declared: DeclaredField) -> Expression:
    """Return a value of type ``Any`` that gives the field the same constructor argument."""
    call = field_call(declared)
    if call is None:
        return any_value()
    kept = [
        (name, kind, arg if name == "init" else any_value())
        for name, kind, arg in zip(
            call.arg_names, call.arg_kinds, call.args, strict=True
        )
        if name in _CONSTRUCTOR_ARGUMENTS
    ]
    value = CallExpr(
        call.callee,
        [arg for _, _, arg in kept],
        [kind for _, kind, _ in kept],
        [name for name, _, _ in kept],
    )
    for arg in value.args:
        arg.set_line(declared.stmt)
    return value


def _choices_type(
    ctx: ClassDefContext, declared: DeclaredField, plain: Type
) -> Type | None:
    """Return the ``Literal`` of a ``choices`` list written in place, or ``None``."""
    call = field_call(declared)
    if call is None or "choices" not in call.arg_names:
        return None
    choices = call.args[call.arg_names.index("choices")]
    items = union_items(plain)
    values = [item for item in items if not isinstance(item, NoneType)]
    if not isinstance(choices, ListExpr) or not choices.items or len(values) != 1:
        return None
    base = values[0]
    if not isinstance(base, Instance):
        return None
    literals: list[Type] = []
    for choice in choices.items:
        value = _literal_value(choice)
        if value is None or f"builtins.{type(value).__name__}" != base.type.fullname:
            return None
        literals.append(LiteralType(value, Instance(base.type, [])))
    if len(items) > 1:
        literals.append(NoneType())
    return UnionType.make_union(literals)


def _literal_value(node: Expression) -> LiteralValue | None:
    """Return the value of a ``str``, ``int`` or ``bool`` literal."""
    if isinstance(node, (StrExpr, IntExpr)):
        return node.value
    if (
        isinstance(node, UnaryExpr)
        and node.op == "-"
        and isinstance(node.expr, IntExpr)
    ):
        return -node.expr.value
    if isinstance(node, NameExpr) and node.fullname in (
        "builtins.True",
        "builtins.False",
    ):
        return node.name == "True"
    return None


def _skip_override_check(info: TypeInfo, declared: DeclaredField) -> None:
    """Stop mypy from comparing the field with the field it replaces in a base class.

    Only when the two differ in the types the plugin adds and the annotations agree.
    """
    for entry in info.mro[1:]:
        symbol = entry.names.get(declared.name)
        if symbol is None or not isinstance(symbol.node, Var):
            continue
        inherited = symbol.node
        if inherited.type is None or has_placeholder(inherited.type):
            return
        own_plain = plain_field_type(info, declared.var)
        inherited_plain = plain_field_type(entry, inherited)
        if (
            own_plain == declared.var.type and inherited_plain == inherited.type
        ) or not is_subtype(own_plain, inherited_plain):
            return
        # mypy compares a field only on the line that its variable gives.
        declared.var.line = -1
        return


def plain_field_type(info: TypeInfo, var: Var) -> Type:
    """Return the type of a field as mypy reads it with no plugin."""
    assert var.type is not None
    typ = get_proper_type(var.type)
    if isinstance(typ, Instance) and typ.type.fullname == SHARED_FIELD_FULLNAME:
        return typ.args[1]
    if var.name in metadata(info).get(_CHOICES_KEY, []):
        return UnionType.make_union(
            [
                item.fallback if isinstance(item, LiteralType) else item
                for item in union_items(typ)
            ]
        )
    return typ
