"""Find the old forms in a module and decide where each class registers.

An old form is an element decorator on a class, a ``d.kind(X, ...)`` call, a
``register()`` call or a ``register_database_model()`` call. The rules follow
ADR-0051 decisions 1 to 4.
"""

from __future__ import annotations

import ast
import copy
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum

from protean.upgrade_rewrite import findings as codes
from protean.upgrade_rewrite.project import FolderStatus, Project
from protean.upgrade_rewrite.scope import Scope
from protean.upgrade_rewrite.source import SourceFile

# Each element decorator of ``Domain``, with the base its class form names.
KINDS = {
    "aggregate": "Aggregate",
    "application_service": "ApplicationService",
    "command": "Command",
    "command_handler": "CommandHandler",
    "database_model": "DatabaseModel",
    "domain_service": "DomainService",
    "entity": "Entity",
    "event": "Event",
    "event_handler": "EventHandler",
    "process_manager": "ProcessManager",
    "projection": "Projection",
    "projector": "Projector",
    "query": "Query",
    "query_handler": "QueryHandler",
    "repository": "Repository",
    "subscriber": "Subscriber",
    "upcaster": "Upcaster",
    "value_object": "ValueObject",
}

# A base that already makes a class of the kind, besides the kind's own base.
EQUIVALENT_BASES = {"Repository": {"EventSourcedRepository"}}

REGISTER = "register"
REGISTER_DATABASE_MODEL = "register_database_model"

# The arguments of a registration call that have no class keyword.
_REGISTRATION_ARGUMENTS = ("internal", "auto_generated", "framework")


class Placement(Enum):
    """Where a class gets its domain after the rewrite."""

    # The folder of the class's domain holds the module. The class states no domain.
    FOLDER = "folder"
    # The class states ``domain=<receiver>``, or keeps a ``register()`` call.
    DOMAIN = "domain"
    # The receiver is untraced: the class states no domain and ``register()`` follows.
    FIXTURE = "fixture"


@dataclass
class Form:
    """One old form that names a class."""

    code: str
    # The decorator expression, or the statement that holds the call.
    node: ast.AST
    # The call of a call form, or the decorator expression.
    call: ast.AST
    receiver: ast.expr
    class_name: str
    class_node: ast.ClassDef | None
    # The base the class form adds, or ``None`` for ``register()``.
    kind: str | None
    options: list[ast.keyword]
    # The call passes ``*args``, ``**opts`` or an extra positional argument.
    unpacked: bool = False
    placement: Placement | None = None
    left: str | None = None
    # The module of a call on a class of another module.
    source: SourceFile | None = None

    @property
    def is_decorator(self) -> bool:
        """Return whether the form is a decorator on a class statement."""
        return self.code == codes.OLD_DECORATOR

    @property
    def declares(self) -> bool:
        """Return whether the form gives the class its kind or its options."""
        return self.kind is not None or bool(self.options) or self.unpacked

    @property
    def registration_arguments(self) -> list[ast.keyword]:
        """Return each argument of the form that ``register()`` takes and a class statement refuses."""
        return [k for k in self.options if k.arg in _REGISTRATION_ARGUMENTS]


@dataclass
class ModuleForms:
    """The old forms of one module, grouped by the class they name."""

    by_class: dict[ast.ClassDef, list[Form]] = field(
        default_factory=lambda: defaultdict(list)
    )
    # Calls on a class declared in another module.
    unmatched: list[Form] = field(default_factory=list)


def _split_call(
    node: ast.expr,
) -> tuple[ast.expr, str, list[ast.expr], list[ast.keyword]] | None:
    """Return the receiver, method, positional and keyword arguments of ``r.m(...)``."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return node.func.value, node.func.attr, node.args, node.keywords
    return None


def _unpacks(args: list[ast.expr], keywords: list[ast.keyword]) -> bool:
    return bool(args) or any(k.arg is None for k in keywords)


def decorator_form(decorator: ast.expr, cls: ast.ClassDef, scope: Scope) -> Form | None:
    """Return the old form that ``decorator`` on ``cls`` is, if it is one.

    The receiver must be able to name a domain, as :meth:`Scope.may_be_domain`
    decides.
    """
    args: list[ast.expr] = []
    keywords: list[ast.keyword] = []
    if isinstance(decorator, ast.Attribute):
        receiver, method = decorator.value, decorator.attr
    else:
        parts = _split_call(decorator)
        if parts is None:
            return None
        receiver, method, args, keywords = parts
    if method not in KINDS or not scope.may_be_domain(receiver, cls):
        return None
    return Form(
        code=codes.OLD_DECORATOR,
        node=decorator,
        call=decorator,
        receiver=receiver,
        class_name=cls.name,
        class_node=cls,
        kind=KINDS[method],
        options=[k for k in keywords if k.arg is not None],
        unpacked=_unpacks(args, keywords),
    )


def _call_of(statement: ast.stmt) -> ast.Call | None:
    """Return the call that ``statement`` makes on its own or assigns to its targets."""
    if isinstance(statement, (ast.Expr, ast.Assign, ast.AnnAssign)) and isinstance(
        statement.value, ast.Call
    ):
        return statement.value
    return None


def _call_code(method: str) -> tuple[str, str | None] | None:
    if method == REGISTER:
        return codes.OLD_REGISTER_OPTIONS, None
    if method == REGISTER_DATABASE_MODEL:
        return codes.OLD_REGISTER_DATABASE_MODEL, "DatabaseModel"
    if method in KINDS:
        return codes.OLD_KIND_CALL, KINDS[method]
    return None


def call_form(statement: ast.stmt, scope: Scope) -> Form | None:
    """Return the old form that ``statement`` holds, if it holds one.

    The receiver must be able to name a domain, as :meth:`Scope.may_be_domain`
    decides, so that ``atexit.register(f)`` is never read as an old form. A
    class given as any expression but a name, as ``models.Order`` is, gets no
    class statement in this module.
    """
    call = _call_of(statement)
    parts = _split_call(call) if call is not None else None
    if call is None or parts is None:
        return None
    receiver, method, args, keywords = parts
    code_and_kind = _call_code(method)
    if code_and_kind is None or not args:
        return None
    if not scope.may_be_domain(receiver, statement):
        return None
    if isinstance(args[0], ast.Name):
        name = args[0].id
        cls = scope.find_class(name, statement)
    else:
        name, cls = scope.source.segment(args[0]), None
    code, kind = code_and_kind
    # ``d.register(*classes)`` with no options is the class form outside every folder.
    starred = isinstance(args[0], ast.Starred) and (
        method != REGISTER or bool(keywords)
    )
    return Form(
        code=code,
        node=statement,
        call=call,
        receiver=receiver,
        class_name=name,
        class_node=cls,
        kind=kind,
        options=[k for k in keywords if k.arg is not None],
        unpacked=starred or _unpacks(args[1:], keywords),
    )


def _forms_of(node: ast.AST, scope: Scope) -> list[Form]:
    if isinstance(node, ast.ClassDef):
        forms = (decorator_form(d, node, scope) for d in node.decorator_list)
        return [form for form in forms if form is not None]
    if isinstance(node, ast.stmt):
        form = call_form(node, scope)
        return [form] if form is not None else []
    return []


def collect(scope: Scope) -> ModuleForms:
    """Return every old form in the module of ``scope``.

    Each call returns new copies of the forms, so a caller may assign their fields.
    """
    if scope.forms is None:
        scope.forms = _collect(scope)
    found = scope.forms
    by_class: dict[ast.ClassDef, list[Form]] = defaultdict(list)
    for cls, class_forms in found.by_class.items():
        by_class[cls] = [copy.copy(form) for form in class_forms]
    return ModuleForms(by_class, [copy.copy(form) for form in found.unmatched])


def _collect(scope: Scope) -> ModuleForms:
    found = ModuleForms()
    for node in ast.walk(scope.source.tree):
        for form in _forms_of(node, scope):
            if form.class_node is not None:
                found.by_class[form.class_node].append(form)
            else:
                found.unmatched.append(form)
    for forms in found.by_class.values():
        forms.sort(key=lambda f: (f.node.lineno, f.node.col_offset))  # type: ignore[attr-defined]
    return found


# --- placement -------------------------------------------------------------


@dataclass
class Placer:
    """Decide where the class of a form registers after the rewrite."""

    scope: Scope
    project: Project

    @property
    def source(self) -> SourceFile:
        """Return the file that holds the forms."""
        return self.scope.source

    def place(self, form: Form) -> Placement | str:
        """Return the placement of ``form``, or why the command leaves it."""
        at = form.class_node or form.node
        in_function = self.scope.in_function(at)
        folder = self.project.folder_domains(self.source.path)
        domain = self.scope.trace(form.receiver, form.node)
        if domain is None:
            if folder and in_function:
                return self.left_in_function(form)
            return Placement.FIXTURE
        receiver = self.source.segment(form.receiver)
        if domain.status is FolderStatus.UNSETTLED:
            return (
                f"Left unchanged: the `root_path` of `{receiver}` names a folder "
                "that the source does not settle. Write the class statement by "
                "hand, with `domain=` if the class sits outside that folder."
            )
        if domain.status is FolderStatus.SHARED or len(folder) > 1:
            return self.left_shared()
        if not folder:
            return Placement.DOMAIN
        if folder[0] is not domain:
            return (
                f"Left unchanged: `{receiver}` is not the domain whose folder holds "
                f"this module. Move {form.class_name} into the folder of "
                f"`{receiver}`, or register it in the domain of this folder."
            )
        return self.left_in_function(form) if in_function else Placement.FOLDER

    @staticmethod
    def left_shared() -> str:
        """Return why the command leaves a form in a folder that domains share."""
        return (
            "Left unchanged: more than one domain file shares this folder. Give "
            "each domain its own folder, or call `init(traverse=False)` in all "
            "but one of them."
        )

    @staticmethod
    def left_in_function(form: Form) -> str:
        """Return why the command leaves a class declared inside a function."""
        return (
            f"Left unchanged: {form.class_name} is declared inside a function in "
            f"a domain's folder. Declare {form.class_name} at module level."
        )


def left_several(name: str) -> str:
    """Return why the command leaves a class with options in several statements."""
    return (
        f"Left unchanged: {name} gets options from more than one statement. "
        f"Write one set of options on the class statement of {name}."
    )


def left_unsettled_class(form: Form) -> str:
    """Return why the command leaves a call that can name more than one class."""
    name = form.class_name
    reason = (
        f"Left unchanged: more than one statement binds {name}, and the source "
        "does not settle which class this call names."
    )
    in_folder = f"when each {name} is declared in this domain's folder"
    if not form.declares:
        return f"{reason} Delete this call {in_folder}. Otherwise keep it."
    return (
        f"{reason} Write the base and the options on the class statement of each "
        f"{name}. Then delete this call {in_folder}, or write it as "
        f"`register({name})` otherwise."
    )


def left_unpacked(name: str) -> str:
    """Return why the command leaves a call with positional or unpacked arguments."""
    return (
        "Left unchanged: the call passes an argument by position or unpacks its "
        "arguments with `*` or `**`. Write "
        f"each option as a keyword on the class statement of {name}."
    )


def left_beside(name: str) -> str:
    """Return why the command leaves a form when it leaves another form of the class."""
    return (
        f"Left unchanged: another statement that registers {name} is left "
        "unchanged. Settle that statement, then run the command again."
    )


def left_registration(form: Form) -> str:
    """Return why the command leaves a form that passes registration arguments."""
    name = form.class_name
    arguments = form.registration_arguments
    names = " and ".join(f"`{k.arg}`" for k in arguments)
    reason = f"Left unchanged: a class statement has no keyword for {names}."
    unset = [k for k in arguments if _is_false(k.value)]
    if unset:
        dropped = " and ".join(f"`{k.arg}=False`" for k in unset)
        reason += f" Drop {dropped}, which changes nothing."
    if len(unset) == len(arguments):
        return f"{reason} Then run the command again."
    kept = " and ".join(f"`{k.arg}`" for k in arguments if k not in unset)
    if form.kind is not None:
        reason += f" Make {name} subclass `{form.kind}`."
    return (
        f"{reason} Write each other option on the class statement of {name}. "
        f"Drop {kept}, because `register()` takes no options."
    )


def _is_false(value: ast.expr) -> bool:
    return isinstance(value, ast.Constant) and value.value is False


def left_late(form: Form, late: list[str], shadowed: list[str]) -> str:
    """Return why the command leaves a call or decorator whose options name what the class statement cannot read.

    ``shadowed`` holds the names that can have another value there than in the class statement.
    """
    name = form.class_name
    place = "decorator" if form.is_decorator else "call"
    reason = (
        f"Left unchanged: the options name {_quoted([*shadowed, *late])}, which the "
        f"class statement of {name} cannot read with this value."
    )
    if shadowed:
        return (
            f"{reason} The {place} and the class statement can read different values for "
            f"{_quoted(shadowed)}. Move the options to the class statement of {name}, "
            f"and replace each of these names with the value it has at the {place}."
        )
    return (
        f"{reason} Bind each name before {name} and move the options to its class "
        "statement."
    )


def _quoted(names: list[str]) -> str:
    return ", ".join(f"`{n}`" for n in dict.fromkeys(names))


def left_abstract(name: str) -> str:
    """Return why the command leaves a class whose ``abstract`` option is not ``True`` or ``False``."""
    return (
        f"Left unchanged: the command cannot tell whether {name} is abstract. "
        f"Write `abstract=True` or `abstract=False` on the class statement of {name}."
    )


def left_registered_abstract(name: str) -> str:
    """Return why the command leaves an abstract class that a call with no options registers."""
    return (
        f"Left unchanged: another call registers {name} with no options, and "
        f"`register()` refuses an abstract class. Delete that call or declare a "
        f"concrete class for it. Then write `abstract=True` on the class "
        f"statement of {name}."
    )


def left_in_raises(name: str) -> str:
    """Return why the command leaves a call with a kind or options in a ``pytest.raises`` block."""
    return (
        f"Left unchanged: a `pytest.raises` block holds a call that registers {name}, "
        f"and the test expects the call to fail. Declare {name} with its options "
        "inside the block by hand."
    )


def left_other_module(form: Form) -> str:
    """Return why the command leaves a call on a class it cannot find in the module."""
    name = form.class_name
    if form.options:
        fix = f"Move these options to the class statement of {name}."
    elif form.kind is not None:
        fix = f"Make {name} subclass `{form.kind}` and register it in its domain."
    else:
        fix = (
            "Delete this call when the module of "
            f"{name} is in this domain's folder. Otherwise keep it."
        )
    return f"Left unchanged: {name} is declared in another module. {fix}"
