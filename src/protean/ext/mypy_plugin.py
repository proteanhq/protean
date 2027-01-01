"""Mypy plugin that adds optional checks to Protean element classes.

mypy reads the fields and the constructor of an element with no plugin. The plugin
types what the annotations do not show, such as the ``id`` that Protean adds.

Enable it in the mypy configuration::

    [mypy]
    plugins = protean.ext.mypy_plugin
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, override

from mypy.defaults import USER_CONFIG_FILES
from mypy.errorcodes import ATTR_DEFINED, MISC
from mypy.messages import format_type
from mypy.nodes import (
    ARG_NAMED,
    MDEF,
    CallExpr,
    Expression,
    ExpressionStmt,
    Import,
    ImportAll,
    ImportFrom,
    MemberExpr,
    MypyFile,
    NameExpr,
    Statement,
    SymbolTableNode,
    TempNode,
    TypeInfo,
    Var,
)
from mypy.options import Options
from mypy.plugin import (
    AnalyzeTypeContext,
    AttributeContext,
    ClassDefContext,
    FunctionSigContext,
    MethodSigContext,
    Plugin,
    ReportConfigContext,
)
from mypy.types import (
    AnyType,
    FunctionLike,
    Instance,
    Type,
    TypeOfAny,
    TypeType,
    get_proper_type,
)

from protean.ext._mypy_fields import (
    SHARED_FIELD_FULLNAME,
    add_statement,
    any_value,
    auto_call,
    body_statements,
    check_auto_annotation,
    declared_fields,
    remove_added_statements,
    reset_metadata,
    start_typing,
    type_field,
)
from protean.ext._mypy_identity import DomainIdentity, read_domain_identity
from protean.ext._mypy_links import (
    identifier_name,
    is_child_kind,
    link_children,
    link_to_parents,
    record_children,
    record_identifier,
)
from protean.ext._mypy_nominal import (
    add_nominal_classes,
    holds_another_shared_type,
    shared_type_hook,
)
from protean.ext._mypy_parents import ParentModules
from protean.utils import IdentityType

# The kind of element that each framework base declares.
_BASE_KINDS: dict[str, str] = {
    "protean.core.aggregate.Aggregate": "aggregate",
    "protean.core.entity.Entity": "entity",
    "protean.core.value_object.ValueObject": "value_object",
    "protean.core.command.Command": "command",
    "protean.core.event.Event": "event",
    "protean.core.domain_service.DomainService": "domain_service",
    "protean.core.command_handler.CommandHandler": "command_handler",
    "protean.core.event_handler.EventHandler": "event_handler",
    "protean.core.application_service.ApplicationService": "application_service",
    "protean.core.subscriber.Subscriber": "subscriber",
    "protean.core.projection.Projection": "projection",
    "protean.core.projector.Projector": "projector",
    "protean.core.query.Query": "query",
    "protean.core.query_handler.QueryHandler": "query_handler",
    "protean.core.upcaster.Upcaster": "upcaster",
    "protean.core.process_manager.ProcessManager": "process_manager",
    "protean.core.repository.Repository": "repository",
    "protean.core.event_sourced_repository.EventSourcedRepository": "event_sourced_repository",
    "protean.core.database_model.DatabaseModel": "database_model",
}

_BASE_CLASS_FQNS: frozenset[str] = frozenset(_BASE_KINDS)

# Elements of these kinds get an ``id`` field at runtime.
_AUTO_ID_KINDS: set[str] = {"aggregate", "entity", "projection"}

# The bases whose metaclass extends Pydantic's ``ModelMetaclass``. mypy checks the
# class keywords of the other Protean bases itself.
_PYDANTIC_BASE_FQNS: frozenset[str] = frozenset(
    {
        "protean.core.aggregate.Aggregate",
        "protean.core.entity.Entity",
        "protean.core.value_object.ValueObject",
        "protean.core.command.Command",
        "protean.core.event.Event",
        "protean.core.query.Query",
        "protean.core.projection.Projection",
        "protean.core.process_manager.ProcessManager",
    }
)

# The metaclasses whose classes mypy's own ``check_init_subclass`` checks.
_INIT_SUBCLASS_CHECKED_METACLASSES = ("builtins.type", "abc.ABCMeta")

_IDENTITY_CLASSES = {
    IdentityType.STRING: "builtins.str",
    IdentityType.INTEGER: "builtins.int",
    IdentityType.UUID: "uuid.UUID",
}

# The priority mypy gives an import at the top of a module.
_DEPENDENCY_PRIORITY = 10


class ProteanPlugin(Plugin):
    """Adds the checks of Protean element classes that mypy does not make itself."""

    def __init__(self, options: Options) -> None:
        super().__init__(options)
        self._root = _project_root(options)
        self._parents = ParentModules(self._root, options)
        self._read_identity: DomainIdentity | None = None
        # The class that carries the report of a config file the loader refuses.
        self._refusal_reported_on: str | None = None

    @property
    def _identity(self) -> DomainIdentity:
        if self._read_identity is None:
            self._read_identity = read_domain_identity(self._root)
        return self._read_identity

    @override
    def get_customize_class_mro_hook(
        self, fullname: str
    ) -> Callable[[ClassDefContext], None] | None:
        """Return the callback that runs before mypy analyses a class body.

        Mypy calls this hook for every class. The callback leaves a class with no
        Protean base as it is.
        """
        return self._start_class

    @override
    def get_base_class_hook(
        self, fullname: str
    ) -> Callable[[ClassDefContext], None] | None:
        """Return the callback that runs after mypy has analysed a class body.

        Mypy calls this hook for each base of every class that has one.
        """
        return self._complete_class

    @override
    def get_type_analyze_hook(
        self, fullname: str
    ) -> Callable[[AnalyzeTypeContext], Type] | None:
        """Return the callback that types an annotation with a shared type."""
        if self._modules is None:
            return None
        symbol = self.lookup_fully_qualified(fullname)
        return shared_type_hook(self._modules, symbol.node if symbol else None)

    @override
    def get_function_signature_hook(
        self, fullname: str
    ) -> Callable[[FunctionSigContext], FunctionLike] | None:
        """Return the callback that checks the shared types passed to a constructor.

        A class inside a function has no name that mypy can look up, so its call
        gets the callback too.
        """
        symbol = self.lookup_fully_qualified(fullname)
        if symbol is None or (
            isinstance(symbol.node, TypeInfo) and _has_fields(symbol.node)
        ):
            return _check_shared_arguments
        return None

    @override
    def get_method_signature_hook(
        self, fullname: str
    ) -> Callable[[MethodSigContext], FunctionLike] | None:
        """Return the callback that checks a shared type assigned to a field."""
        if fullname == f"{SHARED_FIELD_FULLNAME}.__set__":
            return _check_shared_assignment
        return None

    @override
    def get_attribute_hook(
        self, fullname: str
    ) -> Callable[[AttributeContext], Type] | None:
        """Return the callback that reports ``id`` on a class with another identifier."""
        owner, _, name = fullname.rpartition(".")
        if name == "id" and owner in _BASE_CLASS_FQNS:
            return _check_id_access
        return None

    @override
    def get_additional_deps(self, file: MypyFile) -> list[tuple[int, str, int]]:
        """Return the modules that mypy must read before *file*.

        The file of a child entity does not show which module declares its parent.
        """
        modules = self._parent_modules(file.fullname, file.path)
        if not _in_protean(file.fullname) and _imports_protean(file):
            modules.append(SHARED_FIELD_FULLNAME.rpartition(".")[0])
        return [(_DEPENDENCY_PRIORITY, module, -1) for module in modules]

    @override
    def report_config_data(self, ctx: ReportConfigContext) -> Any:
        """Return what the types of a module depend on outside its imports.

        mypy checks a cached module again when the data changes.
        """
        if not ctx.is_check and self._modules is not None:
            add_nominal_classes(self._modules, ctx.id)
        if self._identity.error is not None:
            # A cached module would hide the report of the refused file, so the
            # data never equals the data in the cache.
            return {"refused": ctx.is_check}
        return {
            "identity": self._identity.sources,
            "parents": self._parent_modules(ctx.id, ctx.path),
        }

    def _parent_modules(self, module: str, path: str) -> list[str]:
        if _in_protean(module) or not Path(path).absolute().is_relative_to(self._root):
            return []
        return self._parents.of(module, path)

    def _start_class(self, ctx: ClassDefContext) -> None:
        """Record what the class statement declares, and add its ``id``."""
        info = ctx.cls.info
        kind = _detect_protean_base_class(info)
        if kind is None:
            return
        remove_added_statements(ctx.cls)
        abstract = _get_keyword_bool(ctx.cls.keywords, "abstract") is True
        reset_metadata(info, abstract=abstract)
        identifier = _body_identifier(ctx)
        if identifier is not None:
            record_identifier(info, identifier)
        if kind in _AUTO_ID_KINDS and not _class_form_skips_auto_id(ctx):
            self._maybe_add_id(ctx)
        _check_class_keywords(ctx)

    def _maybe_add_id(self, ctx: ClassDefContext) -> None:
        """Declare ``id`` on a class that declares neither ``id`` nor an identifier.

        ``maybe_inject_auto_id()`` adds the field at runtime.
        """
        info = ctx.cls.info
        # The class body is not analysed yet when this runs, so read its statements.
        if (
            identifier_name(info) is not None
            or _body_declares(ctx, "id")
            or any(
                "id" in entry.names
                for entry in info.mro
                if entry is info or entry.fullname not in _BASE_CLASS_FQNS
            )
        ):
            return
        if info.fullname in _BASE_CLASS_FQNS:
            # A subclass may declare ``id`` with any of the identity types.
            _add_id(info, AnyType(TypeOfAny.special_form))
            return
        id_type = self._identity_type(ctx)
        id_var = _add_id(info, id_type)
        # mypy's dataclass transform reads statements. An annotated one with a
        # value makes ``id`` an optional keyword of the constructor.
        body = ctx.cls.defs
        add_statement(body, len(body.body), id_var, id_type, any_value(), ctx.cls)

    def _identity_type(self, ctx: ClassDefContext) -> Type:
        identity = self._read_identity_for(ctx)
        named = (
            ctx.api.named_type_or_none(_IDENTITY_CLASSES[identity], [])
            if identity
            else None
        )
        return named or AnyType(TypeOfAny.special_form)

    def _read_identity_for(self, ctx: ClassDefContext) -> IdentityType | None:
        """Return the project's identity type, and report a config file the loader refuses.

        The report stands once, on the first class that needs the type. mypy can
        analyse that class again, and drops the report of the earlier pass.
        """
        error = self._identity.error
        fullname = ctx.cls.info.fullname
        if error is not None and self._refusal_reported_on in (None, fullname):
            self._refusal_reported_on = fullname
            ctx.api.fail(
                f"Cannot read the domain's identity_type from {error}",
                ctx.cls,
                serious=True,
                code=MISC,
            )
        return self._identity.identity_type

    def _complete_class(self, ctx: ClassDefContext) -> None:
        """Type the fields of an analysed class, and link its child entities to it."""
        info = ctx.cls.info
        # mypy runs this once for each base, and the first run does the work.
        if (
            info.fullname in _BASE_CLASS_FQNS
            or not _has_fields(info)
            or not start_typing(info)
        ):
            return
        fields = declared_fields(ctx.cls)
        automatic = [declared for declared in fields if auto_call(declared)]
        identity = self._read_identity_for(ctx) if automatic else None
        for declared in automatic:
            if identity is not None:
                check_auto_annotation(ctx, declared, identity)
        for declared in fields:
            type_field(ctx, declared)
        own_children = record_children(info, fields)

        def find_class(fullname: str) -> TypeInfo | None:
            if fullname in own_children:
                return own_children[fullname]
            symbol = self.lookup_fully_qualified(fullname)
            return symbol.node if symbol and isinstance(symbol.node, TypeInfo) else None

        link_children(ctx.api, info, find_class, self._modules_with_parents)
        if is_child_kind(info) and self._modules is not None:
            names = self._modules_with_parents(info.module_name)
            trees = [self._modules[name] for name in names if name in self._modules]
            link_to_parents(ctx.api, info, trees)

    def _modules_with_parents(self, module: str) -> list[str]:
        """Return the modules that mypy has read when it finishes *module*, and that can hold its parents."""
        tree = self._modules.get(module) if self._modules else None
        return [module, *(self._parent_modules(module, tree.path) if tree else [])]


def _project_root(options: Options) -> Path:
    """Return the folder of the project's mypy config file, or the working directory.

    The config file of a user belongs to no project.
    """
    config = options.config_file
    if config is None or config in USER_CONFIG_FILES:
        return Path.cwd()
    return Path(config).absolute().parent


def _in_protean(module: str) -> bool:
    return module == "protean" or module.startswith("protean.")


def _imports_protean(file: MypyFile) -> bool:
    return any(
        _in_protean(name)
        for statement in file.imports
        for name in (
            [name for name, _ in statement.ids]
            if isinstance(statement, Import)
            else [statement.id]
            if isinstance(statement, (ImportFrom, ImportAll))
            else []
        )
    )


def _has_fields(info: TypeInfo) -> bool:
    """Tell whether *info* is an element whose annotations declare fields."""
    return any(entry.fullname in _PYDANTIC_BASE_FQNS for entry in info.mro)


def _check_shared_arguments(ctx: FunctionSigContext) -> FunctionLike:
    """Give a constructor parameter its shared type when the call passes another one.

    The parameter otherwise has the base type, so a plain value passes.
    """
    signature = ctx.default_signature
    made = get_proper_type(signature.ret_type)
    if not isinstance(made, Instance) or not _has_fields(made.type):
        return signature
    types = list(signature.arg_types)
    for index, (name, args) in enumerate(
        zip(signature.arg_names, ctx.args, strict=True)
    ):
        symbol = made.type.get(name) if name else None
        shared = (
            _shared_type(symbol.node.type)
            if symbol and isinstance(symbol.node, Var)
            else None
        )
        if shared is not None and _passes_another_shared_type(ctx, args, shared):
            types[index] = shared
    return signature.copy_modified(arg_types=types)


def _check_shared_assignment(ctx: MethodSigContext) -> FunctionLike:
    """Give the value of a field its shared type when the code assigns another one."""
    signature = ctx.default_signature
    shared = _shared_type(ctx.type)
    if shared is None or not _passes_another_shared_type(ctx, ctx.args[1], shared):
        return signature
    return signature.copy_modified(arg_types=[signature.arg_types[0], shared])


def _shared_type(typ: Type | None) -> Type | None:
    """Return the type a field with a shared type reads as, or ``None`` for any other field."""
    proper = get_proper_type(typ)
    if isinstance(proper, Instance) and proper.type.fullname == SHARED_FIELD_FULLNAME:
        return proper.args[0]
    return None


def _passes_another_shared_type(
    ctx: FunctionSigContext | MethodSigContext, args: list[Expression], shared: Type
) -> bool:
    # mypy reports an error inside the argument when it checks the call itself.
    with ctx.api.msg.filter_errors():
        return any(
            holds_another_shared_type(ctx.api.get_expression_type(arg), shared)
            for arg in args
        )


def _check_id_access(ctx: AttributeContext) -> Type:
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


def _class_form_skips_auto_id(ctx: ClassDefContext) -> bool:
    """Tell whether the class header turns off the automatic ``id``.

    ``maybe_inject_auto_id()`` adds no ``id`` at runtime for ``abstract=True``
    or ``auto_add_id_field=False``.
    """
    return (
        _get_keyword_bool(ctx.cls.keywords, "abstract") is True
        or _get_keyword_bool(ctx.cls.keywords, "auto_add_id_field") is False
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


def _detect_protean_base_class(info: TypeInfo) -> str | None:
    """Return the kind of the Protean base *info* inherits, or ``None``."""
    return next(
        (
            _BASE_KINDS[entry.fullname]
            for entry in info.mro
            if entry.fullname in _BASE_KINDS
        ),
        None,
    )


def _add_id(info: TypeInfo, id_type: Type) -> Var:
    id_var = Var("id", id_type)
    id_var.info = info
    id_var._fullname = f"{info.fullname}.id"
    id_var.is_initialized_in_class = True
    info.names["id"] = SymbolTableNode(MDEF, id_var, plugin_generated=True)
    return id_var


def _body_declares(ctx: ClassDefContext, name: str) -> bool:
    """Check whether the class body assigns or annotates ``name``."""
    return any(
        isinstance(target, NameExpr) and target.name == name
        for _, stmt in body_statements(ctx.cls.defs)
        for target in stmt.lvalues
    )


def _body_identifier(ctx: ClassDefContext) -> str | None:
    """Return the field that the class body declares with the literal ``identifier=True``."""
    return next(
        (
            stmt.lvalues[0].name
            for _, stmt in body_statements(ctx.cls.defs)
            if isinstance(stmt.lvalues[0], NameExpr)
            and isinstance(stmt.rvalue, CallExpr)
            and _get_keyword_bool(_keywords(stmt.rvalue), "identifier")
        ),
        None,
    )


def _keywords(call: CallExpr) -> dict[str, Expression]:
    return {
        name: arg
        for name, arg in zip(call.arg_names, call.args, strict=True)
        if name is not None
    }


def _get_keyword_bool(keywords: dict[str, Expression], name: str) -> bool | None:
    """Return the ``True`` or ``False`` written for the keyword *name*, or ``None``."""
    value = keywords.get(name)
    if isinstance(value, NameExpr) and value.name in ("True", "False"):
        return value.name == "True"
    return None


def plugin(version: str) -> type[Plugin]:
    """Return the plugin class for mypy to load."""
    return ProteanPlugin
