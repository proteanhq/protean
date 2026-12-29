"""Mypy plugin that types Protean field declarations and decorator-registered elements.

Enable it in the mypy configuration::

    [mypy]
    plugins = protean.ext.mypy_plugin
"""

from __future__ import annotations

import ast
import contextlib
import os
import re
import sys
import warnings
from collections.abc import Callable, Iterator
from functools import lru_cache
from pathlib import Path
from typing import override

from mypy.mro import calculate_mro
from mypy.nodes import (
    ARG_NAMED,
    ARG_NAMED_OPT,
    ARG_POS,
    MDEF,
    ArgKind,
    Argument,
    AssignmentStmt,
    Block,
    CallExpr,
    ClassDef,
    Decorator,
    EllipsisExpr,
    Expression,
    ExpressionStmt,
    FuncDef,
    IfStmt,
    Import,
    ImportFrom,
    MemberExpr,
    NameExpr,
    OverloadedFuncDef,
    PassStmt,
    RefExpr,
    Statement,
    StrExpr,
    SymbolTableNode,
    TempNode,
    TypeInfo,
    Var,
)
from mypy.plugin import AnalyzeTypeContext, ClassDefContext, FunctionContext, Plugin
from mypy.server.trigger import make_wildcard_trigger
from mypy.types import (
    AnyType,
    CallableType,
    Instance,
    NoneType,
    RawExpressionType,
    Type,
    TypeOfAny,
    TypeType,
    UnboundType,
    UnionType,
)
from mypy.types import Type as MypyType

# Each type must match the ``python_type`` that the factory passes to ``FieldSpec()``
# in ``protean.fields.simple`` and ``protean.fields.containers``.
FIELD_TYPE_MAP: dict[str, str] = {
    "protean.fields.simple.String": "builtins.str",
    "protean.fields.simple.Text": "builtins.str",
    "protean.fields.simple.Integer": "builtins.int",
    "protean.fields.simple.Float": "builtins.float",
    "protean.fields.simple.Decimal": "decimal.Decimal",
    "protean.fields.simple.Boolean": "builtins.bool",
    "protean.fields.simple.Date": "datetime.date",
    "protean.fields.simple.DateTime": "datetime.datetime",
    "protean.fields.simple.Identifier": "builtins.str",
    "protean.fields.simple.Auto": "builtins.str",
    "protean.fields.simple.Status": "builtins.str",
    # The hooks add the type parameters: ``list[Any]`` and ``dict[str, Any]``.
    "protean.fields.containers.List": "builtins.list",
    "protean.fields.containers.Dict": "builtins.dict",
}

# Association and embedded field factories take their type from the first
# positional argument, the target class.
_ASSOCIATION_FIELD_NAMES: dict[str, str] = {
    "protean.fields.association.HasOne": "has_one",
    "protean.fields.association.HasMany": "has_many",
    "protean.fields.association.Reference": "reference",
    "protean.fields.embedded.ValueObject": "value_object",
}

# Association kinds that are data fields at runtime, so ``required`` and
# ``identifier`` decide their nullability the way they do for a scalar field.
# A ``default`` does not: these are descriptors, and an omitted one reads as
# ``None`` whatever its default. ``HasOne`` is absent: the ``Association``
# base forces ``required = False``, so a has-one target can always be missing.
_NULLABILITY_FROM_KWARGS_KINDS: set[str] = {"value_object", "reference"}

# The type of a ``Custom`` field is its first positional argument, so
# ``FIELD_TYPE_MAP`` cannot hold it. Its optionality follows the scalar factories.
_CUSTOM_FIELD_NAMES: set[str] = {"protean.fields.simple.Custom"}

# Container fields default to an empty list or dict, so they are never optional.
_FIELDS_WITH_IMPLICIT_DEFAULT: set[str] = {
    "protean.fields.containers.List",
    "protean.fields.containers.Dict",
}

# Maps a re-exported name such as ``protean.fields.String`` to its canonical name.
_REEXPORT_MAP: dict[str, str] = {}


def _build_reexport_map() -> None:
    """Fill ``_REEXPORT_MAP``.

    Mypy resolves a field factory to either import path, depending on how the
    user imports it.
    """
    for canonical in list(FIELD_TYPE_MAP):
        parts = canonical.split(".")
        if len(parts) >= 4:
            reexported = f"{parts[0]}.{parts[1]}.{parts[-1]}"
            _REEXPORT_MAP[reexported] = canonical

    for canonical in _ASSOCIATION_FIELD_NAMES:
        parts = canonical.split(".")
        if len(parts) >= 4:
            reexported = f"{parts[0]}.{parts[1]}.{parts[-1]}"
            _REEXPORT_MAP[reexported] = canonical

    for canonical in _CUSTOM_FIELD_NAMES:
        parts = canonical.split(".")
        if len(parts) >= 4:
            reexported = f"{parts[0]}.{parts[1]}.{parts[-1]}"
            _REEXPORT_MAP[reexported] = canonical


_build_reexport_map()


def _resolve_custom_fullname(fullname: str) -> str | None:
    """Match a fullname to the ``Custom`` factory, via the re-export map."""
    if fullname in _CUSTOM_FIELD_NAMES:
        return fullname
    canonical = _REEXPORT_MAP.get(fullname)
    if canonical is not None and canonical in _CUSTOM_FIELD_NAMES:
        return canonical
    return None


def _resolve_association_fullname(fullname: str) -> str | None:
    """Return the canonical association field name for *fullname*, or ``None``.

    Mypy may pass the class name or its ``__init__`` method, under either import
    path.
    """
    if fullname in _ASSOCIATION_FIELD_NAMES:
        return fullname
    if fullname.endswith(".__init__"):
        base = fullname[: -len(".__init__")]
        if base in _ASSOCIATION_FIELD_NAMES:
            return base
    canonical = _REEXPORT_MAP.get(fullname)
    if canonical is not None and canonical in _ASSOCIATION_FIELD_NAMES:
        return canonical
    if fullname.endswith(".__init__"):
        base = fullname[: -len(".__init__")]
        canonical = _REEXPORT_MAP.get(base)
        if canonical is not None and canonical in _ASSOCIATION_FIELD_NAMES:
            return canonical
    return None


# The base class that ``_derive_element_class()`` gives each element at runtime.
DECORATOR_BASE_CLASS_MAP: dict[str, str] = {
    "aggregate": "protean.core.aggregate.BaseAggregate",
    "entity": "protean.core.entity.BaseEntity",
    "value_object": "protean.core.value_object.BaseValueObject",
    "command": "protean.core.command.BaseCommand",
    "event": "protean.core.event.BaseEvent",
    "domain_service": "protean.core.domain_service.BaseDomainService",
    "command_handler": "protean.core.command_handler.BaseCommandHandler",
    "event_handler": "protean.core.event_handler.BaseEventHandler",
    "application_service": "protean.core.application_service.BaseApplicationService",
    "subscriber": "protean.core.subscriber.BaseSubscriber",
    "projection": "protean.core.projection.BaseProjection",
    "projector": "protean.core.projector.BaseProjector",
    "query": "protean.core.query.BaseQuery",
    "query_handler": "protean.core.query_handler.BaseQueryHandler",
    "upcaster": "protean.core.upcaster.BaseUpcaster",
    "process_manager": "protean.core.process_manager.BaseProcessManager",
    "repository": "protean.core.repository.BaseRepository",
    "database_model": "protean.core.database_model.BaseDatabaseModel",
}

_BASE_CLASS_FQNS: frozenset[str] = frozenset(DECORATOR_BASE_CLASS_MAP.values())

# ``field()``, the one factory whose ``init`` the plugin reads. mypy resolves
# each re-export, such as ``protean.fields.field``, to this name.
_FIELD_FUNCTION_FULLNAME = "protean.fields.spec.field"

# Elements from these decorators get an ``id`` field at runtime.
_AUTO_ID_DECORATORS: set[str] = {"aggregate", "entity", "projection"}

_DOMAIN_FQN = "protean.domain.Domain"

_DEBUG = os.environ.get("PROTEAN_MYPY_DEBUG", "") == "1"


def _extract_decorator_name(fullname: str) -> str | None:
    """Return the decorator name in *fullname*, or ``None`` for an unknown name.

    ``protean.domain.Domain.aggregate`` gives ``"aggregate"``.
    """
    _DOMAIN_CLASS_PREFIXES = (
        "protean.domain.Domain.",
        "protean.domain.__init__.Domain.",
    )
    for prefix in _DOMAIN_CLASS_PREFIXES:
        if fullname.startswith(prefix):
            method = fullname[len(prefix) :]
            if method in DECORATOR_BASE_CLASS_MAP:
                return method
    return None


def _extract_decorator_name_from_expr(decorator: object) -> str | None:
    """Return the Protean decorator name used by a decorator expression, or ``None``.

    Matches ``@domain.aggregate`` and ``@domain.aggregate(...)``.
    """
    if isinstance(decorator, CallExpr):
        decorator = decorator.callee

    if not isinstance(decorator, MemberExpr):
        return None

    method_name = decorator.name
    if method_name not in DECORATOR_BASE_CLASS_MAP:
        return None

    # Name resolution may be incomplete at MRO time. When the receiver resolves to
    # a type other than ``Domain``, the match fails. An unresolved receiver
    # matches on the method name alone, because a false match is rare.
    expr = decorator.expr
    if isinstance(expr, NameExpr) and expr.node is not None:
        node_type = getattr(expr.node, "type", None)
        if node_type is not None:
            type_type = getattr(node_type, "type", None)
            if type_type is not None:
                fqn = getattr(type_type, "fullname", None)
                if fqn is not None and fqn != _DOMAIN_FQN:
                    return None

    return method_name


class ProteanPlugin(Plugin):
    """Mypy plugin for Protean field factories and decorator base injection."""

    @override
    def get_function_hook(
        self, fullname: str
    ) -> Callable[[FunctionContext], Type] | None:
        if fullname in FIELD_TYPE_MAP:
            type_fqn = FIELD_TYPE_MAP[fullname]
            has_implicit_default = fullname in _FIELDS_WITH_IMPLICIT_DEFAULT

            def hook(ctx: FunctionContext) -> Type:
                return _field_factory_hook(ctx, type_fqn, has_implicit_default)

            return hook

        resolved = _resolve_association_fullname(fullname)
        if resolved is not None:
            kind = _ASSOCIATION_FIELD_NAMES[resolved]

            def assoc_hook(ctx: FunctionContext) -> Type:
                return _association_field_hook(ctx, kind)

            return assoc_hook

        if _resolve_custom_fullname(fullname) is not None:
            return _custom_field_hook

        canonical = _REEXPORT_MAP.get(fullname)
        if canonical is not None and canonical in FIELD_TYPE_MAP:
            type_fqn = FIELD_TYPE_MAP[canonical]
            has_implicit_default = canonical in _FIELDS_WITH_IMPLICIT_DEFAULT

            def hook(ctx: FunctionContext) -> Type:
                return _field_factory_hook(ctx, type_fqn, has_implicit_default)

            return hook

        if canonical is not None and canonical in _ASSOCIATION_FIELD_NAMES:
            kind = _ASSOCIATION_FIELD_NAMES[canonical]

            def assoc_hook(ctx: FunctionContext) -> Type:
                return _association_field_hook(ctx, kind)

            return assoc_hook

        return None

    @override
    def get_type_analyze_hook(
        self, fullname: str
    ) -> Callable[[AnalyzeTypeContext], Type] | None:
        """Type a Protean field factory used as an annotation, such as ``name: String``.

        Mypy rejects ``String`` as a type, because the ``TYPE_CHECKING`` overloads
        make it a function.
        """
        type_fqn = FIELD_TYPE_MAP.get(fullname)
        if type_fqn is None:
            canonical = _REEXPORT_MAP.get(fullname)
            if canonical is not None:
                type_fqn = FIELD_TYPE_MAP.get(canonical)

        if type_fqn is not None:

            def type_hook(ctx: AnalyzeTypeContext) -> Type:
                return _field_type_analyze_hook(ctx, type_fqn)

            return type_hook

        return None

    @override
    def get_class_decorator_hook(
        self, fullname: str
    ) -> Callable[[ClassDefContext], None] | None:
        """Inject the base class when mypy calls the class decorator hook.

        Mypy skips this hook for the ``Domain`` methods, because they carry
        ``@dataclass_transform()``. ``get_customize_class_mro_hook`` does the work
        instead.
        """
        decorator_name = _extract_decorator_name(fullname)
        if decorator_name is None:
            return None

        base_fqn = DECORATOR_BASE_CLASS_MAP[decorator_name]

        def callback(ctx: ClassDefContext) -> None:
            _inject_base_class(ctx, base_fqn, decorator_name)

        return callback

    @override
    def get_customize_class_mro_hook(
        self, fullname: str
    ) -> Callable[[ClassDefContext], None] | None:
        """Inject the base class of a decorated class, or complete a Protean subclass.

        Mypy calls this hook for every class during MRO calculation. Mypy skips
        ``get_class_decorator_hook`` for the ``Domain`` methods, because they carry
        ``@dataclass_transform()``. This hook reads the decorators instead. The
        callback returns early for a class with no Protean decorator and no
        Protean base, so the hook filters no class out.
        """
        return _customize_class_mro_callback


def _customize_class_mro_callback(ctx: ClassDefContext) -> None:
    """Give a decorated class its Protean base, or complete a Protean subclass."""
    for decorator in ctx.cls.decorators:
        decorator_name = _extract_decorator_name_from_expr(decorator)
        if decorator_name is not None:
            if _DEBUG:
                print(
                    f"[protean-mypy-debug] injecting base for "
                    f"@domain.{decorator_name} on {ctx.cls.fullname}",
                    file=sys.stderr,
                )
            base_fqn = DECORATOR_BASE_CLASS_MAP[decorator_name]
            _inject_base_class(ctx, base_fqn, decorator_name)
            return

    info = ctx.cls.info
    decorator_name = _detect_protean_base_class(info)
    if decorator_name is not None:
        add_id = not _class_form_skips_auto_id(ctx)
        if add_id:
            _maybe_inject_auto_id(ctx, info, decorator_name)
        _synthesize_init(ctx, decorator_name, add_id=add_id)
        _synthesize_has_many_methods(ctx)
        _check_class_keywords(ctx)
        # Last, because the steps above read the rejected annotations' notes.
        _strip_rejected_field_annotations(ctx)


# The bases whose metaclass extends Pydantic's ``ModelMetaclass``. mypy checks the
# class keywords of the other Protean bases itself.
_PYDANTIC_BASE_FQNS: frozenset[str] = frozenset(
    {
        "protean.core.aggregate.BaseAggregate",
        "protean.core.entity.BaseEntity",
        "protean.core.value_object.BaseValueObject",
        "protean.core.command.BaseCommand",
        "protean.core.event.BaseEvent",
        "protean.core.query.BaseQuery",
        "protean.core.projection.BaseProjection",
        "protean.core.process_manager.BaseProcessManager",
    }
)

# The metaclasses whose classes mypy's own ``check_init_subclass`` checks.
_INIT_SUBCLASS_CHECKED_METACLASSES = ("builtins.type", "abc.ABCMeta")


def _class_form_skips_auto_id(ctx: ClassDefContext) -> bool:
    """Tell whether the class header turns off the automatic ``id``.

    ``maybe_inject_auto_id()`` adds no ``id`` at runtime for ``abstract=True``
    or ``auto_add_id_field=False``.
    """
    abstract = ctx.cls.keywords.get("abstract")
    auto_id = ctx.cls.keywords.get("auto_add_id_field")
    return (isinstance(abstract, NameExpr) and abstract.name == "True") or (
        isinstance(auto_id, NameExpr) and auto_id.name == "False"
    )


def _check_class_keywords(ctx: ClassDefContext) -> None:
    """Make mypy check the class keywords of a subclass of a Pydantic Protean base.

    Appends ``<Base>.__init_subclass__(**keywords)`` to the class body, so mypy
    checks the header keywords against the base's typed signature. ``<Base>``
    is the class mypy's ``check_init_subclass`` would pick.
    """
    info: TypeInfo = ctx.cls.info
    if not ctx.cls.base_type_exprs:
        return
    # mypy can run this hook more than once on a class.
    if any(_is_init_subclass_call(stmt) for stmt in ctx.cls.defs.body):
        return
    if not any(entry.fullname in _PYDANTIC_BASE_FQNS for entry in info.mro[1:]):
        return
    keywords = {
        name: value for name, value in ctx.cls.keywords.items() if name != "metaclass"
    }
    if not keywords:
        return
    # mypy's ``check_init_subclass`` skips a class with any other metaclass,
    # such as Pydantic's ``ModelMetaclass`` (``mypy/checker.py``, mypy 2.4.1).
    # The added call is then the only check, so a keyword is reported once.
    # The checks above keep this call to Protean subclasses, as a precaution:
    # an early design of this check saw it crash mypy on enum classes.
    metaclass = info.calculate_metaclass_type()
    if metaclass is None or metaclass.type.fullname in (
        _INIT_SUBCLASS_CHECKED_METACLASSES
    ):
        return
    base = next(
        (entry for entry in info.mro[1:] if "__init_subclass__" in entry.names), None
    )
    if base is None:
        return
    ctx.cls.defs.body.append(_init_subclass_call(ctx, base, keywords))


def _is_init_subclass_call(stmt: Statement) -> bool:
    """Tell whether *stmt* is a call that ``_init_subclass_call`` built."""
    if not isinstance(stmt, ExpressionStmt) or not isinstance(stmt.expr, CallExpr):
        return False
    callee = stmt.expr.callee
    return (
        isinstance(callee, MemberExpr)
        and callee.name == "__init_subclass__"
        and isinstance(callee.expr, TempNode)
    )


def _init_subclass_call(
    ctx: ClassDefContext, base: TypeInfo, keywords: dict[str, Expression]
) -> ExpressionStmt:
    """Build ``<base>.__init_subclass__(**keywords)`` at the class statement's line."""
    # A ``TempNode`` holding ``type[<base>]`` stands in for the base's name:
    # semantic analysis leaves it alone, and a name could be out of scope in
    # the user's module. mypy binds ``__init_subclass__`` on it at check time.
    any_type = AnyType(TypeOfAny.special_form)
    receiver = TempNode(
        TypeType(Instance(base, [any_type] * len(base.defn.type_vars))),
        context=ctx.cls,
    )
    callee = MemberExpr(receiver, "__init_subclass__")
    call = CallExpr(
        callee,
        list(keywords.values()),
        [ARG_NAMED] * len(keywords),
        list(keywords),
    )
    stmt = ExpressionStmt(call)
    for node in (callee, call, stmt):
        node.set_line(ctx.cls)
    return stmt


def _inject_base_class(
    ctx: ClassDefContext, base_fqn: str, decorator_name: str
) -> None:
    """Make *base_fqn* the base of the decorated class, so mypy sees its members."""
    info: TypeInfo = ctx.cls.info

    base_sym = ctx.api.lookup_fully_qualified_or_none(base_fqn)
    if _DEBUG:
        print(
            f"[protean-mypy-debug] lookup {base_fqn}: "
            f"sym={base_sym}, "
            f"node_type={type(base_sym.node).__name__ if base_sym and base_sym.node else 'N/A'}",
            file=sys.stderr,
        )
    if base_sym is None or not isinstance(base_sym.node, TypeInfo):
        if _DEBUG:
            print(
                f"[protean-mypy-debug] base class not found: {base_fqn}",
                file=sys.stderr,
            )
        return

    base_info: TypeInfo = base_sym.node

    if _is_subclass(info, base_info):
        add_id = not _class_form_skips_auto_id(ctx)
        if add_id:
            _maybe_inject_auto_id(ctx, info, decorator_name)
        # A class that extends a decorated element (``class Account(Auditable)``
        # with ``Auditable`` abstract) inherits the parent's ``__init__``. A
        # synthesized one lacks this class's own fields, and a hand-written one
        # must win over the dataclass transform's.
        if _nearest_parent_init(info) is not None:
            _synthesize_init(ctx, decorator_name, add_id=add_id)
        _synthesize_has_many_methods(ctx)
        _strip_rejected_field_annotations(ctx)
        return

    _replace_bases(info, base_info)

    _maybe_inject_auto_id(ctx, info, decorator_name, rebuilt=True)

    _synthesize_init(ctx, decorator_name, rebuilt=True)

    _synthesize_has_many_methods(ctx)

    # Last, because the steps above read the rejected annotations' notes.
    _strip_rejected_field_annotations(ctx)


def _replace_bases(info: TypeInfo, base_info: TypeInfo) -> None:
    """Make ``base_info`` the class's only base and recompute its MRO.

    The decorator rebuilds the class at runtime as
    ``type(name, (base_cls,), namespace)``, so the class's own bases are
    dropped there too. Mirroring that makes the decorated class a real
    subtype of its base, accepted wherever the base is expected.

    The metaclass is set as well, for the ``get_class_decorator_hook`` path.
    On the MRO-hook path mypy recalculates it right after this hook.
    """
    any_type = AnyType(TypeOfAny.special_form)
    info.bases = [Instance(base_info, [any_type] * len(base_info.defn.type_vars))]
    # calculate_mro returns the cached MRO when one is already set.
    info.mro = []
    calculate_mro(info)
    info.metaclass_type = info.calculate_metaclass_type()


def _detect_protean_base_class(info: TypeInfo) -> str | None:
    """Return the decorator name of the Protean base *info* inherits, or ``None``."""
    _BASE_TO_DECORATOR = {v: k for k, v in DECORATOR_BASE_CLASS_MAP.items()}

    for mro_entry in info.mro:
        if mro_entry.fullname in _BASE_TO_DECORATOR:
            return _BASE_TO_DECORATOR[mro_entry.fullname]
    return None


def _is_subclass(info: TypeInfo, base_info: TypeInfo) -> bool:
    return any(base.fullname == base_info.fullname for base in info.mro)


def _maybe_inject_auto_id(
    ctx: ClassDefContext, info: TypeInfo, decorator_name: str, *, rebuilt: bool = False
) -> None:
    """Declare ``id`` on an aggregate, entity or projection that declares neither ``id`` nor an identifier.

    ``_prepare_pydantic_namespace()`` adds the field at runtime. A decorator
    call that passes ``auto_add_id_field=False``, or a projection decorator
    call that passes ``abstract=True``, gets no ``id``. ``rebuilt`` is described
    in ``_body_declares_identifier``.
    """
    if decorator_name not in _AUTO_ID_DECORATORS:
        return

    # The class body is not analyzed yet when this hook runs, so read its
    # statements.
    if (
        "id" in info.names
        or _body_declares(ctx, "id")
        or _body_declares_identifier(ctx, rebuilt=rebuilt)
        or _decorator_skips_auto_id(ctx)
        or any(
            "id" in entry.names
            for entry in info.mro[1:]
            if entry.fullname not in _BASE_CLASS_FQNS
        )
    ):
        return

    # The framework bases get ``Any``: the runtime identity is ``str``,
    # ``int`` or ``UUID``, and a subclass may declare ``id: int``. An element
    # gets ``str``, the common case.
    id_type: Type
    if info.fullname in _BASE_CLASS_FQNS:
        id_type = AnyType(TypeOfAny.special_form)
    else:
        id_type = ctx.api.named_type("builtins.str", [])
    id_var = Var("id", id_type)
    id_var.info = info
    id_var._fullname = f"{info.fullname}.id"
    id_var.is_initialized_in_class = True
    info.names["id"] = _make_symbol_table_node(id_var)


def _body_declares(ctx: ClassDefContext, name: str) -> bool:
    """Check whether the class body assigns or annotates ``name`` at top level."""
    return any(
        isinstance(stmt, AssignmentStmt)
        and any(
            isinstance(lvalue, NameExpr) and lvalue.name == name
            for lvalue in stmt.lvalues
        )
        for stmt in ctx.cls.defs.body
    )


def _body_declares_identifier(ctx: ClassDefContext, *, rebuilt: bool = False) -> bool:
    """Check whether the class body declares a field with the literal ``identifier=True``.

    The call can be assigned (``pid = Identifier(identifier=True)``) or written
    as the annotation (``pid: Identifier(identifier=True)``). An annotation call
    counts only when the module's source file can be read and shows it.

    ``rebuilt`` says that a decorator builds the element from a class with no
    Protean base. At runtime such an element drops a name that starts with an
    underscore and gets ``id``. A class that extends a Protean base gets no
    ``id`` beside that name.

    When a class that extends a Protean base assigns a field to a name, that
    field replaces the one its annotation declares. A rebuilt element gets no
    ``id`` when either one is an identifier.
    """
    statements = [
        stmt
        for stmt in ctx.cls.defs.body
        if isinstance(stmt, AssignmentStmt)
        and not (rebuilt and _assigns_only_underscored_names(stmt))
    ]
    return any(
        isinstance(stmt.rvalue, CallExpr)
        and _get_call_kwarg_bool(stmt.rvalue, "identifier", default=False)
        for stmt in statements
    ) or _annotates_identifier(
        ctx, statements, replaced=set() if rebuilt else _assigned_field_names(ctx)
    )


def _assigned_field_names(ctx: ClassDefContext) -> set[str]:
    """Return the names the class body assigns a call to a Protean field factory."""
    return {
        lvalue.name
        for stmt in ctx.cls.defs.body
        if isinstance(stmt, AssignmentStmt)
        and isinstance(stmt.rvalue, CallExpr)
        and isinstance(stmt.rvalue.callee, (NameExpr, MemberExpr))
        and stmt.rvalue.callee.name in _SHORT_NAME_TO_CANONICAL
        for lvalue in stmt.lvalues
        if isinstance(lvalue, NameExpr)
    }


def _assigns_only_underscored_names(stmt: AssignmentStmt) -> bool:
    return all(
        isinstance(lvalue, NameExpr) and lvalue.name.startswith("_")
        for lvalue in stmt.lvalues
    )


def _annotates_identifier(
    ctx: ClassDefContext, statements: list[AssignmentStmt], *, replaced: set[str]
) -> bool:
    """Check whether an annotation in *statements* passes ``identifier=True``.

    The annotation of a name in *replaced* does not count.
    """
    # mypy's parser drops the keyword arguments of a call in an annotation, so
    # only the source file still holds them.
    annotated = {
        (stmt.line, stmt.lvalues[0].name)
        for stmt in statements
        if isinstance(stmt.lvalues[0], NameExpr)
        and stmt.lvalues[0].name not in replaced
        and _is_keyword_call_annotation(stmt)
    }
    if not annotated:
        return False
    module = ctx.api.modules.get(ctx.cls.info.module_name)
    if module is None:
        return False
    path = Path(module.path)
    try:
        # A named pipe would block the read, because mypy already emptied it.
        if not path.is_file():
            return False
        identifiers = _annotated_identifiers(path.read_bytes())
    except (OSError, SyntaxError, RecursionError, MemoryError):
        # ``ast.parse`` raises the last two on nesting too deep for its parser,
        # which mypy's own parser can accept.
        return False
    return not annotated.isdisjoint(identifiers)


def _is_keyword_call_annotation(stmt: AssignmentStmt) -> bool:
    """Tell whether the annotation of *stmt* is a call with keyword arguments."""
    # ``_strip_rejected_field_annotations`` replaces ``type``, and mypy runs the
    # hook again on a class it defers. ``unanalyzed_type`` keeps the original.
    annotation = stmt.unanalyzed_type
    return (
        isinstance(annotation, RawExpressionType)
        and annotation.note == _KEYWORD_CALL_ANNOTATION_NOTE
    )


# Keyed on the content, because a path or a modification time can return an old
# result when dmypy rechecks an edited file.
@lru_cache(maxsize=1)
def _annotated_identifiers(source: bytes) -> frozenset[tuple[int, str]]:
    """Return ``(line, name)`` for each name annotated with a call that passes ``identifier=True``.

    Raises ``SyntaxError`` when *source* does not parse, and ``RecursionError``
    or ``MemoryError`` when its nesting is too deep for Python's parser.
    """
    with warnings.catch_warnings():
        # Python warns about the user's own code here, such as an invalid escape.
        warnings.simplefilter("ignore")
        tree = ast.parse(source)
    return frozenset(
        (node.lineno, node.target.id)
        for node in ast.walk(tree)
        if isinstance(node, ast.AnnAssign)
        # Python stores no annotation for a target in parentheses.
        and node.simple
        and isinstance(node.target, ast.Name)
        and isinstance(node.annotation, ast.Call)
        and _passes_identifier_true(node.annotation)
    )


def _passes_identifier_true(call: ast.Call) -> bool:
    return any(
        keyword.arg == "identifier"
        and isinstance(keyword.value, ast.Constant)
        and keyword.value.value is True
        for keyword in call.keywords
    )


def _decorator_skips_auto_id(ctx: ClassDefContext) -> bool:
    """Tell whether a Protean decorator call turns off the added ``id``.

    ``auto_add_id_field=False`` turns it off on any decorator. ``abstract=True``
    turns it off only on ``@domain.projection``: an abstract aggregate or
    entity registered with a decorator still gets ``id`` at runtime.
    """
    for decorator in ctx.cls.decorators:
        if not isinstance(decorator, CallExpr):
            continue
        name = _extract_decorator_name_from_expr(decorator)
        if name is None:
            continue
        if not _get_call_kwarg_bool(decorator, "auto_add_id_field", default=True):
            return True
        if name == "projection" and _get_call_kwarg_bool(
            decorator, "abstract", default=False
        ):
            return True
    return False


def _make_symbol_table_node(var: Var) -> SymbolTableNode:
    return SymbolTableNode(MDEF, var)


# Elements built with keyword arguments get an ``__init__`` from their fields.
_INIT_SYNTHESIS_DECORATORS: set[str] = {
    "aggregate",
    "entity",
    "value_object",
    "command",
    "event",
    "projection",
    "query",
}

# Where a walk up a class's MRO for user-declared parents stops.
_FRAMEWORK_PREFIXES = ("protean.", "pydantic.", "builtins.")

# ``TypeInfo.metadata`` key and flag that mark an ``__init__`` this plugin built.
_METADATA_KEY = "protean"
_SYNTHESIZED_INIT = "synthesized_init"
# Metadata key for the names a class declares with ``field(init=False)``.
_INIT_FALSE_NAMES = "init_false_names"
# Metadata flag for an ``__init__`` whose ``id`` keyword this plugin added.
_ID_ADDED = "id_added"

# ``NameExpr.fullname`` is not resolved at MRO time, so a field factory is
# matched on its short name, such as ``String``.
_SHORT_NAME_TO_CANONICAL: dict[str, str] = {}


def _build_short_name_map() -> None:
    for canonical in FIELD_TYPE_MAP:
        short = canonical.rsplit(".", 1)[-1]
        _SHORT_NAME_TO_CANONICAL[short] = canonical
    for canonical in _ASSOCIATION_FIELD_NAMES:
        short = canonical.rsplit(".", 1)[-1]
        _SHORT_NAME_TO_CANONICAL[short] = canonical
    for canonical in _CUSTOM_FIELD_NAMES:
        short = canonical.rsplit(".", 1)[-1]
        _SHORT_NAME_TO_CANONICAL[short] = canonical


_build_short_name_map()

# Mypy's note reads ``Suggestion: use Float[...] instead of Float(...)``.
_NOTE_FIELD_RE = re.compile(r"Suggestion: use (\w+)\[")

# The note mypy's parser attaches to a call with keyword arguments written in
# an annotation. It does not name the callee. A call without keyword arguments
# gets a "Suggestion: use X[...]" note instead, which does.
_KEYWORD_CALL_ANNOTATION_NOTE = "Cannot use a function call in a type annotation"


def _is_rejected_field_annotation(stmt: object) -> bool:
    """Tell whether ``stmt`` is an annotation-only field such as ``name: String()``.

    mypy's parser turns a call in an annotation into a ``RawExpressionType``
    with no literal value and a note. A call without keyword arguments is
    accepted only when the note names a Protean field factory, so
    ``x: str()`` keeps its ``valid-type`` error. A call with keyword
    arguments gets a note that names no callee, so any such call counts:
    in a Protean element a field call is the expected use of that syntax.
    A legitimate annotation (``x: int``) or a string-literal annotation does
    not match.
    """
    if not isinstance(stmt, AssignmentStmt) or len(stmt.lvalues) != 1:
        return False
    if not isinstance(stmt.lvalues[0], NameExpr):
        return False
    raw_type = stmt.type
    if not isinstance(raw_type, RawExpressionType) or (
        raw_type.literal_value is not None
    ):
        return False
    if raw_type.note == _KEYWORD_CALL_ANNOTATION_NOTE:
        return True
    return _extract_field_factory_from_annotation(stmt) is not None


def _strip_rejected_field_annotations(ctx: ClassDefContext) -> None:
    """Drop the annotation of every annotation-only field in the class body.

    Without it, mypy reports ``valid-type`` on each one when it analyzes the
    class body, which happens after this MRO hook. The annotation becomes
    ``Any``. ``unanalyzed_type`` keeps the original, so a re-analysis in
    mypy's fine-grained mode sees the raw form and repeats this step.
    """
    for stmt in _field_statements(ctx.cls.defs):
        if _is_rejected_field_annotation(stmt):
            assert isinstance(stmt, AssignmentStmt)
            stmt.type = AnyType(TypeOfAny.special_form)
            # A Protean field is optional unless declared required, and the
            # value is unknown here. With no right-hand side, the
            # dataclass_transform on an explicit Protean base would make the
            # field a required ``__init__`` argument.
            if isinstance(stmt.rvalue, TempNode) and stmt.rvalue.no_rhs:
                stmt.rvalue = EllipsisExpr()


def _extract_field_factory_from_annotation(stmt: object) -> str | None:
    """Return the canonical factory name in a field such as ``price: Float()``.

    Returns ``None`` when the annotation names no known factory. The name comes
    from the note mypy's parser attaches to the annotation.
    """
    if not isinstance(stmt, AssignmentStmt):
        return None

    raw_type = stmt.type
    if not isinstance(raw_type, RawExpressionType):
        return None
    if raw_type.note is None:
        return None

    match = _NOTE_FIELD_RE.search(raw_type.note)
    if match is None:
        return None

    short_name = match.group(1)
    return _SHORT_NAME_TO_CANONICAL.get(short_name)


def _synthesize_init(
    ctx: ClassDefContext,
    decorator_name: str,
    *,
    add_id: bool = True,
    rebuilt: bool = False,
) -> None:
    """Add an ``__init__`` built from the field declarations of the class.

    An aggregate, entity or projection gets no ``id`` keyword unless it declares
    one when ``add_id`` is false, when it marks another field as its identifier,
    or when its decorator call skips the automatic ``id``. ``rebuilt`` is
    described in ``_body_declares_identifier``. A keyword is required when
    ``_required_field_names`` returns its name, or when a parent's generated
    ``__init__`` requires it and the class does not redeclare it. A parent that has
    no ``__init__`` yet when this runs adds no keywords. A class with an element
    decorator requires none.

    Mypy does not support ``@dataclass_transform()`` on instance methods, so a class
    registered with a decorator such as ``@domain.aggregate`` gets no ``__init__``
    from it.
    """
    if decorator_name not in _INIT_SYNTHESIS_DECORATORS:
        return

    info: TypeInfo = ctx.cls.info

    # dmypy then builds this ``__init__`` again when a parent's fields change.
    for parent in _user_parents(info):
        ctx.api.add_plugin_dependency(make_wildcard_trigger(parent.fullname))

    if _declares_own_init(ctx, info):
        return

    fields = _factory_fields(ctx)
    _add_annotation_only_fields(ctx, fields)
    _add_plain_annotation_fields(ctx, fields)
    # An ``init=False`` field in the class body is no keyword. Its name joins
    # ``own_names`` below, so a parent's keyword of that name is dropped too.
    excluded = _init_false_field_names(ctx)
    fields = [field for field in fields if field[0] not in excluded]

    # Fields declared on decorated parent elements, unless redeclared here.
    inherited: list[tuple[str, Type]] = []
    parent_init = _nearest_parent_init(info)
    if parent_init is not None:
        parent, init_sym = parent_init
        if not _is_generated_init(parent, init_sym):
            # A hand-written parent __init__ is the one that runs. Without an
            # __init__ of its own, the class would get one from mypy's
            # dataclass transform on its base, built from its fields alone.
            info.names["__init__"] = SymbolTableNode(MDEF, init_sym.node)
            return
        inherited, inherited_excluded = _generated_init_keywords(info)
        excluded |= inherited_excluded - {name for name, _ in fields}
    own_names = {name for name, _ in fields} | excluded
    fields = [
        (name, field_type) for name, field_type in inherited if name not in own_names
    ] + fields

    # mypy ignores the dataclass transform on an element decorator.
    required: set[str] = set()
    if not _has_element_decorator(ctx):
        inherited_required = _generated_init_required_names(info) - own_names
        required = _required_field_names(ctx) | inherited_required

    id_added = "id" not in own_names and _parent_id_is_added(info)
    if (
        add_id
        and decorator_name in _AUTO_ID_DECORATORS
        and not _body_declares_identifier(ctx, rebuilt=rebuilt)
        and not _decorator_skips_auto_id(ctx)
    ):
        has_id = "id" in excluded or any(f[0] == "id" for f in fields)
        if not has_id:
            with contextlib.suppress(KeyError, AssertionError):
                fields.append(("id", ctx.api.named_type("builtins.str", [])))
                id_added = True
    if id_added:
        # Last, so mypy reports a positional argument as it does without the
        # plugin. An inherited one comes before the fields of the class.
        fields.sort(key=lambda field: field[0] == "id")

    # A subclass reads these for the keywords it inherits.
    metadata = info.metadata.setdefault(_METADATA_KEY, {})
    metadata[_INIT_FALSE_NAMES] = sorted(excluded)
    metadata[_ID_ADDED] = id_added
    _install_synthesized_init(ctx, info, fields, required)


def _field_statements(block: Block) -> Iterator[Statement]:
    """Yield each statement of a class body, including those inside an ``if``.

    Leaves out a branch that mypy finds unreachable, such as one for another
    Python version. mypy's dataclass transform reads the same statements.
    """
    for stmt in block.body:
        if not isinstance(stmt, IfStmt):
            yield stmt
            continue
        branches = [*stmt.body, *([stmt.else_body] if stmt.else_body else [])]
        for branch in branches:
            if not branch.is_unreachable:
                yield from _field_statements(branch)


def _has_element_decorator(ctx: ClassDefContext) -> bool:
    return any(
        _extract_decorator_name_from_expr(decorator) is not None
        for decorator in ctx.cls.decorators
    )


def _required_field_names(ctx: ClassDefContext) -> set[str]:
    """Return the names the class body annotates with a type and gives no default.

    Each has no value, or a ``field()`` call with neither ``default`` nor
    ``default_factory``. A name annotated with a factory call, such as
    ``note: String()``, is left out. The result can hold a name that is no
    constructor keyword, such as a ``field(init=False)`` name.
    """
    calls_without_default = {
        id(call)
        for _, call in _field_calls(ctx)
        if not {"default", "default_factory"} & set(call.arg_names)
    }
    required: set[str] = set()
    for stmt in _field_statements(ctx.cls.defs):
        if (
            not isinstance(stmt, AssignmentStmt)
            or len(stmt.lvalues) != 1
            or not isinstance(stmt.lvalues[0], NameExpr)
        ):
            continue
        name = stmt.lvalues[0].name
        annotated = stmt.unanalyzed_type is not None and not isinstance(
            stmt.unanalyzed_type, RawExpressionType
        )
        no_value = isinstance(stmt.rvalue, TempNode) and stmt.rvalue.no_rhs
        if annotated and (no_value or id(stmt.rvalue) in calls_without_default):
            required.add(name)
        else:
            # A later statement for the same name replaces the earlier one.
            required.discard(name)
    return required


def _init_false_field_names(ctx: ClassDefContext) -> set[str]:
    """Return the names declared in the class body as ``field(..., init=False)``.

    A non-literal ``init`` keeps the field, because the plugin cannot evaluate it.
    """
    return {
        name
        for name, call in _field_calls(ctx)
        if not _get_call_kwarg_bool(call, "init", default=True)
    }


def _field_calls(ctx: ClassDefContext) -> Iterator[tuple[str, CallExpr]]:
    """Yield the name and the call of each ``field()`` declaration in the class body."""
    # Python evaluates each right-hand side before binding its target, so a
    # call sees only the class names bound by the statements above it.
    class_names: set[str] = set()
    for stmt in _field_statements(ctx.cls.defs):
        if (
            isinstance(stmt, AssignmentStmt)
            and len(stmt.lvalues) == 1
            and isinstance(stmt.lvalues[0], NameExpr)
            and isinstance(stmt.rvalue, CallExpr)
            and _is_field_function(ctx, stmt.rvalue.callee, class_names)
        ):
            yield stmt.lvalues[0].name, stmt.rvalue
        class_names |= _statement_bindings(stmt)


def _statement_bindings(stmt: Statement) -> set[str]:
    """Return the names a class-body statement binds at runtime."""
    if isinstance(stmt, AssignmentStmt):
        # A bare annotation such as ``field: Any`` binds nothing.
        if isinstance(stmt.rvalue, TempNode) and stmt.rvalue.no_rhs:
            return set()
        return {lv.name for lv in stmt.lvalues if isinstance(lv, NameExpr)}
    if isinstance(stmt, (FuncDef, Decorator, OverloadedFuncDef, ClassDef)):
        return {stmt.name}
    if isinstance(stmt, Import):
        return {alias or name.split(".")[0] for name, alias in stmt.ids}
    if isinstance(stmt, ImportFrom):
        return {alias or name for name, alias in stmt.names}
    return set()


def _is_field_function(
    ctx: ClassDefContext, callee: Expression, class_names: set[str]
) -> bool:
    """Tell whether *callee* names Protean's ``field()``, under any import.

    Resolves the written name, so a user's own function named ``field`` does
    not count, nor does a callee whose first name is in *class_names*.
    """
    root = callee
    members: list[str] = []
    while isinstance(root, MemberExpr):
        members.insert(0, root.name)
        root = root.expr
    # The class body is not analyzed yet, so its own bindings are not in the
    # scope that ``lookup_qualified`` reads.
    if not isinstance(root, NameExpr) or root.name in class_names:
        return False
    written = ".".join([root.name, *members])
    sym = ctx.api.lookup_qualified(written, callee, suppress_errors=True)
    return (
        sym is not None
        and sym.node is not None
        and sym.node.fullname == _FIELD_FUNCTION_FULLNAME
    )


def _declares_own_init(ctx: ClassDefContext, info: TypeInfo) -> bool:
    """Return whether the class itself, not a parent, defines ``__init__``.

    An ``__init__`` this plugin built on an earlier pass does not count.
    """
    synthesized = _synthesized_init_node(ctx)
    # The class body is not analyzed yet when this hook runs, so an ``__init__``
    # written in it shows up only as a statement, not in ``info.names``.
    if any(
        isinstance(stmt, (FuncDef, Decorator, OverloadedFuncDef))
        and stmt.name == "__init__"
        and stmt is not synthesized
        for stmt in ctx.cls.defs.body
    ):
        return True
    if "__init__" in info.names:
        existing = info.names["__init__"]
        # An ``__init__`` inherited from a parent is recorded on the parent's info.
        if (
            existing.node
            and existing.node is not synthesized
            and getattr(existing.node, "info", None) is info
        ):
            return True
    return False


def _synthesized_init_node(ctx: ClassDefContext) -> FuncDef | None:
    """Return the ``__init__`` this plugin built for the class on an earlier pass.

    mypy runs the hook again on a class it defers, for example in an import
    cycle, and the ``__init__`` is rebuilt from what that pass resolves.
    """
    # dmypy discards the ``TypeInfo`` and its metadata before it runs the hook
    # again, and keeps the class body. Python allows no ``def`` on the line of
    # its class statement, so the line tells this ``__init__`` from a written one.
    return next(
        (
            stmt
            for stmt in ctx.cls.defs.body
            if isinstance(stmt, FuncDef)
            and stmt.name == "__init__"
            and stmt.line == ctx.cls.line
        ),
        None,
    )


def _factory_fields(ctx: ClassDefContext) -> list[tuple[str, Type]]:
    """Return ``(name, type)`` for each ``name = FieldFactory(...)`` in the class body."""
    fields: list[tuple[str, Type]] = []
    for stmt in _field_statements(ctx.cls.defs):
        field = _factory_field(ctx, stmt)
        if field is not None:
            fields.append(field)
    return fields


def _factory_field(ctx: ClassDefContext, stmt: Statement) -> tuple[str, Type] | None:
    """Return ``(name, type)`` when *stmt* assigns a known field factory, else ``None``."""
    if not isinstance(stmt, AssignmentStmt):
        return None
    if len(stmt.lvalues) != 1:
        return None
    lvalue = stmt.lvalues[0]
    if not isinstance(lvalue, NameExpr):
        return None

    field_name = lvalue.name
    if field_name.startswith("_"):
        return None

    rvalue = stmt.rvalue
    if not isinstance(rvalue, CallExpr):
        return None

    callee = rvalue.callee
    callee_fullname = _field_factory_fullname(callee)

    if _DEBUG:
        print(
            f"[protean-mypy-debug]   {field_name}: callee={type(callee).__name__}, "
            f"fullname={callee_fullname}",
            file=sys.stderr,
        )

    if callee_fullname is None:
        return None

    field_type = _resolve_field_type_for_init(ctx, callee_fullname, rvalue)
    if field_type is None:
        return None
    return field_name, field_type


def _field_factory_fullname(callee: Expression) -> str | None:
    """Return the canonical fullname of a field factory call's callee, if known."""
    callee_fullname: str | None = None
    if (isinstance(callee, RefExpr) and callee.fullname) or isinstance(
        callee, MemberExpr
    ):
        callee_fullname = callee.fullname

    # The fullname may not be resolved at MRO time.
    if callee_fullname is None and isinstance(callee, NameExpr):
        callee_fullname = _SHORT_NAME_TO_CANONICAL.get(callee.name)
    return callee_fullname


def _add_annotation_only_fields(
    ctx: ClassDefContext, fields: list[tuple[str, Type]]
) -> None:
    """Append annotation-only fields such as ``name: String()`` to *fields*."""
    # Mypy rejected the call in the annotation at parse time and kept no Python
    # type, so the keyword is typed ``Any``.
    for stmt in _field_statements(ctx.cls.defs):
        if not _is_rejected_field_annotation(stmt):
            continue
        assert isinstance(stmt, AssignmentStmt)
        lvalue = stmt.lvalues[0]
        assert isinstance(lvalue, NameExpr)
        field_name = lvalue.name
        if field_name.startswith("_") or any(f[0] == field_name for f in fields):
            continue
        fields.append((field_name, AnyType(TypeOfAny.special_form)))

        if _DEBUG:
            print(
                f"[protean-mypy-debug]   {field_name}: annotation-only",
                file=sys.stderr,
            )


def _add_plain_annotation_fields(
    ctx: ClassDefContext, fields: list[tuple[str, Type]]
) -> None:
    """Append plain-annotation fields such as ``note: str`` to *fields*."""
    # Plain annotations are pydantic fields at runtime. Mypy has not analyzed
    # their types when this hook runs. The plugin passes the annotation as
    # written (``unanalyzed_type``), and mypy analyzes it with the rest of the
    # ``__init__`` signature, which sits in the class body. Semantic analysis
    # can fill ``type`` in for an unannotated literal.
    for stmt in _field_statements(ctx.cls.defs):
        if (
            not isinstance(stmt, AssignmentStmt)
            or len(stmt.lvalues) != 1
            or not isinstance(stmt.lvalues[0], NameExpr)
            or stmt.unanalyzed_type is None
            or isinstance(stmt.unanalyzed_type, RawExpressionType)
        ):
            continue
        field_name = stmt.lvalues[0].name
        if field_name.startswith("_") or any(f[0] == field_name for f in fields):
            continue
        if _is_class_var(ctx, stmt.unanalyzed_type):
            continue
        fields.append((field_name, stmt.unanalyzed_type))


def _install_synthesized_init(
    ctx: ClassDefContext,
    info: TypeInfo,
    fields: list[tuple[str, Type]],
    required: set[str],
) -> None:
    """Add an ``__init__`` taking every field as a keyword to *info*.

    A keyword is optional unless *required* names it.
    """
    # Even with no fields, the ``__init__`` makes an unknown keyword an error. A
    # subclass also reads the parent's fields from it.
    self_type = ctx.api.named_type(info.fullname, [])

    args: list[Argument] = [Argument(Var("self", self_type), self_type, None, ARG_POS)]
    arg_names: list[str] = ["self"]
    arg_kinds: list[ArgKind] = [ARG_POS]
    arg_types: list[Type] = [self_type]

    for field_name, field_type in fields:
        var = Var(field_name, field_type)
        kind = ARG_NAMED if field_name in required else ARG_NAMED_OPT
        args.append(Argument(var, field_type, None, kind))
        arg_names.append(field_name)
        arg_kinds.append(kind)
        arg_types.append(field_type)

    ret_type = NoneType()
    signature = CallableType(
        arg_types=arg_types,
        arg_kinds=arg_kinds,
        arg_names=arg_names,
        ret_type=ret_type,
        fallback=ctx.api.named_type("builtins.function", []),
    )

    # Passed here, the signature is also the ``unanalyzed_type`` that dmypy
    # restores when it rechecks the function.
    func = FuncDef("__init__", args, Block([PassStmt()]), signature)
    func.info = info
    func._fullname = f"{info.fullname}.__init__"
    func.is_class = False
    func.is_static = False
    func.set_line(ctx.cls)

    previous = _synthesized_init_node(ctx)
    if previous is not None:
        ctx.cls.defs.body = [stmt for stmt in ctx.cls.defs.body if stmt is not previous]
    info.names["__init__"] = SymbolTableNode(MDEF, func)
    # dmypy merges a rechecked module into the old tree and repoints only the
    # nodes it finds in the tree. Outside the class body, ``func.info`` would
    # keep the discarded ``TypeInfo`` and crash the recheck.
    ctx.cls.defs.body.append(func)
    # Saved in mypy's cache with the class, so a subclass checked in a later
    # run can still tell this __init__ from a hand-written one.
    info.metadata.setdefault(_METADATA_KEY, {})[_SYNTHESIZED_INIT] = True

    if _DEBUG:
        field_desc = ", ".join(f"{n}: {t}" for n, t in fields)
        print(
            f"[protean-mypy-debug] synthesized __init__ for "
            f"{info.fullname}: ({field_desc})",
            file=sys.stderr,
        )


def _is_class_var(ctx: ClassDefContext, annotation: Type) -> bool:
    """Tell whether an unanalyzed annotation is ``ClassVar``, under any name.

    Resolves the written name the way mypy's semantic analyzer does, so an
    alias such as ``from typing import ClassVar as CV`` counts.
    """
    if not isinstance(annotation, UnboundType):
        return False
    sym = ctx.api.lookup_qualified(annotation.name, annotation, suppress_errors=True)
    if sym is None or sym.node is None:
        return False
    return sym.node.fullname in ("typing.ClassVar", "typing_extensions.ClassVar")


def _user_parents(info: TypeInfo) -> Iterator[TypeInfo]:
    """Yield each parent of the class that comes before the framework classes."""
    for entry in info.mro[1:]:
        if entry.fullname.startswith(_FRAMEWORK_PREFIXES):
            break
        yield entry


def _nearest_parent_init(info: TypeInfo) -> tuple[TypeInfo, SymbolTableNode] | None:
    """Return the nearest parent below the framework classes defining ``__init__``."""
    for entry in _user_parents(info):
        sym = entry.names.get("__init__")
        if sym is not None:
            return entry, sym
    return None


def _is_generated_init(parent: TypeInfo, init_sym: SymbolTableNode) -> bool:
    """Tell whether a parent's ``__init__`` was built from its fields.

    This plugin flags its own ``__init__`` in the parent's metadata. mypy's
    dataclass transform builds one for a class that subclasses a Protean base
    without a decorator, and marks the symbol ``plugin_generated``. mypy keeps
    both in its cache, so a parent loaded from the cache is told apart from
    one with a hand-written ``__init__`` too.
    """
    return init_sym.plugin_generated or bool(
        parent.metadata.get(_METADATA_KEY, {}).get(_SYNTHESIZED_INIT)
    )


def _generated_init_keywords(
    info: TypeInfo,
) -> tuple[list[tuple[str, Type]], set[str]]:
    """Return the keywords of every parent ``__init__`` built from fields.

    Walks the MRO below the framework classes, so a class with two parents
    takes the fields of both. The nearest parent that declares a name decides
    it: it gives the keyword its type, or, with ``init=False``, drops it. The
    second item holds the dropped names.
    """
    keywords: dict[str, Type] = {}
    excluded: set[str] = set()
    for entry, init_sym in _generated_parent_inits(info):
        dropped = entry.metadata.get(_METADATA_KEY, {}).get(_INIT_FALSE_NAMES, [])
        excluded.update(name for name in dropped if name not in keywords)
        for name, arg_type in _init_keywords(init_sym):
            if name not in excluded:
                keywords.setdefault(name, arg_type)
    return list(keywords.items()), excluded


def _parent_id_is_added(info: TypeInfo) -> bool:
    """Tell whether the ``id`` keyword a class inherits is one the plugin added.

    The nearest parent whose ``__init__`` takes an ``id`` decides it.
    """
    for entry, init_sym in _generated_parent_inits(info):
        if any(name == "id" for name, _ in _init_keywords(init_sym)):
            return bool(entry.metadata.get(_METADATA_KEY, {}).get(_ID_ADDED))
    return False


def _generated_init_required_names(info: TypeInfo) -> set[str]:
    """Return the keywords the caller must pass to a parent ``__init__`` built from fields.

    The nearest parent whose ``__init__`` takes a keyword decides it, as at runtime.
    """
    seen: set[str] = set()
    required: set[str] = set()
    for _, init_sym in _generated_parent_inits(info):
        signature = _init_signature(init_sym)
        if signature is None:
            continue
        for name, kind in zip(signature.arg_names, signature.arg_kinds, strict=True):
            if name is not None and name not in seen:
                seen.add(name)
                if kind == ARG_NAMED:
                    required.add(name)
    return required


def _generated_parent_inits(
    info: TypeInfo,
) -> Iterator[tuple[TypeInfo, SymbolTableNode]]:
    """Yield each parent below the framework classes with an ``__init__`` built from fields."""
    for entry in _user_parents(info):
        init_sym = entry.names.get("__init__")
        if init_sym is not None and _is_generated_init(entry, init_sym):
            yield entry, init_sym


def _init_signature(init_sym: SymbolTableNode) -> CallableType | None:
    signature = init_sym.node.type if isinstance(init_sym.node, FuncDef) else None
    return signature if isinstance(signature, CallableType) else None


def _init_keywords(init_sym: SymbolTableNode) -> list[tuple[str, Type]]:
    """Return the keywords of an ``__init__`` built from fields."""
    signature = _init_signature(init_sym)
    if signature is None:
        return []
    return [
        (name, arg_type)
        for name, arg_type in zip(
            signature.arg_names[1:], signature.arg_types[1:], strict=True
        )
        if name is not None
    ]


def _resolve_field_type_for_init(
    ctx: ClassDefContext, callee_fullname: str, rvalue: CallExpr
) -> Type | None:
    """Return the ``__init__`` parameter type for a field factory call.

    Returns ``None`` when the callee is not a known field factory.
    """
    type_fqn = FIELD_TYPE_MAP.get(callee_fullname)
    if type_fqn is None:
        canonical = _REEXPORT_MAP.get(callee_fullname)
        if canonical is not None:
            type_fqn = FIELD_TYPE_MAP.get(canonical)

    if type_fqn is not None:
        return _simple_field_init_type(ctx, callee_fullname, rvalue, type_fqn)

    # Check association and custom fields. Both take their target class as the
    # first argument, and that reference may not be resolved at MRO time, so the
    # __init__ parameter is Any. The attribute's own type still comes from the
    # function hook, which runs after name resolution.
    if (
        _resolve_association_fullname(callee_fullname) is not None
        or _resolve_custom_fullname(callee_fullname) is not None
    ):
        return AnyType(TypeOfAny.special_form)

    return None


def _simple_field_init_type(
    ctx: ClassDefContext, callee_fullname: str, rvalue: CallExpr, type_fqn: str
) -> Type | None:
    """Return the ``__init__`` parameter type for a simple field typed *type_fqn*.

    Returns ``None`` when mypy cannot build the type.
    """
    any_type = AnyType(TypeOfAny.special_form)
    if type_fqn == "builtins.list":
        try:
            return ctx.api.named_type("builtins.list", [any_type])
        except (KeyError, AssertionError):
            return None
    if type_fqn == "builtins.dict":
        try:
            str_type = ctx.api.named_type("builtins.str", [])
            return ctx.api.named_type("builtins.dict", [str_type, any_type])
        except (KeyError, AssertionError):
            return None

    try:
        base_type = ctx.api.named_type(type_fqn, [])
    except (KeyError, AssertionError):
        return None

    if _field_may_be_none(callee_fullname, rvalue):
        return UnionType([base_type, NoneType()])
    return base_type


def _field_may_be_none(callee_fullname: str, rvalue: CallExpr) -> bool:
    is_required = _get_call_kwarg_bool(rvalue, "required", default=False)
    is_identifier = _get_call_kwarg_bool(rvalue, "identifier", default=False)
    has_default = _has_call_default(rvalue)
    has_implicit_default = callee_fullname in _FIELDS_WITH_IMPLICIT_DEFAULT or (
        _REEXPORT_MAP.get(callee_fullname, "") in _FIELDS_WITH_IMPLICIT_DEFAULT
    )
    return (
        not is_required
        and not has_default
        and not is_identifier
        and not has_implicit_default
    )


def _get_call_kwarg_bool(call: CallExpr, name: str, *, default: bool) -> bool:
    """Return the boolean literal passed as keyword *name*, or *default*."""
    for i, arg_name in enumerate(call.arg_names):
        if arg_name == name and i < len(call.args):
            expr = call.args[i]
            if isinstance(expr, NameExpr):
                if expr.name == "True":
                    return True
                if expr.name == "False":
                    return False
    return default


def _is_none_expr(expr: object) -> bool:
    return isinstance(expr, NameExpr) and expr.name == "None"


def _has_call_default(call: CallExpr) -> bool:
    """Check whether a CallExpr passes a ``default`` other than ``None``.

    ``default=None`` leaves the field's value ``None``, so it is not a default
    that makes the field non-optional.
    """
    return any(
        name == "default" and not _is_none_expr(arg)
        for name, arg in zip(call.arg_names, call.args, strict=True)
    )


def _synthesize_has_many_methods(ctx: ClassDefContext) -> None:
    """Declare the methods Protean attaches at runtime to each ``HasMany`` field.

    Covers both ``items = HasMany(OrderItem)`` and ``items: HasMany(OrderItem)``.
    """
    info: TypeInfo = ctx.cls.info
    any_type = AnyType(TypeOfAny.special_form)
    none_type = NoneType()

    has_many_fields: list[str] = []
    for stmt in ctx.cls.defs.body:
        field_name = _has_many_field_name(stmt)
        if field_name is not None:
            has_many_fields.append(field_name)

    for field_name in has_many_fields:
        for prefix in ("add_", "remove_"):
            _add_synthesized_method(
                ctx, f"{prefix}{field_name}", [("items", any_type)], none_type
            )
        for prefix in ("get_one_from_", "filter_"):
            _add_synthesized_method(ctx, f"{prefix}{field_name}", [], any_type)

    if _DEBUG and has_many_fields:
        has_many_methods = [
            n
            for n in info.names
            if n.startswith(("add_", "remove_", "get_one_from_", "filter_"))
        ]
        print(
            f"[protean-mypy-debug] synthesized HasMany methods for "
            f"{info.fullname}: {has_many_methods}",
            file=sys.stderr,
        )


def _has_many_field_name(stmt: Statement) -> str | None:
    """Return the field name when *stmt* declares a ``HasMany`` field, else ``None``."""
    if not isinstance(stmt, AssignmentStmt):
        return None
    if len(stmt.lvalues) != 1:
        return None
    lvalue = stmt.lvalues[0]
    if not isinstance(lvalue, NameExpr):
        return None

    rvalue = stmt.rvalue
    if isinstance(rvalue, CallExpr):
        callee_fullname = _field_factory_fullname(rvalue.callee)
        if callee_fullname is not None and _is_has_many(callee_fullname):
            return lvalue.name

    annotation_fqn = _extract_field_factory_from_annotation(stmt)
    if annotation_fqn is not None and _is_has_many(annotation_fqn):
        return lvalue.name
    return None


def _is_has_many(fullname: str) -> bool:
    """Return whether *fullname* names the ``HasMany`` association factory."""
    resolved = _resolve_association_fullname(fullname)
    return resolved is not None and _ASSOCIATION_FIELD_NAMES.get(resolved) == "has_many"


def _add_synthesized_method(
    ctx: ClassDefContext,
    method_name: str,
    params: list[tuple[str, Type]],
    ret_type: Type,
) -> None:
    """Add ``method_name(self, <params>) -> ret_type`` unless the class already has it.

    Each of *params* is a positional ``(name, type)`` pair after ``self``.
    """
    info: TypeInfo = ctx.cls.info
    if method_name in info.names:
        return

    self_type = ctx.api.named_type(info.fullname, [])
    args = [Argument(Var("self", self_type), self_type, None, ARG_POS)]
    args += [Argument(Var(name, typ), typ, None, ARG_POS) for name, typ in params]
    sig = CallableType(
        arg_types=[self_type, *(typ for _, typ in params)],
        arg_kinds=[ARG_POS] * (len(params) + 1),
        arg_names=["self", *(name for name, _ in params)],
        ret_type=ret_type,
        fallback=ctx.api.named_type("builtins.function", []),
    )
    func = FuncDef(method_name, args, Block([PassStmt()]))
    func.info = info
    func.type = sig
    func._fullname = f"{info.fullname}.{method_name}"
    info.names[method_name] = SymbolTableNode(MDEF, func)


def _extract_first_arg_type(ctx: FunctionContext) -> MypyType | None:
    """Return the class named by a factory's first positional argument.

    ``HasOne(OrderItem)``, ``ValueObject(Address)`` and ``Custom(Color)`` all
    take the target class there. Returns ``None`` when the argument is missing or
    unresolvable (a forward-reference string, for instance).
    """
    if not ctx.args or not ctx.args[0]:
        return None

    first_arg_type: MypyType = ctx.arg_types[0][0]

    target_type: MypyType | None = None
    if isinstance(first_arg_type, TypeType):
        target_type = first_arg_type.item
    elif isinstance(first_arg_type, CallableType) and isinstance(
        first_arg_type.ret_type, Instance
    ):
        # ``@dataclass_transform`` makes a class appear as a callable that
        # returns the instance type.
        target_type = first_arg_type.ret_type
    elif (
        isinstance(first_arg_type, Instance)
        and first_arg_type.type.fullname == "builtins.type"
        and first_arg_type.args
    ):
        target_type = first_arg_type.args[0]

    if target_type is None or isinstance(target_type, AnyType):
        return None
    return target_type


def _first_arg_is_str(ctx: FunctionContext) -> bool:
    """Tell whether the factory's first positional argument is a string literal."""
    return bool(ctx.args and ctx.args[0]) and isinstance(ctx.args[0][0], StrExpr)


def _custom_field_hook(ctx: FunctionContext) -> Type:
    """Override the return type of the ``Custom`` field factory.

    ``Custom(Color)`` is ``Color | None`` and ``Custom(Color, required=True)`` is
    ``Color``, matching what the field resolves to at runtime.
    """
    target_type = _extract_first_arg_type(ctx)
    if target_type is None:
        return ctx.default_return_type

    is_required = _get_kwarg_bool(ctx, "required", default=False)
    is_identifier = _get_kwarg_bool(ctx, "identifier", default=False)
    has_default = _has_default(ctx)

    if not is_required and not has_default and not is_identifier:
        return UnionType([target_type, NoneType()])
    return target_type


def _association_field_hook(ctx: FunctionContext, kind: str) -> Type:
    """Override the return type of an association or embedded field factory.

    ``HasOne(X)`` gives ``X | None`` and ``HasMany(X)`` gives ``list[X]``.
    ``ValueObject(X)`` and ``Reference(X)`` give ``X | None``, or ``X`` when the
    call passes ``required=True`` or ``identifier=True``. When the target class
    cannot be resolved, such as a forward-reference string, the hook falls back to
    the default return type.
    """
    target_type = _extract_first_arg_type(ctx)
    if target_type is None:
        if _first_arg_is_str(ctx):
            # A target named by string (``Reference("Order")``) is resolved
            # by the domain at runtime. Any lets an annotation such as
            # ``order: Order | None = Reference("Order")`` state the type.
            return AnyType(TypeOfAny.special_form)
        return ctx.default_return_type

    if kind == "has_many":
        return ctx.api.named_generic_type("builtins.list", [target_type])

    if kind in _NULLABILITY_FROM_KWARGS_KINDS and (
        _get_kwarg_bool(ctx, "required", default=False)
        or _get_kwarg_bool(ctx, "identifier", default=False)
    ):
        return target_type

    return UnionType([target_type, NoneType()])


def _field_type_analyze_hook(ctx: AnalyzeTypeContext, type_fqn: str) -> Type:
    """Return the Python type for a field factory used as an annotation."""
    any_type = AnyType(TypeOfAny.special_form)
    if type_fqn == "builtins.list":
        return ctx.api.named_type("builtins.list", [any_type])
    if type_fqn == "builtins.dict":
        str_type = ctx.api.named_type("builtins.str", [])
        return ctx.api.named_type("builtins.dict", [str_type, any_type])
    return ctx.api.named_type(type_fqn, [])


def _field_factory_hook(
    ctx: FunctionContext,
    type_fqn: str,
    has_implicit_default: bool,
) -> Type:
    """Return the Python type of a field factory call, in place of ``FieldSpec``."""
    any_type = AnyType(TypeOfAny.special_form)
    if type_fqn == "builtins.list":
        try:
            return ctx.api.named_generic_type("builtins.list", [any_type])
        except (KeyError, AssertionError):
            return ctx.default_return_type
    if type_fqn == "builtins.dict":
        try:
            str_type = ctx.api.named_generic_type("builtins.str", [])
            return ctx.api.named_generic_type("builtins.dict", [str_type, any_type])
        except (KeyError, AssertionError):
            return ctx.default_return_type

    try:
        base_type = ctx.api.named_generic_type(type_fqn, [])
    except (KeyError, AssertionError):
        return ctx.default_return_type

    # ``FieldSpec`` makes a field optional at runtime under the same rule.
    is_required = _get_kwarg_bool(ctx, "required", default=False)
    is_identifier = _get_kwarg_bool(ctx, "identifier", default=False)
    has_default = has_implicit_default or _has_default(ctx)

    if not is_required and not has_default and not is_identifier:
        return UnionType([base_type, NoneType()])

    return base_type


def _get_kwarg_bool(ctx: FunctionContext, name: str, *, default: bool) -> bool:
    """Return the boolean literal passed as keyword *name*, or *default*.

    ``ctx.arg_names`` holds one list per formal parameter, with the names of the
    arguments bound to it. A ``**kwargs`` parameter collects every extra keyword.
    """
    for i, formal_names in enumerate(ctx.arg_names):
        for j, arg_name in enumerate(formal_names):
            if arg_name == name:
                return _bool_literal(ctx.args[i][j], default=default)
    return default


def _bool_literal(expr: Expression, *, default: bool) -> bool:
    """Return the value of a ``True``/``False`` literal, or *default* for anything else."""
    if isinstance(expr, NameExpr):
        if expr.name == "True":
            return True
        if expr.name == "False":
            return False
    return default


def _has_default(ctx: FunctionContext) -> bool:
    """Check whether the call passes a ``default`` other than ``None``."""
    for i, formal_names in enumerate(ctx.arg_names):
        for j, arg_name in enumerate(formal_names):
            if arg_name == "default" and not _is_none_expr(ctx.args[i][j]):
                return True
    return False


def plugin(version: str) -> type[Plugin]:
    """Return the plugin class for mypy to load."""
    return ProteanPlugin
