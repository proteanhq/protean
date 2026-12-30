"""Build the IR dict of an initialized domain with ``IRBuilder(domain).build()``."""

from __future__ import annotations

import ast
import datetime as _dt
import decimal
import hashlib
import importlib
import itertools
import json
import logging
import math
import sys
import types as _types
import typing
from collections import Counter, deque
from collections.abc import Callable, Collection, Iterator
from datetime import datetime
from enum import Enum
from functools import partial
from typing import TYPE_CHECKING, Any, NamedTuple, TypeGuard, cast

from pydantic import BaseModel
from pydantic.fields import FieldInfo

from protean.core.aggregate import BaseAggregate
from protean.core.database_model import BaseDatabaseModel, renamed_stored_names
from protean.core.index import Index, RawIndex
from protean.core.value_object import BaseValueObject
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import ir_mapping
from protean.fields.association import HasMany, HasOne, Reference
from protean.fields.basic import ValueObjectList
from protean.fields.child import child_rules
from protean.fields.computed_fields import (
    ComputedField,
)
from protean.fields.conversion import callable_name
from protean.fields.embedded import ValueObject
from protean.fields.resolved import (
    ResolvedField,
    generated_uuid_text_length,
    json_form,
)
from protean.fields.spec import (
    _UNSET,
    _choice_values,
    holds_quoted_type,
    read_shared_type,
)
from protean.ir import SCHEMA_URL, SCHEMA_VERSION
from protean.ir._value_object_conversions import (
    ConversionFinder,
    describe_differences,
    field_mismatches,
)
from protean.ir.analysis import (
    RAISE_METHOD,
    AsynchronousArgument,
    AttributeFact,
    BehavioralView,
    CallFact,
    ComparisonFact,
    ElementIndex,
    MethodEntry,
    MethodFacts,
    ReceiverRole,
    RepositoryWrite,
    SourceProvider,
    ValueRef,
)
from protean.ir.analysis.plain_aliases import PlainAliasFinder
from protean.ir.analysis.symbols import (
    NESTED_SCOPES,
    names_bound_by,
    names_rebound_through_global,
)
from protean.ir.constants import (
    BOUND_KEYS,
    IDENTITY_IR_TYPES,
    VALUE_BOUND_KEYS,
    VOLATILE_IR_KEYS,
)
from protean.ir.diagnostics import Diagnostic, DiagnosticCode, build_diagnostic
from protean.ir.shared_types import resolve_shared_types, shared_type_keys
from protean.ir.source_hash import source_hash, validator_entry
from protean.port.database import element_database
from protean.utils import (
    DomainObjects,
    Processing,
    _callable_qualname,
    fqn,
)
from protean.utils.class_form import COPIED_FROM
from protean.utils.container import Element, OptionsMixin
from protean.utils.reflection import (
    _ID_FIELD_NAME,
    association_fields,
    attributes,
    declared_fields,
    has_fields,
)
from protean.utils.reflection import fields as element_fields
from protean.utils.upcasting import (
    missing_upcaster_source_versions,
    upcaster_event_name,
)

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.ir.analysis import SourceLocation

    class _ElementCls(Element, OptionsMixin):
        """Type a registered element class for the extractor methods.

        Every element base (``BaseEntity``, ``BaseValueObject``,
        ``BaseCommandHandler``, ...) inherits :class:`Element` and
        :class:`OptionsMixin`. :func:`declared_fields` and :func:`fqn` expect an
        :class:`Element`. :class:`OptionsMixin` carries the injected ``meta_``.
        No runtime class combines the two, so both type checkers follow this
        class to ``cls.meta_`` and to the reflection helpers. It exists only
        under ``TYPE_CHECKING``.
        """


# Imperative verbs a command name should start with, for an info-level naming
# diagnostic. The check compares the lowercased command name against these
# prefixes, so every entry is lowercase. The set is a fixed minimum and does not
# list every verb. A team that uses other verbs in its ubiquitous language adds
# them through ``[lint].command_verbs``. An element's ``suppress_checks`` option
# silences one finding.
IMPERATIVE_VERBS = {
    "accept",
    "activate",
    "add",
    "apply",
    "approve",
    "archive",
    "assign",
    "book",
    "cancel",
    "change",
    "charge",
    "close",
    "complete",
    "confirm",
    "convert",
    "create",
    "credit",
    "deactivate",
    "debit",
    "decline",
    "delete",
    "deliver",
    "deposit",
    "disable",
    "dispatch",
    "enable",
    "enroll",
    "escalate",
    "fail",
    "freeze",
    "generate",
    "grant",
    "hire",
    "initiate",
    "invite",
    "make",
    "mark",
    "merge",
    "notify",
    "onboard",
    "open",
    "pay",
    "place",
    "process",
    "publish",
    "reactivate",
    "record",
    "reduce",
    "refund",
    "register",
    "reject",
    "release",
    "remove",
    "rename",
    "renew",
    "reopen",
    "request",
    "reserve",
    "reset",
    "restock",
    "restore",
    "resume",
    "revoke",
    "schedule",
    "send",
    "set",
    "ship",
    "split",
    "start",
    "stop",
    "submit",
    "suspend",
    "transfer",
    "unassign",
    "update",
    "validate",
    "verify",
    "withdraw",
}

# Suffixes that mark an aggregate name as a verb, gerund or adjective. The set
# leaves out the agent-noun suffixes (``-er``, ``-or``, ``-ator``) so
# ``Customer``, ``Supplier``, ``Vendor`` and ``Auditor`` pass with no allow-list.
# The check matches a lowercased name, and a length guard stops a name equal to
# a suffix from matching itself.
NON_NOUN_AGGREGATE_SUFFIXES = (
    "ing",  # gerund / present participle: Processing, Shipping
    "ify",  # verb infinitive:            Notify, Classify
    "ize",  # verb infinitive (US):       Serialize, Authorize
    "ise",  # verb infinitive (UK):       Serialise, Authorise
    "ive",  # adjective:                  Recursive, Directive
    "ous",  # adjective:                  Continuous, Ambiguous
    "able",  # adjective:                  Cancelable, Schedulable
    "ible",  # adjective:                  Convertible, Divisible
    "ful",  # adjective:                  Delightful, Successful
)

# Repository query methods whose keyword arguments name the fields a query
# filters on. The UNINDEXED_FILTER_PATH rule checks a call to one on a recognized
# repository receiver against the target aggregate's declared indexes. The set is
# ``facts._QUERY_METHODS`` without ``add``, which persists.
FILTER_PATH_QUERY_METHODS = frozenset({"filter", "get", "find", "find_by", "exclude"})

# A field of one of these kinds has no single scalar column with its own name.
# An ``Index`` on the field name cannot serve a filter on that name.
# - An embedded value object expands into several columns. No column has the
#   field's name.
# - A ``has_one`` or ``has_many`` association stores its data in the table of
#   the related element. The owning element's table has no column for it.
# - A ``reference`` persists one FK column. The column takes the shadow
#   attribute name from ``Reference.get_attribute_name()``, such as ``vendor_id``
#   for ``vendor``. The column never has the declared name, and ``Index`` and
#   queries name the link.
# The rule checks scalar fields only, the same scope as the sibling
# ``UNBOUNDED_INDEXED_STRING`` rule.
NON_SCALAR_FILTER_FIELD_KINDS = frozenset(
    {
        "value_object",
        "value_object_list",
        "value_object_set",
        "value_object_dict",
        "has_one",
        "has_many",
        "reference",
    }
)

# The IR type of a ``standard`` list, set or dict field, and the kind of a
# list, set or dict of value objects.
_COLLECTION_TYPES: dict[type, str] = {list: "List", set: "Set", dict: "Dict"}
_VALUE_OBJECT_COLLECTION_KINDS: dict[type, str] = {
    list: "value_object_list",
    set: "value_object_set",
    dict: "value_object_dict",
}


def validate_lint_suppressions(suppressions: Any) -> str | None:
    """Return an error message if ``[lint].suppressions`` is malformed, else ``None``.

    ``[lint].suppressions`` must be a table that maps diagnostic codes to
    non-negative integer counts (``{CODE: N}``). Without this check, a
    non-integer value crashes :meth:`IRBuilder._apply_suppressions` with a bare
    ``TypeError`` or ``AttributeError``. The crash hits every entry point that
    builds the IR: ``protean check``, ``protean generate``, the pre-commit and
    materialize hooks, and staleness detection. The caller reports the message
    as a CLI error or a raised :class:`ConfigurationError`.
    """
    if not isinstance(suppressions, dict):
        return (
            "[lint].suppressions must be a table of {code: count}, got "
            f"{type(suppressions).__name__}."
        )
    for code, count in suppressions.items():
        # ``bool`` is an ``int`` subclass, so a stray ``CODE = true`` would
        # read as ``1``.
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            return (
                f"[lint].suppressions.{code} must be a non-negative integer, "
                f"got {count!r}."
            )
    return None


def validate_lint_table(lint_config: Any) -> str | None:
    """Return an error message if ``[lint]`` or one of its options is malformed.

    Returns ``None`` when every check passes:

    - ``[lint]`` is a table.
    - ``rules`` is a list of strings.
    - ``command_verbs`` is a list of non-empty words of ASCII letters.
    - ``aggregate_size_limit`` and ``handler_breadth_limit`` are non-negative
      integers.
    - ``check_infra_imports`` and ``check_adapter_calls`` are booleans.

    :func:`validate_lint_suppressions` checks ``suppressions``. ``protean check``
    and ``protean verify`` check ``level``.

    Call this before reading any ``[lint]`` key. The reads use
    ``domain.config.get("lint", {}).get(...)``. That call raises a bare
    ``AttributeError`` when ``[lint]`` is not a table.
    """
    if not isinstance(lint_config, dict):
        return f"[lint] must be a table, got {type(lint_config).__name__}."

    rules = lint_config.get("rules", [])
    if not isinstance(rules, list) or not all(isinstance(r, str) for r in rules):
        return f"[lint].rules must be a list of dotted paths, got {rules!r}."

    command_verbs = lint_config.get("command_verbs", [])
    # ASCII only: the name check compares the lowercased verb against the
    # command name by index, and some non-ASCII letters change length when
    # lowercased.
    if not isinstance(command_verbs, list) or not all(
        isinstance(v, str) and v.isascii() and v.isalpha() for v in command_verbs
    ):
        return (
            "[lint].command_verbs must be a list of non-empty words of ASCII "
            "letters, "
            f"got {command_verbs!r}."
        )

    for key in ("aggregate_size_limit", "handler_breadth_limit"):
        limit = lint_config.get(key, 5)
        # ``bool`` is an ``int`` subclass, so ``true`` would read as ``1``.
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            return f"[lint].{key} must be a non-negative integer, got {limit!r}."

    for key in ("check_infra_imports", "check_adapter_calls"):
        flag = lint_config.get(key, False)
        if not isinstance(flag, bool):
            return f"[lint].{key} must be true or false, got {flag!r}."

    return None


def _authored_error_messages(field_obj: Any) -> dict[str, str]:
    """Return the ``error_messages`` of a field descriptor that differ from its class defaults."""
    # ``Field.__init__`` merges the class defaults into ``error_messages``, so
    # a message the author repeats word for word cannot be told apart.
    defaults: dict[str, str] = {}
    for klass in reversed(type(field_obj).__mro__):
        defaults.update(getattr(klass, "default_error_messages", {}))
    return {
        key: message
        for key, message in getattr(field_obj, "error_messages", {}).items()
        if defaults.get(key) != message
    }


def _child_list_floor(field_obj: HasOne | HasMany) -> int | None:
    """Return ``1`` for a required child entity list with no declared ``min_length``, else ``None``."""
    rules = child_rules(field_obj)
    if rules is None or not isinstance(field_obj, HasMany):
        return None
    return 1 if rules.required and rules.min_length is None else None


def _is_value_object_class(candidate: Any) -> bool:
    return isinstance(candidate, type) and issubclass(candidate, BaseValueObject)


_HelperNode = ast.FunctionDef | ast.AsyncFunctionDef


def _defined_functions(
    body: list[ast.stmt], rebound: frozenset[str] = frozenset()
) -> dict[str, _HelperNode]:
    """Return name -> node for the functions a module or class body defines.

    A name maps to the last ``def`` or ``async def`` statement of the body that
    binds it. The node is the function as written, so a decorator that returns
    another callable is not seen. A name is left out when ``rebound`` holds it
    or when any other binding of the body names it, wherever that binding
    sits: a ``def`` under an ``if`` or ``try``, an assignment, a loop target, a
    walrus, a ``del``, an import, a ``class``, or a walrus in a decorator,
    default or annotation of a ``def``. A ``*`` import can bind any name, so a
    body with one defines no function here.
    """
    functions: dict[str, _HelperNode] = {}
    others: set[str] = set(rebound)
    for statement in body:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions[statement.name] = statement
            # The ``def`` binds its own name after its decorators, defaults and
            # annotations run, so only their other bindings count.
            others |= names_bound_by(statement) - {statement.name}
        else:
            others |= names_bound_by(statement)
    if "*" in others:
        return {}
    return {name: node for name, node in functions.items() if name not in others}


def _class_functions(body: list[ast.stmt]) -> dict[str, _HelperNode]:
    """Return name -> node for the functions a class body defines exactly once.

    A method defined twice is left out. The method's own key reports its first
    definition, and Python calls the last, so following either one would make
    the caller and the method's own key disagree.
    """
    defined = Counter(
        statement.name
        for statement in body
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef))
    )
    return {
        name: node
        for name, node in _defined_functions(body).items()
        if defined[name] == 1
    }


def _receiver_parameter(node: _HelperNode) -> str | None:
    """Return the first positional parameter of a method of an element class.

    The parameter receives the instance, or the class for a ``classmethod``. A
    method decorated with ``staticmethod`` or ``<module>.staticmethod`` has
    none. A ``staticmethod`` bound to another name is not recognised.
    """
    positional = [*node.args.posonlyargs, *node.args.args]
    if not positional or any(
        _decorator_last_name(decorator) == "staticmethod"
        for decorator in node.decorator_list
    ):
        return None
    return positional[0].arg


def _self_is_instance(method: MethodEntry) -> bool:
    """Return whether the name ``self`` is the instance parameter of ``method``."""
    return (
        _receiver_parameter(method.node) == "self"
        and "classmethod" not in method.decorators
    )


def _decorator_last_name(decorator: ast.expr) -> str | None:
    if isinstance(decorator, ast.Name):
        return decorator.id
    if isinstance(decorator, ast.Attribute):
        return decorator.attr
    return None


def _enum_class(python_type: Any) -> type[Enum] | None:
    """Return the Enum class of an ``<Enum>`` or ``<Enum> | None`` type, else ``None``."""
    origin = typing.get_origin(python_type)
    if origin is _types.UnionType or origin is typing.Union:
        members = [a for a in typing.get_args(python_type) if a is not type(None)]
        if len(members) != 1:
            return None
        python_type = members[0]
    if isinstance(python_type, type) and issubclass(python_type, Enum):
        return python_type
    return None


def _comparison_values(comparison: ComparisonFact) -> tuple[list[str | int], bool]:
    """Return the raw values a comparison tests and whether every operand gave one.

    A literal is its own value. A ``.value`` operand gives the value of the live
    Enum member it names when that value is a ``str`` or an ``int``. Any other
    ``.value`` operand is left out. The values keep source order, without
    repeats.
    """
    values: list[str | int] = []
    complete = comparison.complete
    for operand in comparison.operands:
        if not isinstance(operand, ValueRef):
            values.append(operand)
            continue
        member = _live_enum_member(operand.fqn)
        value = None if member is None else member._value_
        if _is_raw_value(value):
            values.append(value)
        else:
            complete = False
    return list(dict.fromkeys(values)), complete


def _is_raw_value(value: object) -> TypeGuard[str | int]:
    return isinstance(value, str) or (
        isinstance(value, int) and not isinstance(value, bool)
    )


def _live_enum_member(dotted: str | None) -> Enum | None:
    """Return the Enum member a dotted FQN names in an imported module, else ``None``.

    The lookup reads ``sys.modules`` and imports nothing. The longest imported
    module prefix wins, and the rest of the name is read as attributes of that
    module and of the classes under it. A read can run a module's or a
    metaclass's ``__getattr__``, and any error it raises gives ``None``.
    """
    if dotted is None:
        return None
    parts = dotted.split(".")
    for cut in range(len(parts) - 1, 0, -1):
        target: Any = sys.modules.get(".".join(parts[:cut]))
        if target is None:
            continue
        for name in parts[cut:]:
            if not isinstance(target, _types.ModuleType | type):
                return None
            try:
                target = getattr(target, name, None)
            except Exception as exc:  # noqa: BLE001 - a user __getattr__ can raise anything
                logging.getLogger(__name__).debug(
                    "Reading %r for a comparison raised %r", dotted, exc
                )
                return None
        return target if isinstance(target, Enum) else None
    return None


def _declared_members(enum_cls: type[Enum]) -> list[Enum]:
    """Return the members of ``enum_cls`` in definition order, without aliases."""
    # Iterating a ``Flag`` skips its zero and composite members.
    return [
        member for name, member in enum_cls.__members__.items() if name == member._name_
    ]


def _member_holding(enum_cls: type[Enum], value: str | int) -> Enum | None:
    """Return the member of ``enum_cls`` whose value is ``value``, else ``None``."""
    return next(
        (member for member in _declared_members(enum_cls) if member._value_ == value),
        None,
    )


def _enum_display_name(enum_cls: type[Enum]) -> str:
    """Return the dotted class path of ``enum_cls`` in its module, such as ``Order.Status``.

    An Enum defined inside a function has no such path, so it gives its bare name.
    """
    qualname = enum_cls.__qualname__
    return enum_cls.__name__ if "<locals>" in qualname else qualname


class _ClusterMethod(NamedTuple):
    """One method of an event-sourced cluster: its class, its index entry and its facts."""

    cls: type
    entry: MethodEntry
    facts: MethodFacts


class _FieldNames(NamedTuple):
    """The field names of one class that the state rule reads.

    ``stored`` holds the declared fields and the attributes they store, except
    names that start with ``_``. ``data`` holds the stored names that are not
    associations. ``containers`` holds the ``List`` and ``Dict`` fields, whose
    in-place changes the rule reports. It leaves out set fields. ``helpers`` maps
    ``add_<field>`` and ``remove_<field>`` of each ``HasMany`` field to the
    field.
    """

    stored: set[str]
    data: set[str]
    containers: set[str]
    helpers: dict[str, str]


# These keys describe one field, so a shared type's entry never holds them.
_FIELD_ONLY_KEYS = ("kind", "nullable", "required", "default", "auto_generated")

# The elements whose generated UUID text identifier is capped at 36 characters.
_STORED_IDENTITY_ELEMENTS = frozenset(
    {
        DomainObjects.AGGREGATE,
        DomainObjects.ENTITY,
        DomainObjects.PROJECTION,
    }
)

# The list and dict methods that change the value they are called on.
_CONTAINER_CHANGES = frozenset(
    {
        "append",
        "clear",
        "extend",
        "insert",
        "pop",
        "popitem",
        "remove",
        "reverse",
        "setdefault",
        "sort",
        "update",
    }
)


def _apply_reached(
    aggregate: type,
    methods: list[_ClusterMethod],
    fields: dict[type, _FieldNames],
) -> set[int]:
    """Return the positions in ``methods`` of the ``@apply`` methods and the methods they reach.

    The ``@apply`` methods are those :func:`_apply_positions` returns. A call on the calling
    method's own receiver parameter reaches the method of the caller's class
    that has the called name. A call on data reaches nothing: data is a value
    rooted at a non-receiver parameter of an ``@apply`` method, such as the
    event, or at ``<receiver>.<field>`` for a field that is not an
    association. Any other method call reaches every entity method that has
    the called name, whatever object the call is made on. The walk follows the
    calls of each method it reaches.
    """
    own, entity = _method_positions(aggregate, methods)
    applies = _apply_positions(aggregate, methods)
    reached = set(applies)
    pending = list(applies)
    while pending:
        position = pending.pop()
        caller = methods[position]
        inert = _event_parameters(caller.entry.node) if position in applies else set()
        for target in _call_targets(caller, inert, own, entity, fields):
            if target not in reached:
                reached.add(target)
                pending.append(target)
    return reached


def _apply_positions(aggregate: type, methods: list[_ClusterMethod]) -> set[int]:
    """Return the positions in ``methods`` of the ``@apply`` methods of ``aggregate``.

    The aggregate's registry of ``@apply`` handlers decides, so an alias of
    ``apply`` counts and another decorator named ``apply`` does not.
    """
    registry: dict[str, set[Any]] = getattr(aggregate, "_projections", {})
    handlers = [handler for found in registry.values() for handler in found]
    held = vars(aggregate)
    return {
        position
        for position, method in enumerate(methods)
        if method.cls is aggregate
        and _is_apply(held.get(_held_name(aggregate, method.entry.name)), handlers)
    }


def _held_name(cls: type, name: str) -> str:
    """Return the name under which ``cls`` holds a method written as ``name``."""
    if name.startswith("__") and not name.endswith("__"):
        return f"_{cls.__name__.lstrip('_')}{name}"
    return name


def _is_apply(attribute: Any, handlers: list[Any]) -> bool:
    return attribute is not None and any(attribute is handler for handler in handlers)


def _method_positions(
    aggregate: type, methods: list[_ClusterMethod]
) -> tuple[dict[tuple[type, str], int], dict[str, list[int]]]:
    """Return the position of each method by class and name, and of each entity method by name."""
    own: dict[tuple[type, str], int] = {}
    entity: dict[str, list[int]] = {}
    for position, method in enumerate(methods):
        own.setdefault((method.cls, method.entry.name), position)
        if method.cls is not aggregate:
            entity.setdefault(method.entry.name, []).append(position)
    return own, entity


def _call_targets(
    caller: _ClusterMethod,
    inert: set[str],
    own: dict[tuple[type, str], int],
    entity: dict[str, list[int]],
    fields: dict[type, _FieldNames],
) -> list[int]:
    """Return the positions of the cluster methods that the calls of ``caller`` reach."""
    targets: list[int] = []
    node = caller.entry.node
    for on_receiver, name in _reaching_calls(node, fields[caller.cls].data, inert):
        if not on_receiver:
            targets.extend(entity.get(name, ()))
        elif (caller.cls, name) in own:
            targets.append(own[(caller.cls, name)])
    return targets


def _event_parameters(node: _HelperNode) -> set[str]:
    """Return the parameters of a method other than its receiver parameter."""
    args = node.args
    params = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    params.extend(arg for arg in (args.vararg, args.kwarg) if arg is not None)
    return {param.arg for param in params} - {_receiver_parameter(node)}


def _reaching_calls(
    node: _HelperNode, data: set[str], inert: set[str]
) -> Iterator[tuple[bool, str]]:
    """Yield ``(on_receiver, name)`` for each method call in ``node`` that can reach a cluster method.

    ``on_receiver`` is true for a call on the method's receiver parameter. A
    call on a value rooted at a name in ``inert``, or at ``<receiver>.<field>``
    for a field in ``data``, yields nothing. A receiver or a name in ``inert``
    that the body rebinds counts as any other name.
    """
    rebound = _rebound_names(node)
    receiver = _receiver_parameter(node)
    if receiver in rebound:
        receiver = None
    inert = inert - rebound
    for child in _body_nodes(node):
        if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute):
            reach = _call_reach(child.func.value, receiver, data, inert)
            if reach is not None:
                yield reach, child.func.attr


def _call_reach(
    value: ast.expr, receiver: str | None, data: set[str], inert: set[str]
) -> bool | None:
    """Return whether a call on ``value`` is on ``receiver``, or ``None`` for a call on data."""
    if isinstance(value, ast.Name) and value.id == receiver:
        return True
    root, first = _chain_root(value)
    on_data = receiver is not None and root == receiver and first in data
    return None if root in inert or on_data else False


def _chain_root(value: ast.expr) -> tuple[str | None, str | None]:
    """Return the root name of an attribute, item and call chain, and the attribute next to it.

    For ``self.meta.get("a")`` it returns ``("self", "meta")``. The root is
    ``None`` when the chain starts at an expression other than a name.
    """
    node: ast.expr = value
    first: str | None = None
    while isinstance(node, (ast.Attribute, ast.Subscript, ast.Call)):
        if isinstance(node, ast.Attribute):
            first = node.attr
        node = node.func if isinstance(node, ast.Call) else node.value
    return (node.id if isinstance(node, ast.Name) else None), first


def _rebound_names(node: _HelperNode) -> set[str]:
    return set().union(*(names_bound_by(statement) for statement in node.body))


def _body_nodes(node: _HelperNode) -> Iterator[ast.AST]:
    """Yield the nodes of a method body, without the bodies of nested functions, lambdas and classes."""
    stack: list[ast.AST] = list(node.body)
    while stack:
        current = stack.pop()
        yield current
        if not isinstance(current, NESTED_SCOPES):
            stack.extend(ast.iter_child_nodes(current))


def _may_change_state(method: MethodEntry) -> bool:
    """Return whether the state rule reads ``method``.

    The rule skips dunder methods and ``model_post_init``, which Python or
    Protean calls, and class methods, which have no instance to change.
    """
    name = method.name
    if (name.startswith("__") and name.endswith("__")) or name == "model_post_init":
        return False
    return "classmethod" not in method.decorators


def _field_names(cls: type) -> _FieldNames:
    """Return the field names of ``cls`` that the state rule reads."""
    declared = declared_fields(cls)
    stored = {
        name for name in (*declared, *attributes(cls)) if not name.startswith("_")
    }
    containers = {
        name
        for name, field_obj in declared.items()
        if name in stored
        and isinstance(field_obj, ResolvedField)
        and _holds_container(field_obj)
    }
    associations = association_fields(cls)
    helpers = {
        f"{prefix}{name}": name
        for name, field_obj in associations.items()
        if isinstance(field_obj, HasMany)
        for prefix in ("add_", "remove_")
    }
    return _FieldNames(stored, stored - set(associations), containers, helpers)


def _holds_container(field_obj: ResolvedField) -> bool:
    """Return whether a field holds a list or a dict, such as a ``List`` or ``Dict`` field."""
    python_type: Any = field_obj._python_type
    base = ir_mapping.unwrap_type(python_type)
    return (typing.get_origin(base) or base) in (list, dict)


def _field_writes(
    facts: tuple[AttributeFact, ...], receiver: str, stored: set[str]
) -> Iterator[tuple[int, int, str, str]]:
    """Yield ``(line, col, field, action)`` for each write or ``del`` of ``receiver.<field>`` for a field in ``stored``."""
    for fact in facts:
        if fact.is_write and fact.receiver == receiver and fact.name in stored:
            verb = "deletes" if fact.is_delete else "changes"
            action = f"{verb} field `{fact.name}`"
            yield fact.location.line, fact.location.col, fact.name, action


def _helper_calls(
    facts: tuple[CallFact, ...], receiver: str, helpers: dict[str, str]
) -> Iterator[tuple[int, int, str, str]]:
    """Yield ``(line, col, field, action)`` for each call of ``receiver.<helper>`` for a helper in ``helpers``."""
    for fact in facts:
        name = helpers.get(fact.method or "")
        if name is not None and fact.receiver == receiver:
            action = f"calls `{fact.method}`, which changes field `{name}`"
            yield fact.location.line, fact.location.col, name, action


def _in_place_changes(
    node: _HelperNode, receiver: str, containers: set[str]
) -> Iterator[tuple[int, int, str, str]]:
    """Yield ``(line, col, field, action)`` for each in-place change to a field in ``containers``.

    A change is a call of a list or dict method that changes the value, or an
    item assignment or ``del``, on ``receiver.<field>`` or on an item inside
    it.
    """
    if not containers:
        return
    for child in _body_nodes(node):
        change = _in_place_change(child)
        if change is None:
            continue
        value, line, col, action = change
        name = _container_field(value, receiver, containers)
        if name is not None:
            yield line, col, name, f"{action} `{name}`"


def _in_place_change(node: ast.AST) -> tuple[ast.expr, int, int, str] | None:
    """Return ``(value, line, col, action)`` when ``node`` changes ``value`` in place.

    ``node`` is a call of a list or dict method that changes the value, or an
    item assignment or ``del``. The action ends with the word ``field``, ready
    for the field name.
    """
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr not in _CONTAINER_CHANGES:
            return None
        action = f"calls `{node.func.attr}` on field"
        return node.func.value, node.lineno, node.col_offset, action
    if isinstance(node, ast.Subscript) and not isinstance(node.ctx, ast.Load):
        verb = "deletes" if isinstance(node.ctx, ast.Del) else "changes"
        action = f"{verb} an item of field"
        return node.value, node.lineno, node.col_offset, action
    return None


def _container_field(
    value: ast.expr, receiver: str, containers: set[str]
) -> str | None:
    """Return ``<field>`` when ``value`` is ``receiver.<field>``, or an item inside it, for a field in ``containers``."""
    while isinstance(value, ast.Subscript):
        value = value.value
    if (
        isinstance(value, ast.Attribute)
        and isinstance(value.value, ast.Name)
        and value.value.id == receiver
        and value.attr in containers
    ):
        return value.attr
    return None


def _state_changes(
    facts: MethodFacts,
    node: _HelperNode,
    receiver: str,
    names: _FieldNames,
) -> dict[str, tuple[str, int]]:
    """Return field -> ``(action, line)`` for each field a method changes on ``receiver``.

    A field counts once, at its first change in source order. A change is an
    assignment, an augmented assignment or a ``del`` of ``receiver.<field>`` for
    a stored field, a call to ``receiver.<helper>`` for an association helper,
    or an in-place change to a ``List`` or ``Dict`` field. A method that
    rebinds ``receiver`` changes nothing on it.
    """
    if receiver in _rebound_names(node):
        return {}
    found = sorted(
        [
            *_field_writes(facts.attributes, receiver, names.stored),
            *_helper_calls(facts.calls, receiver, names.helpers),
            *_in_place_changes(node, receiver, names.containers),
        ]
    )
    changes: dict[str, tuple[str, int]] = {}
    for line, _col, field_name, action in found:
        changes.setdefault(field_name, (action, line))
    return changes


def _followed_helper(
    helpers: dict[str, _HelperNode],
    methods: dict[str, _HelperNode],
    call: CallFact,
    receiver: str | None,
) -> tuple[_HelperNode, bool] | None:
    """Return the function a handler's ``invokes`` walk follows a call into.

    The result pairs the function node with whether it is a method of the
    handler class. ``helpers`` and ``methods`` hold the module's and the class's
    functions as :func:`_defined_functions` returns them. A call to a top-level
    function of the handler's module follows into it, unless the calling
    function binds that name itself (for example as a parameter or an
    assignment). From a method of the class, a call on ``receiver``, the
    method's first parameter, follows into the private method the class body
    defines, unless the method rebinds that name. A dunder, a public method, an
    inherited method and a call on any other receiver are not followed.
    """
    if call.callee_fqn is not None and call.callee_fqn in helpers:
        return None if call.local_callee else (helpers[call.callee_fqn], False)
    name = call.method
    if receiver is None or call.receiver != receiver or call.rebound_receiver:
        return None
    if name is None or not name.startswith("_"):
        return None
    if name.startswith("__") and name.endswith("__"):
        return None
    method = methods.get(name)
    return (method, True) if method is not None else None


_Target = tuple[str, str]
_Followed = tuple[_HelperNode, bool]


class _ReachedTargets:
    """Return the ``invokes`` targets each function of one handler reaches.

    ``direct`` returns a function's own targets and the functions it follows
    into. The walk groups the functions into strongly connected components
    with Tarjan's algorithm, so every function in a cycle of helpers gets the
    targets of the whole cycle. The walk reads each function once and stores a
    component's targets only when the component is complete, so the result
    does not depend on the order in which the handler's methods ask.
    """

    def __init__(
        self, direct: Callable[[_Followed], tuple[set[_Target], list[_Followed]]]
    ) -> None:
        self._direct = direct
        self._edges: dict[int, tuple[set[_Target], list[_Followed]]] = {}
        # Tarjan's visit order and low-link of each function, by node identity.
        self._order: dict[int, int] = {}
        self._low: dict[int, int] = {}
        self._stack: list[int] = []
        self._on_stack: set[int] = set()
        self._done: dict[int, frozenset[_Target]] = {}

    def targets(self, root: _Followed) -> frozenset[_Target]:
        work: list[tuple[int, Iterator[_Followed]]] = []
        if id(root[0]) not in self._order:
            self._enter(root, work)
        while work:
            key, successors = work[-1]
            successor = next(successors, None)
            if successor is None:
                work.pop()
                self._leave(key, work[-1][0] if work else None)
            elif id(successor[0]) not in self._order:
                self._enter(successor, work)
            elif id(successor[0]) in self._on_stack:
                self._low[key] = min(self._low[key], self._order[id(successor[0])])
        return self._done[id(root[0])]

    def _enter(
        self, function: _Followed, work: list[tuple[int, Iterator[_Followed]]]
    ) -> None:
        key = id(function[0])
        self._edges[key] = self._direct(function)
        self._order[key] = self._low[key] = len(self._order)
        self._stack.append(key)
        self._on_stack.add(key)
        work.append((key, iter(self._edges[key][1])))

    def _leave(self, key: int, parent: int | None) -> None:
        if parent is not None:
            self._low[parent] = min(self._low[parent], self._low[key])
        if self._low[key] != self._order[key]:
            return
        members: list[int] = []
        while not members or members[-1] != key:
            members.append(self._stack.pop())
            self._on_stack.discard(members[-1])
        reached: set[_Target] = set()
        for member in members:
            own, successors = self._edges[member]
            reached |= own
            # A successor outside the component finished before it.
            for successor in successors:
                reached |= self._done.get(id(successor[0]), frozenset())
        result = frozenset(reached)
        for member in members:
            self._done[member] = result


_ADAPTERS_PACKAGE = "protean.adapters"


def _is_adapters_name(name: str) -> bool:
    """Return whether a dotted name is ``protean.adapters`` or lies under it."""
    return name == _ADAPTERS_PACKAGE or name.startswith(_ADAPTERS_PACKAGE + ".")


class _TarjanSCC:
    """Find the strongly connected components of one graph with Tarjan's algorithm.

    The search keeps an explicit work stack of ``[node, next-neighbour-index]``
    frames, so a deep graph cannot hit the recursion limit.
    """

    def __init__(self, adjacency: dict[str, list[str]]) -> None:
        self._adjacency = adjacency
        self._index_of: dict[str, int] = {}
        self._lowlink: dict[str, int] = {}
        self._on_stack: dict[str, bool] = {}
        self._stack: list[str] = []
        self._found: list[list[str]] = []
        self._counter = 0

    def _components(self) -> list[list[str]]:
        """Return each component as a sorted member list, the list itself sorted."""
        for start in sorted(self._adjacency):
            if start not in self._index_of:
                self._explore(start)
        return sorted(self._found)

    def _explore(self, start: str) -> None:
        """Visit every node reachable from ``start`` that is not yet indexed."""
        work: list[list[Any]] = [[start, 0]]
        while work:
            node, i = work[-1]
            if i == 0:
                self._enter(node)
            if self._descend(work, node, i):
                continue
            self._close_if_root(node)
            work.pop()
            if work:
                parent = work[-1][0]
                self._lowlink[parent] = min(self._lowlink[parent], self._lowlink[node])

    def _enter(self, node: str) -> None:
        """Index ``node`` and push it on the Tarjan stack."""
        self._index_of[node] = self._lowlink[node] = self._counter
        self._counter += 1
        self._stack.append(node)
        self._on_stack[node] = True

    def _descend(self, work: list[list[Any]], node: str, i: int) -> bool:
        """Scan the neighbours of ``node`` from index ``i``.

        Returns ``True`` after it pushes a frame for the first unvisited
        neighbour. Returns ``False`` once it has scanned every neighbour.
        """
        neighbours = self._adjacency[node]
        while i < len(neighbours):
            nxt = neighbours[i]
            i += 1
            if nxt not in self._index_of:
                work[-1][1] = i
                work.append([nxt, 0])
                return True
            if self._on_stack.get(nxt):
                self._lowlink[node] = min(self._lowlink[node], self._index_of[nxt])
        return False

    def _close_if_root(self, node: str) -> None:
        """Pop ``node``'s component off the stack when ``node`` is its root."""
        if self._lowlink[node] != self._index_of[node]:
            return
        component: list[str] = []
        while True:
            w = self._stack.pop()
            self._on_stack[w] = False
            component.append(w)
            if w == node:
                break
        self._found.append(sorted(component))


class _ClusterSurfaces:
    """Compute the name surface of each cluster in a build, once per cluster.

    A cluster's surface maps a method name to the ``(element_fqn, method_name)``
    pairs that define it across the aggregate and its entities. It holds only the
    methods a class body defines (from ``element_methods``). It leaves out
    inherited framework methods (``raise_``, ``add``, ``get``). A cluster, flow
    or projection key is the ``fqn`` of a registered element. ``fqn_to_cls``
    uses the same ``fqn`` as its key. The class indexes ``fqn_to_cls`` directly
    and never checks for a missing key. ``element_facts`` holds the fail-open
    handling.
    """

    def __init__(
        self,
        view: BehavioralView,
        clusters: dict[str, Any],
        fqn_to_cls: dict[str, type],
    ) -> None:
        self._view = view
        self._clusters = clusters
        self._fqn_to_cls = fqn_to_cls
        self._cache: dict[str, dict[str, list[tuple[str, str]]]] = {}

    def _cluster(self, agg_fqn: str) -> dict[str, list[tuple[str, str]]]:
        """Return the name surface of one aggregate's cluster."""
        cached = self._cache.get(agg_fqn)
        if cached is not None:
            return cached
        surface: dict[str, list[tuple[str, str]]] = {}
        cluster = self._clusters[agg_fqn]
        for elem_fqn in [agg_fqn, *cluster["entities"].keys()]:
            elem_cls = self._fqn_to_cls[elem_fqn]
            for method in self._view.element_methods(elem_cls):
                surface.setdefault(method.name, []).append((elem_fqn, method.name))
        self._cache[agg_fqn] = surface
        return surface

    def _union(self, agg_fqns: set[str]) -> dict[str, list[tuple[str, str]]]:
        """Return the merged name surface of several clusters, in sorted order."""
        merged: dict[str, list[tuple[str, str]]] = {}
        for agg_fqn in sorted(agg_fqns):
            for name, pairs in self._cluster(agg_fqn).items():
                merged.setdefault(name, []).extend(pairs)
        return merged


class IRBuilder:
    """Build the Intermediate Representation (IR) of a Protean domain.

    Call ``domain.init()`` before :meth:`build`, because the builder reads the
    fully wired composite root.
    """

    def __init__(self, domain: Domain) -> None:
        self._domain = domain
        # Built-in diagnostics have the full ``Diagnostic`` shape from
        # ``build_diagnostic``. Custom lint rules (``_run_custom_lint_rules``)
        # add dicts that guarantee only ``code``, ``element``, ``level`` and
        # ``message``.
        self._diagnostics: list[Diagnostic | dict[str, Any]] = []
        self._source: SourceProvider | None = None
        self._index: ElementIndex | None = None
        self._view: BehavioralView | None = None
        self._helper_tables: dict[str, dict[str, _HelperNode]] = {}
        # Each shared type a field's entry names, directly or through another
        # shared type, by qualified name.
        self._shared_aliases: dict[str, typing.TypeAliasType] = {}
        self._shared_types: dict[str, dict[str, Any]] = {}
        # The unlisted copies whose fields are being extracted, outermost first.
        self._open_copies: list[type] = []

    @property
    def source(self) -> SourceProvider:
        """Parsed-source provider for the diagnostic rules that read source.

        Each builder holds its own provider, so the cache ends with the build. A
        later build in the same process re-reads files that changed in between.
        The provider locates, reads and parses a module only when a rule asks for
        its tree.
        """
        if self._source is None:
            self._source = SourceProvider(self._domain)
        return self._source

    @property
    def index(self) -> ElementIndex:
        """Class and method index over the parsed sources, for behavioral rules.

        Each builder holds its own index, and the index shares :attr:`source`.
        The provider parses a module once and caches the tree by module name.
        The index and the rules read the same cached tree. The index walks the
        domain's package only when first queried.
        """
        if self._index is None:
            self._index = ElementIndex(self._domain, self.source)
        return self._index

    @property
    def view(self) -> BehavioralView:
        """Behavioral view over the parsed sources that rules query.

        Each builder holds its own view. The view shares :attr:`source` and
        :attr:`index`. It reuses each module a rule already parsed. A
        ``_diagnose_*`` rule asks this one object for method-level facts and
        flow, the way it reads the IR. Each layer under the view reads and
        parses files only when queried.
        """
        if self._view is None:
            self._view = BehavioralView(self._domain, self.source, self.index)
        return self._view

    def build(self) -> dict[str, Any]:
        """Return the complete IR dictionary."""
        ir: dict[str, Any] = {
            "$schema": SCHEMA_URL,
            "checksum": "",
            "clusters": self._build_clusters(),
            "contracts": self._build_contracts(),
            "diagnostics": [],
            "domain": self._build_domain_metadata(),
            "elements": self._build_elements_index(),
            "flows": self._build_flows(),
            "generated_at": datetime.now(_dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "ir_version": SCHEMA_VERSION,
            "projections": self._build_projections(),
        }

        # The IR holds ``upcasters`` only when the domain has any, so a domain
        # with no upcasters keeps a byte-identical IR and checksum.
        upcasters = self._build_upcasters()
        if upcasters:
            ir["upcasters"] = upcasters

        # The IR holds ``enrichers`` only when the domain has any. A domain with
        # no enrichers keeps a byte-identical IR and checksum.
        enrichers = self._build_enrichers()
        if enrichers:
            ir["enrichers"] = enrichers

        # The IR holds ``value_objects`` only when a value object has no
        # cluster, so a domain whose value objects all have a cluster keeps its
        # IR.
        value_objects = self._build_unplaced_value_objects(ir["clusters"])
        if value_objects:
            ir["value_objects"] = value_objects

        # The IR holds ``shared_types`` only when a field's entry names one, so
        # a domain with no such field keeps a byte-identical IR and checksum.
        shared_types = self._build_shared_types(ir["clusters"])
        if shared_types:
            ir["shared_types"] = shared_types

        # Raise and invoke edges run as a pass over the assembled clusters,
        # flows and projections, because ``invokes`` needs a cluster's whole
        # element set and a per-element extractor does not hold it.
        self._materialize_method_edges(ir)

        # Diagnostics read the built clusters, so they run after them. A rule
        # reads each field's type and options, which a shared type can hold.
        self._collect_diagnostics(resolve_shared_types(ir))

        ir["diagnostics"] = sorted(self._diagnostics, key=lambda d: d.get("code", ""))
        # The checksum hashes the finished IR, so it runs last.
        ir["checksum"] = self._compute_checksum(ir)
        return ir

    def _build_domain_metadata(self) -> dict[str, Any]:
        cfg = self._domain.config
        return {
            "camel_case_name": self._domain.camel_case_name,
            "command_processing": cfg["command_processing"],
            "event_processing": cfg["event_processing"],
            "identity_strategy": cfg["identity_strategy"],
            "identity_type": cfg["identity_type"],
            "name": self._domain.name,
            "normalized_name": self._domain.normalized_name,
        }

    @staticmethod
    def _extract_deprecated(element_cls: type[_ElementCls]) -> dict[str, str] | None:
        return getattr(getattr(element_cls, "meta_", None), "deprecated", None)

    @staticmethod
    def _resolved_fqn(target: type | str) -> str:
        """Return the FQN of an association or value object target class."""
        return fqn(IRBuilder._resolved_class(target))

    @staticmethod
    def _resolved_class(target: type | str) -> type:
        """Return an association or value object target class.

        Association (``HasOne``, ``HasMany``, ``Reference``) and embedded
        (``ValueObject``) fields hold their target as a class, or as a string
        name before resolution. IRBuilder requires an initialized domain, where
        every target is a class. The ``str`` check is a defensive guard.
        """
        assert not isinstance(target, str), (
            f"unresolved target {target!r}; IRBuilder requires an initialised domain"
        )
        return target

    def _extract_fields(self, cls: type[_ElementCls]) -> dict[str, Any]:
        """Return a dict that maps each declared field name to its sparse IR entry."""
        result: dict[str, Any] = {}
        field_meta: dict[str, Any] = getattr(cls, "__protean_field_meta__", {})

        for name, field_obj in sorted(declared_fields(cls).items()):
            spec = (
                field_obj.spec
                if isinstance(field_obj, ComputedField)
                else field_meta.get(name)
            )
            entry = self._field_entry(cls, field_obj, spec)
            if entry is None:
                continue
            if field_obj.computed:
                entry["computed"] = True
            owner = f"field `{cls.__name__}.{name}`"
            self._add_field_options(owner, field_obj, spec, entry)

            # A ``ResolvedField`` gets ``deprecated`` from its FieldSpec in
            # ``_extract_resolved_field``.
            if not isinstance(field_obj, ResolvedField):
                deprecated = getattr(field_obj, "deprecated", None)
                if deprecated is not None:
                    entry["deprecated"] = deprecated

            # Classic ``Field`` and ``ResolvedField`` both hold ``renamed_from``
            # on the field object, so it is read here for every field type.
            renamed_from = getattr(field_obj, "renamed_from", None)
            if renamed_from:
                entry["renamed_from"] = renamed_from

            self._name_shared_type(owner, field_obj, spec, entry)
            result[name] = dict(sorted(entry.items()))

        return result

    def _name_shared_type(
        self, owner: str, field_obj: Any, spec: Any | None, entry: dict[str, Any]
    ) -> None:
        """Replace what a field's shared type declares with ``shared_type``, and name its item's shared type.

        The entry keeps the keys its own declaration gives. A key whose value
        differs from the shared type's stays too, such as the ``max_length``
        of a generated identifier.
        """
        alias = getattr(spec, "_shared_alias", None)
        item = getattr(spec, "_content_shared_alias", None)
        if alias is None:
            if item is not None:
                entry["content_shared_type"] = self._collect_shared_type(
                    item, getattr(field_obj, "content_type", None)
                )
            return
        name = self._collect_shared_type(
            alias, getattr(field_obj, "_python_type", None)
        )
        own = typing.cast(Any, spec)._own_options
        self._drop_supplied_keys(entry, name, own)
        entry["shared_type"] = name
        # The merged entry adds the shared type's own of these two.
        entry.pop("validators", None)
        entry.pop("error_messages", None)
        if own.get("validators"):
            entry["validators"] = [
                validator_entry(validator, owner) for validator in own["validators"]
            ]
        if own.get("error_messages"):
            entry["error_messages"] = dict(own["error_messages"])

    def _drop_supplied_keys(
        self, entry: dict[str, Any], shared_name: str, own: Collection[str]
    ) -> None:
        """Remove each key of ``entry`` whose value equals the shared type's, except an option in ``own``."""
        supplied = shared_type_keys(shared_name, self._shared_types)
        for key, value in supplied.items():
            if key not in own and key in entry and entry[key] == value:
                del entry[key]

    def _collect_shared_type(self, alias: typing.TypeAliasType, resolved: Any) -> str:
        """Return the qualified name of ``alias``, and add its entry and that of each shared type inside it.

        ``resolved`` is the type the using field resolved for ``alias``.

        Raises:
            IncorrectUsageError: Another ``type`` statement has the same
                qualified name and a different entry, or a quoted type inside
                ``alias`` names different types in two classes.
        """
        name = f"{alias.__module__}.{alias.__name__}"
        is_known = self._shared_aliases.get(name) is alias
        if is_known and not holds_quoted_type(alias):
            return name
        entry = self._shared_type_entry(alias, resolved)
        if is_known and self._shared_types[name] != entry:
            raise IncorrectUsageError(
                f"The quoted type in the shared type `{alias.__name__}` of the "
                f"module `{alias.__module__}` names different types in two of "
                f"the classes that use it. Write the type without quotes."
            )
        if self._shared_types.setdefault(name, entry) != entry:
            raise IncorrectUsageError(
                f"Two `type` statements named `{alias.__name__}` in the module "
                f"`{alias.__module__}` declare different shared types. The IR "
                f"lists each shared type by its module and name, so rename one."
            )
        self._shared_aliases[name] = alias
        return name

    def _shared_type_entry(
        self, alias: typing.TypeAliasType, resolved: Any
    ) -> dict[str, Any]:
        """Return the ``shared_types`` entry of ``alias``, with no ``targets`` yet.

        The steps that build a field's entry build this one, and the keys that
        describe one field are then removed. A shared type built from another
        one names it, and holds only the options of its own ``field()``.
        """
        parts = read_shared_type(alias, resolved)
        info = FieldInfo.from_annotation(parts.spec.resolve_annotated())
        field = ResolvedField(alias.__name__, info, info.annotation)
        entry = self._extract_resolved_field(field, parts.spec)
        single = self._single_value_object(field._python_type)
        held = (
            ("value_object", single)
            if single is not None
            else self._collected_value_object(field)
        )
        if held is not None:
            self._set_value_object_keys(entry, *held)
        self._add_field_options(
            f"shared type `{alias.__name__}`", field, parts.spec, entry
        )
        for key in _FIELD_ONLY_KEYS:
            entry.pop(key, None)
        # The spec holds the pair of the whole chain, and only when the chain
        # sets both.
        for key in ("converter", "serializer"):
            entry.pop(key, None)
            if key in parts.own_options:
                entry[key] = callable_name(parts.own_options[key])
        if "min_length" not in parts.own_options:
            entry.pop("min_length", None)
        if parts.inner is not None:
            # An Enum base gives every member here, and the inner shared type
            # can allow fewer.
            if "choices" not in parts.own_options:
                entry.pop("choices", None)
            inner = self._collect_shared_type(parts.inner, resolved)
            self._drop_supplied_keys(entry, inner, parts.own_options)
            entry["shared_type"] = inner
        if parts.item is not None:
            entry["content_shared_type"] = self._collect_shared_type(
                parts.item, field.content_type
            )
        entry["name"] = alias.__name__
        return entry

    def _build_shared_types(self, clusters: dict[str, Any]) -> dict[str, Any]:
        """Return the shared types the built fields record, by qualified name.

        ``targets`` lists the aggregates whose identifier names the shared type
        in ``shared_type``.
        """
        targets: dict[str, list[str]] = {name: [] for name in self._shared_types}
        for agg_fqn, cluster in clusters.items():
            for field in cluster["aggregate"]["fields"].values():
                if field.get("identifier") and "shared_type" in field:
                    targets[field["shared_type"]].append(agg_fqn)
        return {
            name: dict(sorted({**entry, "targets": sorted(targets[name])}.items()))
            for name, entry in sorted(self._shared_types.items())
        }

    def _field_entry(
        self, cls: type[_ElementCls], field_obj: Any, spec: Any | None
    ) -> dict[str, Any] | None:
        """Return the unsorted IR entry of one declared field.

        Returns ``None`` for a field type the IR does not describe.
        """
        if isinstance(field_obj, (ValueObject, ValueObjectList)):
            return self._value_object_descriptor_entry(cls, field_obj)
        if isinstance(field_obj, (HasOne, HasMany)):
            return self._association_entry(field_obj)
        if isinstance(field_obj, Reference):
            return self._reference_entry(field_obj)
        if isinstance(field_obj, ResolvedField):
            return self._resolved_field_entry(cls, field_obj, spec)
        return None

    def _add_field_options(
        self, owner: str, field_obj: Any, spec: Any | None, entry: dict[str, Any]
    ) -> None:
        """Add ``init``, ``frozen``, ``timestamp``, ``error_messages``, ``validators``, ``converter`` and ``serializer``, each only when the field sets it.

        ``owner`` names the field in an error message.

        Raises:
            IncorrectUsageError: As ``validator_entry`` raises.
        """
        options = self._declared_options(field_obj, spec)
        if options.get("init") is False:
            entry["init"] = False
        if options.get("frozen"):
            entry["frozen"] = True
        if options.get("timestamp") is not None:
            entry["timestamp"] = options["timestamp"]
        if options.get("error_messages"):
            entry["error_messages"] = dict(options["error_messages"])
        if options.get("validators"):
            entry["validators"] = [
                validator_entry(validator, owner) for validator in options["validators"]
            ]
        conversion = options.get("conversion")
        if conversion is not None:
            entry["converter"] = callable_name(conversion.converter)
            entry["serializer"] = callable_name(conversion.serializer)

    @staticmethod
    def _declared_options(field_obj: Any, spec: Any | None) -> dict[str, Any]:
        """Return the options of ``_add_field_options`` that ``field_obj`` or its FieldSpec holds."""
        rules = child_rules(field_obj)
        if rules is not None:
            return {
                "init": rules.init,
                "frozen": rules.frozen,
                "error_messages": rules.error_messages,
                "validators": rules.validators,
            }
        if isinstance(field_obj, ResolvedField):
            # A field rebuilt from ``FieldInfo``, such as a fact event's, has no
            # FieldSpec, so ``init`` and ``timestamp`` come only from a spec.
            return {
                "init": getattr(spec, "init", True),
                "frozen": field_obj.frozen,
                "timestamp": getattr(spec, "time_role", None),
                "error_messages": field_obj._error_messages,
                "validators": field_obj._validators,
                "conversion": field_obj._conversion,
            }
        return {
            "error_messages": _authored_error_messages(field_obj),
            "validators": getattr(field_obj, "_validators", ()),
        }

    def _value_object_descriptor_entry(
        self, cls: Any, field_obj: ValueObject | ValueObjectList
    ) -> dict[str, Any]:
        """Return the IR entry of a ``ValueObject`` or ``ValueObjectList`` field.

        A ``ValueObjectList`` over a type other than a value object gives a
        ``standard`` list entry, which carries ``required`` as any other
        ``standard`` entry does. Either field holds ``None`` until it is set, so
        the entry of one that is not required is nullable.
        """
        held = self._held_value_object(cls, field_obj)
        if held is not None:
            entry = self._value_object_entry(*held)
        else:
            # Only a ``ValueObjectList`` over a non-value-object type holds none.
            content_type = typing.cast(ValueObjectList, field_obj).content_type
            entry = self._standard_collection_entry(list, content_type)
        if field_obj.required and (isinstance(field_obj, ValueObject) or held is None):
            entry["required"] = True
        if not field_obj.required:
            entry["nullable"] = True
        if field_obj.description:
            entry["description"] = field_obj.description
        return entry

    def _association_entry(self, field_obj: HasOne | HasMany) -> dict[str, Any]:
        """Return the IR entry of a ``HasOne`` or ``HasMany`` field.

        A ``HasOne`` descriptor is never required, so its entry is nullable. A
        ``HasOne`` built from an annotation is nullable when the annotation
        accepts ``None``.
        """
        entry: dict[str, Any] = {
            "kind": "has_one" if isinstance(field_obj, HasOne) else "has_many",
            "target": self._resolved_fqn(field_obj.to_cls),
        }
        if field_obj.via is not None:
            entry["via"] = field_obj.via
        rules = child_rules(field_obj)
        min_length = _child_list_floor(field_obj)
        if rules is not None and rules.min_length is not None:
            min_length = rules.min_length
        if min_length is not None:
            entry["min_length"] = min_length
        if rules is not None and rules.max_length is not None:
            entry["max_length"] = rules.max_length
        if isinstance(field_obj, HasOne) and (rules is None or rules.accepts_none):
            entry["nullable"] = True
        if field_obj.description:
            entry["description"] = field_obj.description
        return entry

    def _reference_entry(self, field_obj: Reference) -> dict[str, Any]:
        """Return the IR entry of a ``Reference`` field."""
        entry: dict[str, Any] = {
            "kind": "reference",
            "target": self._resolved_fqn(field_obj.to_cls),
            "linked_attribute": field_obj.linked_attribute,
        }
        if field_obj._auto_generated:
            entry["auto_generated"] = True
            entry["links"] = {
                field_obj.link_key(link): link
                for link, _ in sorted(field_obj.link_fields())
            }
        return entry

    def _value_object_entry(self, kind: str, vo_cls: type) -> dict[str, Any]:
        """Return the type keys of a field of a value-object kind.

        A collection kind also carries the value object's short name as
        ``content_type``. ``target`` holds the FQN, because two value objects in
        different modules can share a short name. ``fields`` holds the fields of
        a value object that no other section of the IR lists, because Protean
        built it from an entity or another value object. A copy that holds itself
        gets no ``fields`` inside its own, so the entry ends.
        """
        entry: dict[str, Any] = {"kind": kind, "target": self._resolved_fqn(vo_cls)}
        if kind != "value_object":
            entry["content_type"] = vo_cls.__name__
        if self._is_unlisted_copy(vo_cls) and vo_cls not in self._open_copies:
            self._open_copies.append(vo_cls)
            entry["fields"] = self._extract_fields(vo_cls)
            self._open_copies.pop()
        return entry

    def _is_unlisted_copy(self, vo_cls: type) -> bool:
        """Return whether Protean built ``vo_cls`` from another class and no domain element registers it."""
        # A subclass inherits the attribute and can declare fields of its own.
        if COPIED_FROM not in vars(vo_cls):
            return False
        # Every built class has the module ``abc``, so a registered one and an
        # unregistered one can share an FQN.
        records = self._domain._domain_registry._elements.get("VALUE_OBJECT", {})
        return all(record.cls is not vo_cls for record in records.values())

    def _standard_collection_entry(self, origin: type, item: Any) -> dict[str, Any]:
        """Return the type keys of a list, set or dict of anything but a value object.

        ``item`` is the item annotation, or a dict's value annotation. An item
        that can hold more than one type adds their names as ``content_types``. An
        item that accepts ``None`` adds ``content_nullable``, and an Enum item adds
        its sorted values as ``content_choices`` and its FQN as
        ``content_enum_type``.
        """
        entry: dict[str, Any] = {"kind": "standard", "type": _COLLECTION_TYPES[origin]}
        if item is None:
            return entry
        entry["content_type"] = self._python_type_name(item)
        names = ir_mapping.content_type_names(item)
        if len(names) > 1:
            entry["content_types"] = names
        if self._accepts_none(item):
            entry["content_nullable"] = True
        enum_cls = self._enum_class(item)
        if enum_cls is not None:
            entry["content_choices"] = [
                json_form(value)
                for value in self._sorted_choices(self._enum_values(enum_cls))
            ]
            entry["content_enum_type"] = fqn(enum_cls)
        return entry

    @staticmethod
    def _enum_class(python_type: Any) -> type[Enum] | None:
        """Return the Enum class ``python_type`` names, looking through ``None``, ``Annotated`` and ``type`` aliases."""
        base = ir_mapping.unwrap_type(python_type)
        if isinstance(base, type) and issubclass(base, Enum):
            return base
        return None

    @staticmethod
    def _enum_values(enum_cls: type[Enum]) -> tuple[Any, ...]:
        """Return the distinct member values of ``enum_cls``."""
        # Iterating a ``Flag`` skips its zero-valued and composite members, and
        # ``dict.fromkeys`` drops the repeated value of an alias.
        return tuple(dict.fromkeys(m.value for m in enum_cls.__members__.values()))

    def _resolved_field_entry(
        self, cls: Any, field: ResolvedField, spec: Any | None
    ) -> dict[str, Any]:
        """Return the IR entry of a ``ResolvedField`` declared on ``cls``."""
        entry = self._extract_resolved_field(field, spec)
        if getattr(cls, "element_type", None) in _STORED_IDENTITY_ELEMENTS:
            generated_length = generated_uuid_text_length(field, self._domain.config)
            if generated_length is not None:
                entry["max_length"] = generated_length
        held = self._held_value_object(cls, field)
        if held is not None:
            self._set_value_object_keys(entry, *held)
        return entry

    def _set_value_object_keys(
        self, entry: dict[str, Any], kind: str, vo_cls: type
    ) -> None:
        """Replace what ``entry`` says about the field's type with the keys of a value-object kind.

        The field's own metadata (default, description, deprecated) stays.
        """
        entry.pop("type", None)
        entry.pop("content_type", None)
        entry.update(self._value_object_entry(kind, vo_cls))

    def _held_value_object(self, cls: Any, field_obj: Any) -> tuple[str, type] | None:
        """Return the value-object kind of a field on ``cls`` and the value object it holds.

        The entry builder and the cluster map both read this, so a field's kind
        and its value object's cluster come from one place. Returns ``None`` for
        a field that holds no value object.
        """
        if isinstance(field_obj, ValueObject):
            return "value_object", self._resolved_class(field_obj.value_object_cls)
        if isinstance(field_obj, ValueObjectList):
            content = field_obj.content_type
            item: Any = (
                self._resolved_class(content.value_object_cls)
                if isinstance(content, ValueObject)
                else content
            )
            if _is_value_object_class(item):
                return "value_object_list", typing.cast(type, item)
            return None
        if not isinstance(field_obj, ResolvedField):
            return None
        single = self._field_value_object(cls, field_obj)
        if single is not None:
            return "value_object", single
        return self._collected_value_object(field_obj)

    def _collected_value_object(
        self, field_obj: ResolvedField
    ) -> tuple[str, type] | None:
        """Return the kind and the item class of a list, set or dict of value objects, or ``None``."""
        origin = self._collection_origin(field_obj._python_type)
        if origin is None:
            return None
        # ``list[Addr | None]`` holds ``Addr``, so the item's ``None`` arm is
        # stripped as for a single field.
        item = self._single_value_object(field_obj.content_type)
        if item is not None:
            return _VALUE_OBJECT_COLLECTION_KINDS[origin], item
        return None

    def _field_value_object(self, cls: Any, field: ResolvedField) -> type | None:
        """Return the value object class a single-value field holds, if any.

        In a command, an event or a value object, each ``ValueObject`` field
        resolves to a plain field. That field has the value object class as its
        type (``Addr`` or ``Addr | None``). A bare annotation such as ``addr:
        Addr`` gives the same type, on these elements and on an aggregate, an
        entity or a projection. Fields of any other element, list, set and dict
        fields, and
        unions of more than one type besides ``None`` (``Addr | str``) return
        ``None``.
        """
        if getattr(cls, "element_type", None) not in (
            DomainObjects.AGGREGATE,
            DomainObjects.ENTITY,
            DomainObjects.PROJECTION,
            DomainObjects.COMMAND,
            DomainObjects.EVENT,
            DomainObjects.VALUE_OBJECT,
        ):
            return None
        return self._single_value_object(field._python_type)

    @staticmethod
    def _single_value_object(python_type: Any) -> type | None:
        """Return the value object class ``python_type`` names on its own, if any.

        The check strips ``type`` statements, ``Annotated`` wrappers and ``None``
        union members. Any other type, including a union with a second
        non-``None`` member, returns ``None``.
        """
        if isinstance(python_type, typing.TypeAliasType):
            return IRBuilder._single_value_object(python_type.__value__)
        if typing.get_origin(python_type) is typing.Annotated:
            return IRBuilder._single_value_object(typing.get_args(python_type)[0])
        origin = typing.get_origin(python_type)
        if origin is _types.UnionType or origin is typing.Union:
            args = [a for a in typing.get_args(python_type) if a is not type(None)]
            if len(args) != 1:
                return None
            return IRBuilder._single_value_object(args[0])
        # ``list[Addr]`` and ``dict[str, Addr]`` are generic aliases, not classes,
        # so the class check returns ``None`` for them.
        return python_type if _is_value_object_class(python_type) else None

    def _extract_resolved_field(self, field: Any, spec: Any | None) -> dict[str, Any]:
        """Return the IR field dict of a ``ResolvedField`` and its FieldSpec, if any."""
        entry = self._resolved_type_entry(field)
        self._add_nullable(field, entry)
        self._add_identity_flags(field, entry)
        self._add_bounds(field, entry)
        self._add_behaviour_flags(field, entry)
        self._add_spec_attributes(field, spec, entry)
        self._add_default(field, spec, entry)
        return entry

    def _resolved_type_entry(self, field: Any) -> dict[str, Any]:
        """Return the kind and type keys of a resolved field's entry.

        A typed list, set or dict also has ``content_type``. The entry names a
        list, set or dict of value objects as ``standard``, and
        ``_resolved_field_entry`` gives it its value-object kind.
        """
        # ``__init_subclass__`` injects an auto-generated identifier with
        # ``field_kind="standard"``. The IR gives it the kind ``auto``, as it
        # gives an authored ``auto()`` field.
        if field._auto_generated and field.identifier:
            return {"kind": "auto", "type": self._identity_ir_type()}
        stored = field._stored_type
        # The annotation of a copied ``id`` is a union of every identity type,
        # so only the domain's setting says which one a value has.
        if field._added_id_copy:
            return {"kind": "standard", "type": self._identity_ir_type()}
        # The class of a field with a serializer is no IR type, so the entry
        # names the type the serializer returns.
        origin = self._collection_origin(stored)
        if origin is not None:
            return self._standard_collection_entry(origin, field._stored_content_type)
        return {
            "kind": "auto" if field.field_kind == "auto" else "standard",
            "type": ir_mapping.value_type_name(self._unwrap_type(stored)),
        }

    def _identity_ir_type(self) -> str:
        """Return the IR type that the domain's ``identity_type`` gives."""
        return IDENTITY_IR_TYPES[self._domain.config["identity_type"]]

    @staticmethod
    def _add_nullable(field: Any, entry: dict[str, Any]) -> None:
        """Add ``nullable`` when the field's annotation is a union with ``None``."""
        if IRBuilder._accepts_none(field._python_type):
            entry["nullable"] = True

    @staticmethod
    def _accepts_none(python_type: Any) -> bool:
        """Return whether ``python_type`` is a union with ``None``.

        The check looks through ``type`` statements and ``Annotated`` wrappers.
        """
        if isinstance(python_type, typing.TypeAliasType):
            return IRBuilder._accepts_none(python_type.__value__)
        origin = typing.get_origin(python_type)
        if origin is typing.Annotated:
            return IRBuilder._accepts_none(typing.get_args(python_type)[0])
        if origin is _types.UnionType or origin is typing.Union:
            return any(
                arg is type(None) or IRBuilder._accepts_none(arg)
                for arg in typing.get_args(python_type)
            )
        return False

    @staticmethod
    def _add_identity_flags(field: Any, entry: dict[str, Any]) -> None:
        """Add the sparse required, identifier, unique and auto-generated flags."""
        if field.required:
            entry["required"] = True
        if field.identifier:
            entry["identifier"] = True
        if field.unique and not field.identifier:
            # An identifier is already unique, so the IR leaves ``unique`` out.
            entry["unique"] = True
        if field._auto_generated:
            entry["auto_generated"] = True

    def _add_bounds(self, field: Any, entry: dict[str, Any]) -> None:
        """Add the sparse length, value, exclusive, precision and scale bounds, and the pattern."""
        for key in BOUND_KEYS:
            # Only a Decimal field's spec carries precision and scale.
            bound = getattr(field, key)
            if bound is None:
                continue
            if key in VALUE_BOUND_KEYS:
                bound = self._ir_bound(bound, entry["type"])
            entry[key] = bound
        if field.pattern is not None:
            entry["pattern"] = field.pattern

    @staticmethod
    def _add_behaviour_flags(field: Any, entry: dict[str, Any]) -> None:
        """Add the sparse sanitize, auto-now and description keys."""
        if field.sanitize:
            entry["sanitize"] = True
        if field.auto_now:
            entry["auto_now"] = True
        if field.auto_now_add:
            entry["auto_now_add"] = True
        if getattr(field, "description", None):
            entry["description"] = field.description

    @staticmethod
    def _add_spec_attributes(
        field: Any, spec: Any | None, entry: dict[str, Any]
    ) -> None:
        """Add choices, the Enum's name, transitions and deprecation markers."""
        IRBuilder._add_choices(field, spec, entry)

        if getattr(field, "transitions", None) is not None:
            entry["transitions"] = field.transitions

        if spec is not None and getattr(spec, "deprecated", None) is not None:
            entry["deprecated"] = spec.deprecated

    @staticmethod
    def _add_choices(field: Any, spec: Any | None, entry: dict[str, Any]) -> None:
        """Add ``choices``, and ``enum_type`` when the choices or the field's type are an Enum class."""
        choices = spec.choices if spec is not None else None
        enum_cls = (
            choices
            if isinstance(choices, type) and issubclass(choices, Enum)
            else IRBuilder._enum_class(field._python_type)
        )
        if spec is not None and choices is not None:
            entry["choices"] = IRBuilder._choices_list(
                field, _choice_values(choices, spec.python_type)
            )
        elif enum_cls is not None:
            entry["choices"] = IRBuilder._choices_list(
                field, IRBuilder._enum_values(enum_cls)
            )
        if enum_cls is not None:
            entry["enum_type"] = fqn(enum_cls)

    @staticmethod
    def _choices_list(field: Any, choices: tuple[Any, ...]) -> list[Any]:
        """Return a field's choices as a list of JSON values sorted by value.

        Values that compare with each other sort by value, and equal values of
        different types sort by type name. Values that do not all compare, such
        as strings mixed with numbers, sort by type name and then by value, with
        naive datetimes before timezone-aware ones. Each
        sorted value then goes through the field's ``as_dict``, as a default
        does: a ``decimal.Decimal`` becomes a decimal string and a date or
        datetime an ISO 8601 string.
        """
        return [field.as_dict(value) for value in IRBuilder._sorted_choices(choices)]

    @staticmethod
    def _sorted_choices(choices: tuple[Any, ...]) -> list[Any]:
        """Return ``choices`` in the order ``_choices_list`` gives them, before serialization."""
        values = [IRBuilder._orderable_choice(value) for value in choices]

        def type_name(value: Any) -> str:
            return type(value).__name__

        def is_aware(value: Any) -> bool:
            # Python cannot compare a naive datetime with an aware one.
            return isinstance(value, _dt.datetime) and value.utcoffset() is not None

        try:
            # Python's sort is stable, so the second sort keeps the type-name
            # order among equal values such as ``True`` and ``1``.
            ordered = sorted(sorted(values, key=type_name))
        except TypeError:
            ordered = sorted(values, key=lambda v: (type_name(v), is_aware(v), v))
        return ordered

    @staticmethod
    def _orderable_choice(value: Any) -> Any:
        """Return ``value`` in a form that sorts with the other choices.

        An Enum member becomes its value. A non-finite number and any value
        that is not a string, number, date or datetime becomes ``str(value)``.
        """
        if isinstance(value, Enum):
            value = value.value
        if isinstance(value, float | decimal.Decimal) and not math.isfinite(value):
            return str(value)
        if isinstance(value, bool | int | float | str | decimal.Decimal | _dt.date):
            return value
        return str(value)

    def _add_default(self, field: Any, spec: Any | None, entry: dict[str, Any]) -> None:
        """Add the field's default, when it has one."""
        # The FieldSpec holds the default as declared. ``_default_entry`` passes
        # a default that JSON cannot encode (a custom type instance, a
        # ``decimal.Decimal``) through the field's ``default_as_dict``. The
        # persistence and event paths use the same serialization.
        if spec is not None:
            if spec.default is not _UNSET:
                entry["default"] = self._default_entry(field, spec.default)
            elif spec.default_factory is not None:
                entry["default"] = "<callable>"
        elif field.default is not None:
            # Generated elements (a fact event, a value object projected from an
            # entity) rebuild their fields from ``FieldInfo`` and carry no spec.
            # A custom default then arrives here as a live instance and needs the
            # same serialization.
            entry["default"] = self._default_entry(field, field.default)

    def _default_entry(self, field: Any, default: Any) -> Any:
        """Return the IR value of a default, or ``"<callable>"`` for a callable."""
        if callable(default):
            return "<callable>"
        return self._serialize_default(field, default)

    @staticmethod
    def _ir_bound(value: Any, ir_type: str) -> Any:
        """Return a JSON-encodable form of a value bound, inclusive or exclusive."""
        return ir_mapping.ir_bound(value, ir_type)

    @staticmethod
    def _serialize_default(field: Any, default: Any) -> Any:
        """Return a JSON-encodable form of a field's default.

        The IR is written out as JSON (and hashed into the canonical baselines),
        so a default that JSON cannot encode, such as a custom type instance or
        a ``decimal.Decimal``, goes through the field's ``default_as_dict``. The
        default of a field with a converter takes its stored form. Any other
        JSON-native default comes back unchanged.
        """
        return field.default_as_dict(default)

    @staticmethod
    def _unwrap_type(python_type: type | None) -> type | None:
        """Return the base concrete type under a ``type`` statement, a union, ``Literal`` or ``Annotated``."""
        return ir_mapping.unwrap_type(python_type)

    @staticmethod
    def _literal_type(literal_args: tuple[Any, ...]) -> type:
        """Return the type of a ``Literal``'s values."""
        return ir_mapping.literal_type(literal_args)

    def _collection_origin(self, python_type: Any) -> type | None:
        """Return ``list``, ``set`` or ``dict`` for a field of that collection, else ``None``.

        Bare ``dict``, ``dict[K, V]`` (from ``Dict(value_type=...)``) and
        ``dict | list`` (from an untyped ``Dict()`` field) count as a dict.
        """
        base = self._unwrap_type(python_type)
        if base is dict or typing.get_origin(base) is dict:
            return dict
        origin = typing.get_origin(python_type)
        if (
            origin is _types.UnionType or origin is typing.Union
        ) and dict in typing.get_args(python_type):
            return dict
        base_origin = typing.get_origin(base) or base
        return base_origin if base_origin in (list, set) else None

    @staticmethod
    def _python_type_name(python_type: Any) -> str:
        """Return the IR ``content_type`` name of a collection's item type."""
        return ir_mapping.content_type_name(python_type)

    @staticmethod
    def _extract_invariants(
        element_cls: type[_ElementCls],
    ) -> dict[str, list[dict[str, str]]]:
        """Return the pre and post invariants of ``element_cls`` as ``{"name", "hash"}`` entries sorted by name.

        An entry leaves out ``hash`` when Python cannot return the method's source.
        """
        invariants = getattr(element_cls, "_invariants", {})
        result: dict[str, list[dict[str, str]]] = {}
        for stage in ("post", "pre"):
            entries = []
            for name, method in sorted(invariants.get(stage, {}).items()):
                entry = {"name": name}
                digest = source_hash(method)
                if digest is not None:
                    entry["hash"] = digest
                entries.append(entry)
            result[stage] = entries
        return result

    def _extract_indexes(self, cls: type[_ElementCls]) -> list[dict[str, Any]]:
        """Return a JSON-safe summary of the element's portable index declarations.

        A ``where`` partial predicate appears as ``partial: true``. The rendered
        DDL (``protean schema render --indexes``) carries the exact predicate.
        """
        declared = getattr(getattr(cls, "meta_", None), "indexes", ()) or ()
        return [self._index_entry(idx) for idx in declared if isinstance(idx, Index)]

    @staticmethod
    def _raw_index_entry(idx: RawIndex) -> dict[str, Any]:
        """Return the IR summary of a ``RawIndex`` declaration."""
        raw_entry: dict[str, Any] = {
            "raw": True,
            "dialect": idx.dialect,
            "ddl": idx.ddl,
        }
        if idx.name:
            raw_entry["name"] = idx.name
        return raw_entry

    @staticmethod
    def _index_entry(idx: Index) -> dict[str, Any]:
        """Return the IR summary of an ``Index`` declaration."""
        entry: dict[str, Any] = {
            "fields": list(idx.fields),
            "unique": idx.unique,
        }
        if idx.name:
            entry["name"] = idx.name
        if idx.desc:
            entry["desc"] = list(idx.desc)
        if idx.include:
            entry["include"] = list(idx.include)
        if idx.where is not None:
            entry["partial"] = True
        return entry

    def _extract_aggregate(self, cls: type[_ElementCls], record: Any) -> dict[str, Any]:
        entry: dict[str, Any] = {}

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        if cls.meta_.is_event_sourced:
            projections = getattr(cls, "_projections", {})
            if projections:
                apply_handlers: dict[str, str] = {}
                for event_fqn, methods in sorted(projections.items()):
                    for method in methods:
                        apply_handlers[event_fqn] = method.__name__
                entry["apply_handlers"] = dict(sorted(apply_handlers.items()))

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        entry["element_type"] = "AGGREGATE"
        entry["fields"] = self._extract_fields(cls)
        entry["fqn"] = fqn(cls)
        entry["identity_field"] = getattr(cls, _ID_FIELD_NAME, "id")

        indexes = self._extract_indexes(cls)
        if indexes:
            entry["indexes"] = indexes

        entry["invariants"] = self._extract_invariants(cls)
        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        options: dict[str, Any] = {
            "auto_add_id_field": cls.meta_.auto_add_id_field,
            "fact_events": cls.meta_.fact_events,
            "is_event_sourced": cls.meta_.is_event_sourced,
            "limit": cls.meta_.limit,
            "provider": cls.meta_.database,
            "schema_name": cls.meta_.schema_name,
            "stream_category": cls.meta_.stream_category,
        }
        # ``reserved`` appears only when declared, so an aggregate without it
        # keeps its IR. Sorting keeps the snapshot stable for comparison.
        reserved = getattr(cls.meta_, "reserved", ())
        if reserved:
            options["reserved"] = sorted(set(reserved))
        entry["options"] = dict(sorted(options.items()))

        return dict(sorted(entry.items()))

    def _extract_entity(self, cls: type[_ElementCls], record: Any) -> dict[str, Any]:
        entry: dict[str, Any] = {}

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        entry["element_type"] = "ENTITY"
        entry["fields"] = self._extract_fields(cls)
        entry["fqn"] = fqn(cls)
        entry["identity_field"] = getattr(cls, _ID_FIELD_NAME, "id")

        indexes = self._extract_indexes(cls)
        if indexes:
            entry["indexes"] = indexes

        entry["invariants"] = self._extract_invariants(cls)
        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        entry["options"] = dict(
            sorted(
                {
                    "auto_add_id_field": cls.meta_.auto_add_id_field,
                    "limit": cls.meta_.limit,
                    "provider": element_database(cls),
                    "schema_name": cls.meta_.schema_name,
                }.items()
            )
        )

        agg_cls = getattr(cls.meta_, "aggregate_cluster", None)
        if agg_cls is not None:
            entry["part_of"] = fqn(agg_cls)

        return dict(sorted(entry.items()))

    def _extract_value_object(
        self, cls: type[_ElementCls], record: Any, aggregate_fqn: str | None = None
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {}

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        entry["element_type"] = "VALUE_OBJECT"
        entry["fields"] = self._extract_fields(cls)
        entry["fqn"] = fqn(cls)
        entry["invariants"] = self._extract_invariants(cls)
        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        if aggregate_fqn is not None:
            entry["part_of"] = aggregate_fqn

        return dict(sorted(entry.items()))

    def _extract_command(self, cls: type[_ElementCls], record: Any) -> dict[str, Any]:
        entry: dict[str, Any] = {}
        entry["__type__"] = getattr(cls, "__type__", "")
        entry["__version__"] = getattr(cls, "__version__", 1)

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        entry["element_type"] = "COMMAND"
        entry["fields"] = self._extract_fields(cls)
        entry["fqn"] = fqn(cls)
        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        agg_cls = self._resolve_aggregate_cls(cls)
        if agg_cls is not None:
            entry["part_of"] = fqn(agg_cls)

        return dict(sorted(entry.items()))

    def _extract_event(self, cls: type[_ElementCls], record: Any) -> dict[str, Any]:
        entry: dict[str, Any] = {}
        entry["__type__"] = getattr(cls, "__type__", "")
        entry["__version__"] = getattr(cls, "__version__", 1)

        if record.auto_generated:
            entry["auto_generated"] = True

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        superseded_by = getattr(cls.meta_, "superseded_by", None)
        if superseded_by is not None:
            entry["superseded_by"] = (
                fqn(superseded_by) if isinstance(superseded_by, type) else superseded_by
            )

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        entry["element_type"] = "EVENT"
        entry["fields"] = self._extract_fields(cls)
        entry["fqn"] = fqn(cls)
        entry["is_fact_event"] = getattr(cls.meta_, "is_fact_event", False)
        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        agg_cls = self._resolve_aggregate_cls(cls)
        if agg_cls is not None:
            entry["part_of"] = fqn(agg_cls)

        if getattr(cls.meta_, "published", False):
            entry["published"] = True

        return dict(sorted(entry.items()))

    @staticmethod
    def _extract_resilience_policy(
        element_cls: type[_ElementCls],
    ) -> dict[str, Any] | None:
        """Return the handler's deadline and retry policy as a sparse IR dict.

        Returns ``None`` when no resilience option is set.
        """
        meta = getattr(element_cls, "meta_", None)
        policy: dict[str, Any] = {}

        timeout = getattr(meta, "timeout", None)
        if timeout is not None:
            if isinstance(timeout, _dt.timedelta):
                policy["timeout"] = timeout.total_seconds()
            else:
                policy["timeout"] = float(timeout)

        for key in ("backoff", "retries"):
            value = getattr(meta, key, None)
            if value is not None:
                policy[key] = value

        retry_exceptions = getattr(meta, "retry_exceptions", None)
        if retry_exceptions is not None:
            policy["retry_exceptions"] = sorted(
                IRBuilder._retry_exception_name(exc) for exc in retry_exceptions
            )

        return dict(sorted(policy.items())) if policy else None

    @staticmethod
    def _retry_exception_name(exc: Any) -> str:
        """Return the name a ``retry_exceptions`` entry is serialized under."""
        if isinstance(exc, str):
            return exc
        if isinstance(exc, type):
            return fqn(exc)
        # This serializes a misconfigured entry, such as an exception instance in
        # place of its class, as its class. IR materialization then does not
        # crash with an opaque AttributeError.
        return fqn(type(exc))

    def _extract_handler_map(self, cls: type[_ElementCls]) -> dict[str, list[str]]:
        handlers = getattr(cls, "_handlers", {})
        result: dict[str, list[str]] = {}
        for type_key, methods in sorted(handlers.items()):
            result[type_key] = sorted(m.__name__ for m in methods)
        return result

    def _extract_subscription(self, cls: type[_ElementCls]) -> dict[str, Any]:
        sub_type = getattr(cls.meta_, "subscription_type", None)
        sub_profile = getattr(cls.meta_, "subscription_profile", None)
        sub_config = getattr(cls.meta_, "subscription_config", {})
        return {
            "config": sub_config if sub_config else {},
            "profile": self._subscription_option_name(sub_profile),
            "type": self._subscription_option_name(sub_type),
        }

    @staticmethod
    def _subscription_option_name(value: Any) -> str | None:
        """Return a subscription option's lower-case name, or ``None`` if unset.

        Handler Meta takes either the enum member or its name as a string, so
        both spellings record the same IR value. An unknown string is recorded
        as declared, lower-cased. An empty string is recorded as ``None``, the
        same as an unset option. Any other value is recorded as
        ``str(value).lower()``.
        """
        name = value.value if isinstance(value, Enum) else value
        if name is None:
            return None
        return str(name).lower() or None

    def _extract_command_handler(
        self, cls: type[_ElementCls], record: Any
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {}

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        entry["element_type"] = "COMMAND_HANDLER"
        entry["fqn"] = fqn(cls)
        entry["handlers"] = self._extract_handler_map(cls)
        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        agg_cls = self._resolve_aggregate_cls(cls)
        if agg_cls is not None:
            entry["part_of"] = fqn(agg_cls)

        resilience = self._extract_resilience_policy(cls)
        if resilience is not None:
            entry["resilience"] = resilience

        entry["stream_category"] = getattr(cls.meta_, "stream_category", None)
        sequential_by = getattr(cls.meta_, "sequential_by", None)
        if sequential_by is not None:
            entry["sequential_by"] = sequential_by
        entry["subscription"] = self._extract_subscription(cls)

        return dict(sorted(entry.items()))

    def _extract_event_handler(
        self, cls: type[_ElementCls], record: Any
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {}

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        entry["element_type"] = "EVENT_HANDLER"
        entry["fqn"] = fqn(cls)
        entry["handlers"] = self._extract_handler_map(cls)
        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        agg_cls = self._resolve_aggregate_cls(cls)
        if agg_cls is not None:
            entry["part_of"] = fqn(agg_cls)

        resilience = self._extract_resilience_policy(cls)
        if resilience is not None:
            entry["resilience"] = resilience

        entry["source_stream"] = getattr(cls.meta_, "source_stream", None)
        entry["stream_category"] = getattr(cls.meta_, "stream_category", None)
        sequential_by = getattr(cls.meta_, "sequential_by", None)
        if sequential_by is not None:
            entry["sequential_by"] = sequential_by
        entry["subscription"] = self._extract_subscription(cls)

        return dict(sorted(entry.items()))

    def _extract_application_service(
        self, cls: type[_ElementCls], record: Any
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {}

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        entry["element_type"] = "APPLICATION_SERVICE"
        entry["fqn"] = fqn(cls)
        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        agg_cls = self._resolve_aggregate_cls(cls)
        if agg_cls is not None:
            entry["part_of"] = fqn(agg_cls)

        return dict(sorted(entry.items()))

    def _extract_repository(
        self, cls: type[_ElementCls], record: Any
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {}

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        database = cls.meta_.database_type
        if database != "ALL":
            entry["database"] = database

        entry["element_type"] = "REPOSITORY"
        entry["fqn"] = fqn(cls)
        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        agg_cls = self._resolve_aggregate_cls(cls)
        if agg_cls is not None:
            entry["part_of"] = fqn(agg_cls)

        return dict(sorted(entry.items()))

    def _extract_database_model(
        self, cls: type[_ElementCls], record: Any
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {}

        database = cls.meta_.database_type
        if database is not None:
            entry["database"] = database

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        served = getattr(cls.meta_, "part_of", None)
        if isinstance(served, type):
            entry["element"] = fqn(served)

        entry["element_type"] = "DATABASE_MODEL"
        entry["fqn"] = fqn(cls)

        raw_indexes = [
            self._raw_index_entry(idx)
            for idx in getattr(cls.meta_, "indexes", ()) or ()
            if isinstance(idx, RawIndex)
        ]
        if raw_indexes:
            entry["indexes"] = raw_indexes

        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        # A projection's model has no aggregate, so it names its projection.
        owner = self._resolve_aggregate_cls(cls) or served
        if isinstance(owner, type):
            entry["part_of"] = fqn(owner)

        schema_name = getattr(cls.meta_, "schema_name", None)
        if schema_name is not None:
            entry["schema_name"] = schema_name

        stored_names = renamed_stored_names(cast("type[BaseDatabaseModel]", cls))
        if stored_names:
            entry["stored_names"] = stored_names

        return dict(sorted(entry.items()))

    def _extract_projection(
        self, cls: type[_ElementCls], record: Any
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {}

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        entry["element_type"] = "PROJECTION"
        entry["fields"] = self._extract_fields(cls)
        entry["fqn"] = fqn(cls)
        entry["identity_field"] = getattr(cls, _ID_FIELD_NAME, None)

        indexes = self._extract_indexes(cls)
        if indexes:
            entry["indexes"] = indexes

        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        order_by = getattr(cls.meta_, "order_by", ())
        entry["options"] = dict(
            sorted(
                {
                    "cache": getattr(cls.meta_, "cache", None),
                    "externally_populated": getattr(
                        cls.meta_, "externally_populated", False
                    ),
                    "limit": getattr(cls.meta_, "limit", 100),
                    "order_by": list(order_by) if order_by else [],
                    "provider": cls.meta_.database,
                    "schema_name": getattr(cls.meta_, "schema_name", None),
                }.items()
            )
        )

        return dict(sorted(entry.items()))

    def _extract_projector(self, cls: type[_ElementCls], record: Any) -> dict[str, Any]:
        entry: dict[str, Any] = {}

        aggregates = getattr(cls.meta_, "aggregates", [])
        entry["aggregates"] = sorted(fqn(a) for a in aggregates) if aggregates else []

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        entry["element_type"] = "PROJECTOR"
        entry["fqn"] = fqn(cls)
        entry["handlers"] = self._extract_handler_map(cls)
        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        projector_for = getattr(cls.meta_, "projector_for", None)
        if projector_for is not None:
            entry["projector_for"] = fqn(projector_for)

        sequential_by = getattr(cls.meta_, "sequential_by", None)
        if sequential_by is not None:
            entry["sequential_by"] = sequential_by

        entry["stream_categories"] = sorted(getattr(cls.meta_, "stream_categories", []))
        entry["subscription"] = self._extract_subscription(cls)

        return dict(sorted(entry.items()))

    def _extract_query(self, cls: type[_ElementCls], record: Any) -> dict[str, Any]:
        entry: dict[str, Any] = {}
        entry["__type__"] = getattr(cls, "__type__", "")

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        entry["element_type"] = "QUERY"
        entry["fields"] = self._extract_fields(cls)
        entry["fqn"] = fqn(cls)
        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        part_of = getattr(cls.meta_, "part_of", None)
        if part_of is not None:
            entry["part_of"] = fqn(part_of)

        return dict(sorted(entry.items()))

    def _extract_query_handler(
        self, cls: type[_ElementCls], record: Any
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {}

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        entry["element_type"] = "QUERY_HANDLER"
        entry["fqn"] = fqn(cls)
        entry["handlers"] = self._extract_handler_map(cls)
        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        part_of = getattr(cls.meta_, "part_of", None)
        if part_of is not None:
            entry["part_of"] = fqn(part_of)

        return dict(sorted(entry.items()))

    def _build_projections(self) -> dict[str, Any]:
        """Return the projections section, keyed by projection FQN."""
        registry = self._domain._domain_registry
        projections: dict[str, Any] = {}

        for record in registry._elements.get("PROJECTION", {}).values():
            proj_cls = record.cls
            proj_fqn = fqn(proj_cls)
            projections[proj_fqn] = {
                "database_models": {},
                "projection": self._extract_projection(proj_cls, record),
                "projectors": {},
                "queries": {},
                "query_handlers": {},
            }

        self._attach_to_projections(
            projections,
            "PROJECTOR",
            "projector_for",
            "projectors",
            self._extract_projector,
        )
        self._attach_to_projections(
            projections, "QUERY", "part_of", "queries", self._extract_query
        )
        self._attach_to_projections(
            projections,
            "QUERY_HANDLER",
            "part_of",
            "query_handlers",
            self._extract_query_handler,
        )
        self._attach_to_projections(
            projections,
            "DATABASE_MODEL",
            "part_of",
            "database_models",
            self._extract_database_model,
        )

        for proj in projections.values():
            # A projection with no database model carries no section, so the
            # IR of a domain that registers none is unchanged.
            if not proj["database_models"]:
                del proj["database_models"]
            for section in (
                "database_models",
                "projectors",
                "queries",
                "query_handlers",
            ):
                if section in proj:
                    proj[section] = dict(sorted(proj[section].items()))

        return dict(sorted(projections.items()))

    def _attach_to_projections(
        self,
        projections: dict[str, Any],
        element_type: str,
        owner_option: str,
        section: str,
        extract: Callable[[type[_ElementCls], Any], dict[str, Any]],
    ) -> None:
        """Add each element of ``element_type`` to its projection's ``section``.

        An element whose ``owner_option`` is unset, or names a class that is not
        a registered projection, is left out.
        """
        registry = self._domain._domain_registry
        for record in registry._elements.get(element_type, {}).values():
            cls = record.cls
            owner = getattr(cls.meta_, owner_option, None)
            if owner is None:
                continue
            proj_fqn = fqn(owner)
            if proj_fqn in projections:
                projections[proj_fqn][section][fqn(cls)] = extract(cls, record)

    def _extract_domain_service(
        self, cls: type[_ElementCls], record: Any
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {}

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        entry["element_type"] = "DOMAIN_SERVICE"
        entry["fqn"] = fqn(cls)
        entry["invariants"] = self._extract_invariants(cls)
        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        part_of = getattr(cls.meta_, "part_of", None)
        if part_of is not None:
            if isinstance(part_of, (list, tuple)):
                entry["part_of"] = sorted(fqn(a) for a in part_of)
            else:
                entry["part_of"] = [fqn(part_of)]

        return dict(sorted(entry.items()))

    def _extract_process_manager(
        self, cls: type[_ElementCls], record: Any
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {}

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        entry["element_type"] = "PROCESS_MANAGER"
        entry["fields"] = self._extract_fields(cls)
        entry["fqn"] = fqn(cls)

        handlers = getattr(cls, "_handlers", {})
        pm_handlers: dict[str, Any] = {}
        for type_key, methods in sorted(handlers.items()):
            method_entry: dict[str, Any] = {}
            first_method = next(iter(methods))
            correlate = getattr(first_method, "_correlate", None)
            if isinstance(correlate, dict):
                method_entry["correlate"] = correlate
            elif correlate:
                method_entry["correlate"] = str(correlate)
            method_entry["end"] = getattr(first_method, "_end", False)
            method_entry["methods"] = sorted(m.__name__ for m in methods)
            method_entry["start"] = getattr(first_method, "_start", False)
            pm_handlers[type_key] = method_entry
        entry["handlers"] = pm_handlers

        entry["module"] = cls.__module__
        entry["name"] = cls.__name__

        entry["stream_categories"] = sorted(getattr(cls.meta_, "stream_categories", []))
        entry["stream_category"] = getattr(cls.meta_, "stream_category", None)
        sequential_by = getattr(cls.meta_, "sequential_by", None)
        if sequential_by is not None:
            entry["sequential_by"] = sequential_by
        entry["subscription"] = self._extract_subscription(cls)

        transition_cls = getattr(cls, "_transition_event_cls", None)
        if transition_cls is not None:
            entry["transition_event"] = {
                "__type__": getattr(transition_cls, "__type__", ""),
                "fqn": fqn(transition_cls),
            }

        return dict(sorted(entry.items()))

    def _extract_subscriber(
        self, cls: type[_ElementCls], record: Any
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {}
        entry["broker"] = getattr(cls.meta_, "broker", "default")

        deprecated = self._extract_deprecated(cls)
        if deprecated is not None:
            entry["deprecated"] = deprecated

        doc = (cls.__doc__ or "").strip()
        if doc:
            entry["description"] = doc

        entry["element_type"] = "SUBSCRIBER"
        entry["fqn"] = fqn(cls)
        entry["module"] = cls.__module__
        entry["name"] = cls.__name__
        entry["stream"] = getattr(cls.meta_, "stream", None)

        return dict(sorted(entry.items()))

    def _build_flows(self) -> dict[str, Any]:
        """Return the flows section, keyed by section and then by element FQN."""
        registry = self._domain._domain_registry
        flows: dict[str, Any] = {
            "domain_services": {},
            "process_managers": {},
            "subscribers": {},
        }

        for record in registry._elements.get("DOMAIN_SERVICE", {}).values():
            cls = record.cls
            flows["domain_services"][fqn(cls)] = self._extract_domain_service(
                cls, record
            )

        for record in registry._elements.get("PROCESS_MANAGER", {}).values():
            cls = record.cls
            flows["process_managers"][fqn(cls)] = self._extract_process_manager(
                cls, record
            )

        for record in registry._elements.get("SUBSCRIBER", {}).values():
            cls = record.cls
            flows["subscribers"][fqn(cls)] = self._extract_subscriber(cls, record)

        for section, entries in flows.items():
            flows[section] = dict(sorted(entries.items()))

        return flows

    @staticmethod
    def _resolve_aggregate_cls(element_cls: type[_ElementCls]) -> type | None:
        """Return the root aggregate class of an element, or ``None``.

        The resolver sets ``aggregate_cluster`` on entities, commands and events.
        A fact event generated after cluster assignment has none, so the lookup
        then follows the ``part_of`` chain.
        """
        agg: type | None = getattr(element_cls.meta_, "aggregate_cluster", None)
        if agg is not None:
            return agg

        part_of = getattr(element_cls.meta_, "part_of", None)
        while part_of is not None:
            if isinstance(part_of, type) and issubclass(part_of, BaseAggregate):
                return part_of
            part_of = getattr(getattr(part_of, "meta_", None), "part_of", None)
        return None

    def _build_vo_cluster_map(self) -> dict[str, type]:
        """Return value object FQN -> aggregate class.

        The resolver sets no ``aggregate_cluster`` on a value object, so four
        steps derive its cluster. A later step never moves a value object that an
        earlier step placed.

        1. A value object that declares ``part_of`` goes to that aggregate.
        2. An aggregate or entity places each value object it holds in its
           aggregate's cluster.
        3. A command or event places each value object it holds in the
           message's aggregate cluster.
        4. A placed value object places each value object it holds in its own
           cluster. This step runs breadth-first from the value objects the
           first three steps placed.

        A field holds a value object when its kind is ``value_object``,
        ``value_object_list``, ``value_object_set`` or ``value_object_dict``,
        whatever the field's declaration form.
        """
        vo_map: dict[str, type] = {}
        self._map_part_of_value_objects(vo_map)
        self._map_embedded_value_objects(vo_map)
        self._map_message_value_objects(vo_map)
        self._map_nested_value_objects(vo_map)
        return vo_map

    def _map_embedded_value_objects(self, vo_map: dict[str, type]) -> None:
        """Add to ``vo_map`` each value object an aggregate or entity field embeds.

        A value object already in ``vo_map`` keeps its cluster.
        """
        registry = self._domain._domain_registry
        for element_type in ("AGGREGATE", "ENTITY"):
            for record in registry._elements.get(element_type, {}).values():
                owner_cls = record.cls
                # An entity holds ``aggregate_cluster``, and an aggregate falls
                # back to itself.
                agg_cls = getattr(owner_cls.meta_, "aggregate_cluster", owner_cls)

                for vo_cls in self._held_value_objects(owner_cls):
                    vo_map.setdefault(self._resolved_fqn(vo_cls), agg_cls)

    def _map_part_of_value_objects(self, vo_map: dict[str, type]) -> None:
        """Add to ``vo_map`` each value object that declares ``part_of``.

        A value object already in ``vo_map`` keeps its cluster.
        """
        registry = self._domain._domain_registry
        for record in registry._elements.get("VALUE_OBJECT", {}).values():
            vo_fqn = fqn(record.cls)
            if vo_fqn not in vo_map:
                part_of = getattr(record.cls.meta_, "part_of", None)
                if part_of is not None:
                    vo_map[vo_fqn] = part_of

    def _map_message_value_objects(self, vo_map: dict[str, type]) -> None:
        """Add to ``vo_map`` each value object a command or event field holds.

        A value object already in ``vo_map`` keeps its cluster. When messages of two
        aggregates hold the same value object, the first message scanned wins:
        commands are scanned before events, each in registration order.
        Messages with no resolvable aggregate, such as an abstract base event,
        are skipped.
        """
        registry = self._domain._domain_registry
        for element_type in ("COMMAND", "EVENT"):
            for record in registry._elements.get(element_type, {}).values():
                message_cls = record.cls
                agg_cls = self._resolve_aggregate_cls(message_cls)
                if agg_cls is None:
                    continue
                for vo_cls in self._held_value_objects(message_cls):
                    vo_map.setdefault(self._resolved_fqn(vo_cls), agg_cls)

    def _map_nested_value_objects(self, vo_map: dict[str, type]) -> None:
        """Add to ``vo_map`` each value object that a placed value object holds.

        The walk is breadth-first: it starts from the value objects already in
        ``vo_map``, in the order they were placed, and queues each value object
        it places behind them. A value object already in ``vo_map`` keeps its
        cluster and is not visited again, so a cycle or a self-reference ends.
        The walk visits only registered value objects: an unregistered value
        object is placed but its fields are not followed, whether an earlier
        step or the walk placed it.
        """
        registry = self._domain._domain_registry
        registered = {
            fqn(record.cls): record.cls
            for record in registry._elements.get("VALUE_OBJECT", {}).values()
        }
        queue: deque[type] = deque(
            registered[vo_fqn] for vo_fqn in vo_map if vo_fqn in registered
        )
        while queue:
            holder_cls = queue.popleft()
            agg_cls = vo_map[fqn(holder_cls)]
            for vo_cls in self._held_value_objects(holder_cls):
                vo_fqn = self._resolved_fqn(vo_cls)
                if vo_fqn not in vo_map:
                    vo_map[vo_fqn] = agg_cls
                    if vo_fqn in registered:
                        queue.append(registered[vo_fqn])

    def _held_value_objects(self, holder_cls: Any) -> list[type]:
        """Return the value object classes the fields of ``holder_cls`` hold, in declaration order."""
        held = (
            self._held_value_object(holder_cls, field_obj)
            for field_obj in declared_fields(holder_cls).values()
        )
        return [vo_cls for _, vo_cls in filter(None, held)]

    def _build_clusters(self) -> dict[str, Any]:
        """Return the clusters section, keyed by aggregate FQN."""
        registry = self._domain._domain_registry
        clusters: dict[str, Any] = {}

        # Internal framework aggregates such as Outbox get no cluster.
        for record in registry._elements.get("AGGREGATE", {}).values():
            if record.internal:
                continue

            agg_cls = record.cls
            agg_fqn = fqn(agg_cls)

            clusters[agg_fqn] = {
                "aggregate": self._extract_aggregate(agg_cls, record),
                "application_services": {},
                "command_handlers": {},
                "commands": {},
                "database_models": {},
                "entities": {},
                "event_handlers": {},
                "events": {},
                "repositories": {},
                "value_objects": {},
            }

        sections = (
            ("ENTITY", "entities", self._extract_entity),
            ("COMMAND", "commands", self._extract_command),
            ("EVENT", "events", self._extract_event),
            ("COMMAND_HANDLER", "command_handlers", self._extract_command_handler),
            ("EVENT_HANDLER", "event_handlers", self._extract_event_handler),
            (
                "APPLICATION_SERVICE",
                "application_services",
                self._extract_application_service,
            ),
            ("REPOSITORY", "repositories", self._extract_repository),
            ("DATABASE_MODEL", "database_models", self._extract_database_model),
        )
        for element_type_key, section, extractor in sections:
            self._place_in_cluster(clusters, element_type_key, section, extractor)

        self._place_value_objects(clusters)

        for cluster in clusters.values():
            for section in (
                "application_services",
                "command_handlers",
                "commands",
                "database_models",
                "entities",
                "event_handlers",
                "events",
                "repositories",
                "value_objects",
            ):
                cluster[section] = dict(sorted(cluster[section].items()))

        return dict(sorted(clusters.items()))

    def _place_in_cluster(
        self,
        clusters: dict[str, Any],
        element_type_key: str,
        section: str,
        extractor: Callable[[type[_ElementCls], Any], dict[str, Any]],
    ) -> None:
        """Place each element of ``element_type_key`` in its aggregate's ``section``.

        An element whose aggregate is unresolved or has no cluster is left out.
        """
        registry = self._domain._domain_registry
        for record in registry._elements.get(element_type_key, {}).values():
            cls = record.cls
            agg_cls = self._resolve_aggregate_cls(cls)
            if agg_cls is not None:
                agg_fqn = fqn(agg_cls)
                if agg_fqn in clusters:
                    clusters[agg_fqn][section][fqn(cls)] = extractor(cls, record)

    def _place_value_objects(self, clusters: dict[str, Any]) -> None:
        """Place each value object in the cluster that embeds or owns it."""
        registry = self._domain._domain_registry
        vo_cluster_map = self._build_vo_cluster_map()
        for record in registry._elements.get("VALUE_OBJECT", {}).values():
            cls = record.cls
            vo_fqn = fqn(cls)
            agg_cls = vo_cluster_map.get(vo_fqn)
            if agg_cls is not None:
                agg_fqn = fqn(agg_cls)
                if agg_fqn in clusters:
                    clusters[agg_fqn]["value_objects"][vo_fqn] = (
                        self._extract_value_object(cls, record, agg_fqn)
                    )

    def _build_unplaced_value_objects(self, clusters: dict[str, Any]) -> dict[str, Any]:
        """Return the value objects no cluster places, keyed by FQN.

        Each entry has the shape a cluster's value object entry has, with
        ``part_of`` set to ``None``. Internal and abstract value objects are
        left out.
        """
        placed = {
            vo_fqn
            for cluster in clusters.values()
            for vo_fqn in cluster["value_objects"]
        }
        registry = self._domain._domain_registry
        unplaced: dict[str, Any] = {}
        for record in registry._elements.get("VALUE_OBJECT", {}).values():
            cls = record.cls
            vo_fqn = fqn(cls)
            if record.internal or cls.meta_.abstract or vo_fqn in placed:
                continue
            entry = self._extract_value_object(cls, record)
            # ``$defs/value_object`` requires the key, so write it as null.
            entry["part_of"] = None
            unplaced[vo_fqn] = dict(sorted(entry.items()))
        return dict(sorted(unplaced.items()))

    def _materialize_method_edges(self, ir: dict[str, Any]) -> None:
        """Write ``method_edges`` onto the elements that own the methods.

        The pass runs over the assembled ``clusters``, ``flows`` and
        ``projections`` sections. Aggregates and entities get ``raises`` edges by
        co-location: an EVENT constructed in a method that also calls
        ``raise_``. Command handlers, event handlers, projectors and process
        managers get ``invokes`` edges when a call's method name matches exactly
        one method of the elements in scope. A handler method's calls include
        those it reaches through top-level functions of its own module and
        through private methods of its class called on its instance. Both
        derivations fail open: an
        element whose source cannot be read yields no edges, and the build still
        succeeds.
        """
        fqn_to_cls, event_fqns = self._registered_classes_and_events()
        clusters = ir["clusters"]
        type_to_aggs = self._message_type_clusters(clusters)
        surfaces = _ClusterSurfaces(self.view, clusters, fqn_to_cls)

        self._apply_raise_edges(clusters, fqn_to_cls, event_fqns)

        # A command or event handler's ``invokes`` scope is its own cluster.
        for agg_fqn, cluster in clusters.items():
            surface = surfaces._cluster(agg_fqn)
            for section in ("command_handlers", "event_handlers"):
                for handler_fqn, handler_entry in cluster[section].items():
                    invoke_edges = self._invoke_edges(fqn_to_cls[handler_fqn], surface)
                    if invoke_edges:
                        handler_entry["method_edges"] = invoke_edges

        # A process manager's or projector's ``invokes`` scope is the union of
        # the clusters the messages it handles reach.
        for pm_fqn, pm_entry in ir["flows"]["process_managers"].items():
            self._apply_handler_invokes(
                pm_fqn, pm_entry, fqn_to_cls, type_to_aggs, surfaces._union
            )
        for proj_group in ir["projections"].values():
            for projector_fqn, projector_entry in proj_group["projectors"].items():
                self._apply_handler_invokes(
                    projector_fqn,
                    projector_entry,
                    fqn_to_cls,
                    type_to_aggs,
                    surfaces._union,
                )

    def _registered_classes_and_events(self) -> tuple[dict[str, type], set[str]]:
        """Return the class of each registered ``fqn`` and the set of event names.

        The map turns the string keys of an assembled section back into classes.
        The builder writes those keys as ``fqn(cls)``. The set holds the
        registered EVENT names. The builder counts a construction toward
        ``raises`` only when the set holds its name. The set holds the
        registry's own ``qualname``. The facts layer matches a
        ``ConstructionFact.fqn`` against the name the registry recorded. It
        ignores the class's current ``__module__``.
        """
        registry = self._domain._domain_registry
        fqn_to_cls: dict[str, type] = {}
        event_fqns: set[str] = set()
        for element_type, records in registry._elements.items():
            for record in records.values():
                fqn_to_cls[fqn(record.cls)] = record.cls
                if element_type == "EVENT":
                    event_fqns.add(record.qualname)
        return fqn_to_cls, event_fqns

    @staticmethod
    def _message_type_clusters(clusters: dict[str, Any]) -> dict[str, set[str]]:
        """Return message ``__type__`` -> the aggregate clusters that own it.

        A command or event named in more than one cluster maps to each. The
        extra clusters only add methods to the set the builder searches for an
        invoke edge. More methods make the builder more likely to skip an
        ambiguous name. They never cause a wrong match.
        """
        type_to_aggs: dict[str, set[str]] = {}
        for agg_fqn, cluster in clusters.items():
            for section in ("commands", "events"):
                for entry in cluster[section].values():
                    type_key = entry.get("__type__")
                    if type_key:
                        type_to_aggs.setdefault(type_key, set()).add(agg_fqn)
        return type_to_aggs

    def _apply_raise_edges(
        self,
        clusters: dict[str, Any],
        fqn_to_cls: dict[str, type],
        event_fqns: set[str],
    ) -> None:
        """Write ``raises`` edges onto every aggregate and entity entry."""
        for agg_fqn, cluster in clusters.items():
            raise_edges = self._raise_edges(fqn_to_cls[agg_fqn], event_fqns)
            if raise_edges:
                cluster["aggregate"]["method_edges"] = raise_edges
            for ent_fqn, ent_entry in cluster["entities"].items():
                raise_edges = self._raise_edges(fqn_to_cls[ent_fqn], event_fqns)
                if raise_edges:
                    ent_entry["method_edges"] = raise_edges

    def _apply_handler_invokes(
        self,
        element_fqn: str,
        entry: dict[str, Any],
        fqn_to_cls: dict[str, type],
        type_to_aggs: dict[str, set[str]],
        union_surface: Any,
    ) -> None:
        """Write ``invokes`` edges for a handler whose scope is its handled messages.

        Process managers and projectors have no ``part_of`` cluster. Their scope
        is the union of the clusters that the ``__type__`` keys in the
        ``handlers`` map resolve to. A handled type that no cluster owns (an
        external message) adds nothing. When no type resolves, the handler gets
        no edges.
        """
        agg_fqns: set[str] = set()
        for handled_type in entry.get("handlers", {}):
            agg_fqns |= type_to_aggs.get(handled_type, set())
        if not agg_fqns:
            return
        edges = self._invoke_edges(fqn_to_cls[element_fqn], union_surface(agg_fqns))
        if edges:
            entry["method_edges"] = edges

    def _raise_edges(
        self, cls: type, event_fqns: set[str]
    ) -> dict[str, dict[str, list[str]]]:
        """Return method name -> ``{"raises": [...]}`` for an element's methods.

        A method counts only when it calls ``raise_``. The match uses the called
        method's name whatever the receiver role, so the ``user.raise_(...)``
        factory idiom counts. Every EVENT constructed anywhere in that method is
        recorded, sorted and de-duplicated. The co-location rule over-reports by
        design. A method with no ``raise_`` call, or one that builds no
        registered event, adds nothing.
        """
        edges: dict[str, dict[str, list[str]]] = {}
        for method_name, facts in self.view.element_facts(cls).items():
            if not any(call.method == RAISE_METHOD for call in facts.calls):
                continue
            raised = sorted({c.fqn for c in facts.constructions if c.fqn in event_fqns})
            if raised:
                edges[method_name] = {"raises": raised}
        return dict(sorted(edges.items()))

    def _invoke_edges(
        self, cls: type, surface: dict[str, list[tuple[str, str]]]
    ) -> dict[str, dict[str, list[dict[str, str]]]]:
        """Return method name -> ``{"invokes": [...]}`` for a handler's methods.

        For each call a handler method reaches, the builder looks up the call's
        trailing method name in the scope's name surface. The builder records an
        edge when the name maps to exactly one ``(element_fqn, method)`` pair. A
        name that maps to more than one pair is ambiguous. The builder records
        no edge for it. The reached calls are the method's own calls and the
        calls of every helper :func:`_followed_helper` follows from it, at any
        depth. Edges are de-duplicated and sorted by ``(element, method)`` for a stable
        baseline. A handler whose source cannot be read gets no edges.
        """
        entry = self.view.element_class_entry(cls)
        if entry is None:
            return {}
        # A function around a class defined inside a function can define a
        # helper's name, and the call then reaches that function.
        nested = "<locals>" in entry.qualname
        helpers = {} if nested else self._module_helpers(entry.module)
        methods = _class_functions(entry.node.body)
        reach = _ReachedTargets(
            partial(self._direct_targets, entry.module, helpers, methods, surface)
        )
        edges: dict[str, dict[str, list[dict[str, str]]]] = {}
        for method in entry.methods:
            targets = reach.targets((method.node, True))
            if targets:
                edges[method.name] = {
                    "invokes": [
                        {"element": elem_fqn, "method": target_method}
                        for elem_fqn, target_method in sorted(targets)
                    ]
                }
        return dict(sorted(edges.items()))

    def _direct_targets(
        self,
        module: str,
        helpers: dict[str, _HelperNode],
        methods: dict[str, _HelperNode],
        surface: dict[str, list[tuple[str, str]]],
        function: _Followed,
    ) -> tuple[set[_Target], list[_Followed]]:
        """Return the targets one function calls itself, and the functions it follows.

        A call is a target when its trailing name maps to exactly one
        ``(element_fqn, method)`` pair of ``surface``. :func:`_followed_helper`
        decides which calls the walk follows.
        """
        node, in_class = function
        receiver = _receiver_parameter(node) if in_class else None
        targets: set[_Target] = set()
        followed: list[_Followed] = []
        for call in self.view.method_facts(module, node).calls:
            matches = surface.get(call.method) if call.method is not None else None
            if matches and len(matches) == 1:
                targets.add(matches[0])
            helper = _followed_helper(helpers, methods, call, receiver)
            if helper is not None:
                followed.append(helper)
        return targets, followed

    def _module_helpers(self, module: str) -> dict[str, _HelperNode]:
        """Return ``<module>.<name>`` -> node for a module's top-level functions.

        The functions are those :func:`_defined_functions` returns for the
        module body. A name that a function or class body of the module rebinds
        under a ``global`` declaration is left out. A module whose source cannot
        be read has no helpers.
        """
        table = self._helper_tables.get(module)
        if table is not None:
            return table
        tree = self.source.tree(module)
        functions = (
            _defined_functions(tree.body, frozenset(names_rebound_through_global(tree)))
            if tree is not None
            else {}
        )
        table = {f"{module}.{name}": node for name, node in functions.items()}
        self._helper_tables[module] = table
        return table

    def _build_elements_index(self) -> dict[str, list[str]]:
        """Return ``{element_type: sorted([FQN, ...])}`` of non-internal elements."""
        registry = self._domain._domain_registry
        # The list leaves out internal element types.
        element_types = [
            "AGGREGATE",
            "APPLICATION_SERVICE",
            "COMMAND",
            "COMMAND_HANDLER",
            "DATABASE_MODEL",
            "DOMAIN_SERVICE",
            "ENTITY",
            "EVENT",
            "EVENT_HANDLER",
            "PROCESS_MANAGER",
            "PROJECTION",
            "PROJECTOR",
            "QUERY",
            "QUERY_HANDLER",
            "REPOSITORY",
            "SUBSCRIBER",
            "UPCASTER",
            "VALUE_OBJECT",
        ]

        elements: dict[str, list[str]] = {}
        for etype in element_types:
            records = registry._elements.get(etype, {})
            elements[etype] = sorted(
                fqn(r.cls) for r in records.values() if not r.internal
            )

        return elements

    def _build_upcasters(self) -> dict[str, list[dict[str, int]]]:
        """Return the registered upcaster chains, keyed by event base name.

        The key matches the ``Domain.Name`` type string and
        ``_diagnose_upcaster_gap``. Each value holds sorted ``from_version`` and
        ``to_version`` edges. With them, the compatibility checker tells whether
        an upcaster covers an event's version bump, without a live domain. The IR
        holds the section only when upcasters exist. A domain with no upcasters
        keeps a byte-identical IR.
        """
        edges_by_event: dict[str, list[dict[str, int]]] = {}
        for upcaster_cls in self._domain._upcasters:
            name = upcaster_event_name(upcaster_cls.meta_.event_type)
            edges_by_event.setdefault(name, []).append(
                {
                    "from_version": upcaster_cls.meta_.from_version,
                    "to_version": upcaster_cls.meta_.to_version,
                }
            )
        return {
            name: sorted(edges, key=lambda e: (e["from_version"], e["to_version"]))
            for name, edges in sorted(edges_by_event.items())
        }

    def _build_enrichers(self) -> dict[str, list[str]]:
        """Return the qualified names of the registered enrichers, per kind.

        Each list keeps registration order, because enrichers run in that
        order. A later enricher can overwrite what an earlier one set. A kind
        with no enrichers is left out.
        """
        registered = {
            "aggregate": self._domain._aggregate_enrichers,
            "command": self._domain._command_enrichers,
            "event": self._domain._event_enrichers,
        }
        return {
            kind: [_callable_qualname(fn) for fn in enrichers]
            for kind, enrichers in registered.items()
            if enrichers
        }

    def _build_contracts(self) -> dict[str, list[dict[str, Any]]]:
        """Return the contracts section: published events with language-neutral keys.

        A contract entry uses ``type`` for ``__type__`` and ``version`` for
        ``__version__``, and includes field schemas, so downstream consumers
        (schema generators, contract checkers) need no element-level IR.
        """
        registry = self._domain._domain_registry
        published_events: list[dict[str, Any]] = []

        for record in registry._elements.get("EVENT", {}).values():
            cls = record.cls
            if getattr(cls.meta_, "published", False):
                contract: dict[str, Any] = {
                    "fields": self._extract_fields(cls),
                    "fqn": fqn(cls),
                    "type": getattr(cls, "__type__", ""),
                    "version": getattr(cls, "__version__", 1),
                }
                deprecated = self._extract_deprecated(cls)
                if deprecated is not None:
                    contract["deprecated"] = deprecated
                published_events.append(contract)

        return {"events": sorted(published_events, key=lambda e: e.get("type", ""))}

    def _collect_diagnostics(self, ir: dict[str, Any]) -> None:
        """Collect the diagnostic findings of every level from the built IR."""
        # Every rule below reads ``self._domain.config.get("lint", {})``, so a
        # malformed non-table ``[lint]`` fails here with a clear error. Otherwise
        # it raises a bare AttributeError from whichever rule reads it first.
        lint_error = validate_lint_table(self._domain.config.get("lint", {}))
        if lint_error:
            raise ConfigurationError(lint_error)

        # Warning-level rules.
        self._diagnose_unhandled_events(ir)
        self._diagnose_unused_commands(ir)
        self._diagnose_es_missing_apply(ir)
        self._diagnose_published_no_external_broker(ir)
        self._diagnose_aggregate_without_command_handler(ir)
        self._diagnose_projection_without_projector(ir)
        self._diagnose_unsourced_projection_field(ir)
        self._diagnose_upcaster_gap(ir)
        self._diagnose_cross_aggregate_reference(ir)
        self._diagnose_es_aggregate_no_events(ir)
        self._diagnose_circular_cluster_dependencies(ir)
        self._diagnose_infra_imports(ir)
        self._diagnose_adapter_calls(ir)
        self._diagnose_query_handler_without_query(ir)
        self._diagnose_projector_handles_orphaned_event(ir)
        self._diagnose_command_handler_cross_cluster(ir)
        self._diagnose_unbounded_indexed_string(ir)
        self._diagnose_unindexed_filter_path(ir)
        self._diagnose_enum_compared_with_raw_value()
        self._diagnose_plain_alias_field_type()
        self._diagnose_value_object_entity_mismatch(ir)
        self._diagnose_event_handler_foreign_event(ir)
        self._diagnose_post_init_never_called()
        # Error-level rules, for code the framework refuses at run time.
        self._diagnose_es_append_mixed_with_database_write(ir)
        self._diagnose_es_state_changed_outside_apply(ir)
        # Info-level rules, for design smells.
        self._diagnose_handler_persists_and_calls_out(ir)
        self._diagnose_unraised_event(ir)
        self._diagnose_aggregate_too_large(ir)
        self._diagnose_handler_too_broad(ir)
        self._diagnose_event_without_data(ir)
        self._diagnose_subscriber_no_streams(ir)
        self._diagnose_process_manager_unclosed(ir)
        self._diagnose_deprecated_elements(ir)
        self._diagnose_aggregate_no_invariants(ir)
        self._diagnose_event_not_past_tense(ir)
        self._diagnose_command_not_imperative(ir)
        self._diagnose_aggregate_not_noun(ir)
        self._run_custom_lint_rules(ir)
        # Suppression runs last, so per-element ``suppress_checks`` and
        # ``[lint].suppressions`` also apply to custom-rule findings.
        self._apply_suppressions()

    def _diagnose_circular_cluster_dependencies(self, ir: dict[str, Any]) -> None:
        """Report CIRCULAR_CLUSTER_DEPENDENCY for each cluster on a dependency cycle.

        An edge is a ``reference`` field, or a non-identifier field of a shared
        identity type, that targets another cluster's aggregate root. A cycle follows the edges
        in their direction. The rule ignores a link inside one cluster,
        including a child entity's back-pointer to its root. Each cluster on a
        cycle is reported once, even when it is on more than one cycle. The
        output order is deterministic. ``ir`` must have its shared types
        resolved.
        """
        adjacency = self._cluster_adjacency(
            ir["clusters"], ir.get("shared_types", {}), ir.get("value_objects", {})
        )

        # Every cluster in a strongly connected component reaches every other,
        # so the whole component is on a cycle. A component of two or more is
        # exactly the set of mutually dependent clusters. A self-loop cannot
        # occur, because ``_cluster_adjacency`` drops a target equal to its
        # own cluster.
        for component in self._strongly_connected_components(adjacency):
            if len(component) >= 2:
                self._emit_cluster_cycle(component)

    @staticmethod
    def _cluster_adjacency(
        clusters: dict[str, Any],
        shared_types: dict[str, Any],
        unplaced_value_objects: dict[str, Any],
    ) -> dict[str, list[str]]:
        """Return cluster FQN -> sorted FQNs of the clusters it depends on."""
        # The IR lists a value object in one cluster only, and other clusters
        # can embed it.
        value_objects = dict(unplaced_value_objects)
        for cluster in clusters.values():
            value_objects.update(cluster["value_objects"])
        return {
            cluster_fqn: sorted(
                target
                for target in IRBuilder._referenced_clusters(
                    cluster, shared_types, value_objects
                )
                if target in clusters and target != cluster_fqn
            )
            for cluster_fqn, cluster in clusters.items()
        }

    @staticmethod
    def _referenced_clusters(
        cluster: dict[str, Any],
        shared_types: dict[str, Any],
        value_objects: dict[str, Any],
    ) -> set[str]:
        """Return the targets of a cluster's ``reference`` and shared-type fields.

        The set can hold the cluster's own aggregate, and entities that a
        ``reference`` field targets. An identifier field of a shared type adds
        no target, because several aggregates can share one identity type as their
        key.
        """
        targets: set[str] = set()
        for field in IRBuilder._cluster_fields(cluster, value_objects):
            if field.get("kind") == "reference":
                targets.add(field["target"])
            elif not field.get("identifier"):
                for key in ("shared_type", "content_shared_type"):
                    targets |= IRBuilder._shared_type_targets(
                        field.get(key), shared_types
                    )
        return targets

    @staticmethod
    def _cluster_fields(
        cluster: dict[str, Any], value_objects: dict[str, Any]
    ) -> Iterator[dict[str, Any]]:
        """Yield each field of a cluster's aggregate, its entities and the value objects they embed, at any depth."""
        pending = [cluster["aggregate"], *cluster["entities"].values()]
        # A value object can hold itself.
        visited: set[str] = set()
        while pending:
            for field in pending.pop().get("fields", {}).values():
                yield field
                target = field.get("target")
                if target in value_objects and target not in visited:
                    visited.add(target)
                    pending.append(value_objects[target])

    @staticmethod
    def _shared_type_targets(
        name: str | None, shared_types: dict[str, Any]
    ) -> set[str]:
        """Return the targets of the shared type ``name`` and of each type it is built from."""
        targets: set[str] = set()
        while name is not None:
            entry = shared_types[name]
            targets.update(entry["targets"])
            name = entry.get("shared_type")
        return targets

    @staticmethod
    def _strongly_connected_components(
        adjacency: dict[str, list[str]],
    ) -> list[list[str]]:
        """Return the strongly connected components of a graph, by Tarjan's algorithm.

        Each component is a sorted member list. The components come in sorted
        order. The caller then emits a byte-identical result across
        builds. Every node belongs to exactly one component, so a cluster on two
        overlapping cycles is reported once.
        """
        return _TarjanSCC(adjacency)._components()

    def _emit_cluster_cycle(self, component: list[str]) -> None:
        """Append one CIRCULAR_CLUSTER_DEPENDENCY diagnostic per cluster in a component.

        Each message names the whole mutually dependent group, so the reported
        set is stable and each cluster is reported once.
        """
        group = ", ".join(f"`{fqn}`" for fqn in component)
        for cluster_fqn in component:
            self._diagnostics.append(
                build_diagnostic(
                    DiagnosticCode.CIRCULAR_CLUSTER_DEPENDENCY,
                    element=cluster_fqn,
                    message=f"Cluster `{cluster_fqn}` participates in a circular "
                    f"dependency among clusters: {group}",
                )
            )

    def _diagnose_infra_imports(self, ir: dict[str, Any]) -> None:
        """Report INFRA_IMPORT_IN_DOMAIN when an element's module imports an adapter.

        An import from ``protean.adapters`` couples the domain layer to a
        concrete adapter. The rule is off by default, because it reads and
        parses source files. It runs only when ``[lint].check_infra_imports`` is
        true.

        The rule scans every registered domain element: aggregates, entities,
        value objects, repositories, handlers, domain services, process managers,
        subscribers and the rest. Infrastructure coupling is at least as likely
        in a repository or a handler as in an aggregate, so the scan goes beyond
        the aggregate-cluster members.
        """
        if not self._domain.config.get("lint", {}).get("check_infra_imports", False):
            return

        # The map caches each module's answer, and each file is parsed once.
        module_flags: dict[str, bool] = {}

        # Sorting by FQN makes the diagnostic order deterministic.
        scanned: list[tuple[str, str, str]] = []  # (fqn, name, module)
        for element_fqn, cls in self._unique_registered_elements():
            module = getattr(cls, "__module__", None)
            if module:
                scanned.append((element_fqn, cls.__name__, module))

        for element_fqn, name, module in sorted(scanned):
            if self._module_imports_infra(module, module_flags):
                self._diagnostics.append(
                    build_diagnostic(
                        DiagnosticCode.INFRA_IMPORT_IN_DOMAIN,
                        element=element_fqn,
                        message=f"Domain element `{name}` "
                        f"(module `{module}`) imports from "
                        f"`protean.adapters`.",
                    )
                )

    def _unique_registered_elements(self) -> list[tuple[str, type]]:
        """Return ``(fqn, cls)`` of each non-internal registered element.

        The list is in registry order, and an FQN registered more than once
        appears only the first time.
        """
        registry = self._domain._domain_registry
        seen: set[str] = set()
        elements: list[tuple[str, type]] = []
        for records in registry._elements.values():
            for record in records.values():
                if record.internal:
                    continue
                element_fqn = fqn(record.cls)
                if element_fqn in seen:
                    continue
                seen.add(element_fqn)
                elements.append((element_fqn, record.cls))
        return elements

    def _module_imports_infra(self, module: str, module_flags: dict[str, bool]) -> bool:
        """Return whether ``module`` imports ``protean.adapters`` at its top level.

        The answer is cached in ``module_flags``.
        """
        if module in module_flags:
            return module_flags[module]
        flag = False
        # An unresolvable, unreadable or unparseable module yields no tree and
        # counts as not importing infra.
        tree = self.source.tree(module)
        if tree is not None:
            flag = any(
                _is_adapters_name(n)
                for node in self._module_level_imports(tree)
                for n in self._import_names(node)
            )
        module_flags[module] = flag
        return flag

    @staticmethod
    def _module_level_imports(tree: ast.Module) -> list[ast.Import | ast.ImportFrom]:
        """Return the import statements at the module's top level.

        The list leaves out nested imports to skip three idioms: a
        ``TYPE_CHECKING`` guard, an ``except ImportError`` fallback and a
        function-local lazy import. None of the three adds run-time coupling.
        Flagging one would be a false positive.
        """
        return [
            node for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))
        ]

    @staticmethod
    def _import_names(node: ast.Import | ast.ImportFrom) -> list[str]:
        """Return the dotted names an import statement brings in.

        An ``ast.ImportFrom`` also adds each imported alias name, so ``from
        protean import adapters`` (module ``protean``, alias ``adapters``)
        matches as well as ``from protean.adapters import``.
        """
        if isinstance(node, ast.Import):
            return [a.name for a in node.names]
        module = node.module or ""
        return [module] + [
            f"{module}.{a.name}" if module else a.name for a in node.names
        ]

    def _diagnose_adapter_calls(self, ir: dict[str, Any]) -> None:
        """Report ADAPTER_CALL_IN_DOMAIN for each call into ``protean.adapters``.

        The rule checks each method of each registered element. A call counts
        when its callee resolves statically under ``protean.adapters``. The rule
        runs only when ``[lint].check_adapter_calls`` is true. It emits one
        diagnostic per call site. A callee that does not resolve is skipped.
        """
        if not self._domain.config.get("lint", {}).get("check_adapter_calls", False):
            return

        # Sorting by FQN makes the diagnostic order deterministic.
        # ``_unique_registered_elements`` drops duplicate FQNs, the same as in
        # ``_diagnose_infra_imports``.
        scanned = self._unique_registered_elements()
        for element_fqn, cls in sorted(scanned, key=lambda pair: pair[0]):
            self._diagnose_adapter_calls_in(element_fqn, cls)

    def _diagnose_adapter_calls_in(self, element_fqn: str, cls: type) -> None:
        """Report ADAPTER_CALL_IN_DOMAIN for each adapter call in one element."""
        name = cls.__name__
        # Facts come in method-name order. Calls within a method come in source
        # order. The diagnostics then come one per call site in a stable
        # order.
        for method_name, facts in self.view.element_facts(cls).items():
            for call in facts.calls:
                callee = call.callee_fqn
                if callee is None or not _is_adapters_name(callee):
                    continue
                self._diagnostics.append(
                    build_diagnostic(
                        DiagnosticCode.ADAPTER_CALL_IN_DOMAIN,
                        element=element_fqn,
                        message=f"Domain element `{name}` calls "
                        f"`{callee}` in method `{method_name}` "
                        f"(line {call.location.line}), coupling the "
                        f"domain to `protean.adapters`.",
                    )
                )

    def _diagnose_event_handler_foreign_event(self, ir: dict[str, Any]) -> None:
        """Report EVENT_HANDLER_FOREIGN_EVENT when a handler takes a foreign event.

        The rule flags an event handler whose ``part_of`` cluster does not own an
        event the handler takes. It reads ``event_handlers`` only. Projectors and
        process managers are designed to consume events across clusters, so the
        rule never reads ``ir["projections"]`` or ``ir["flows"]``. The rule skips
        a handled ``__type__`` that no cluster owns.
        """
        type_to_owner = self._event_type_owners(ir["clusters"])

        for handler_cluster_fqn, cluster in ir["clusters"].items():
            handler_cluster_name = cluster["aggregate"]["name"]
            for eh in cluster["event_handlers"].values():
                self._diagnose_foreign_events_of(
                    eh, handler_cluster_fqn, handler_cluster_name, type_to_owner
                )

    @staticmethod
    def _event_type_owners(
        clusters: dict[str, Any],
    ) -> dict[str, tuple[str, str, str]]:
        """Return event ``__type__`` -> (cluster FQN, cluster name, event name)."""
        type_to_owner: dict[str, tuple[str, str, str]] = {}
        for cluster_fqn, cluster in clusters.items():
            for event in cluster["events"].values():
                event_type = event.get("__type__")
                if not event_type:
                    continue
                type_to_owner[event_type] = (
                    cluster_fqn,
                    cluster["aggregate"]["name"],
                    event["name"],
                )
        return type_to_owner

    def _diagnose_foreign_events_of(
        self,
        eh: dict[str, Any],
        handler_cluster_fqn: str,
        handler_cluster_name: str,
        type_to_owner: dict[str, tuple[str, str, str]],
    ) -> None:
        """Report EVENT_HANDLER_FOREIGN_EVENT for each foreign event ``eh`` handles."""
        for handled_type in eh.get("handlers", {}):
            owner = type_to_owner.get(handled_type)
            if owner is None:
                continue
            owner_cluster_fqn, owner_cluster_name, event_name = owner
            if owner_cluster_fqn == handler_cluster_fqn:
                continue
            self._diagnostics.append(
                build_diagnostic(
                    DiagnosticCode.EVENT_HANDLER_FOREIGN_EVENT,
                    element=eh["fqn"],
                    message=f"{eh['name']} (part_of {handler_cluster_name}) "
                    f"handles event {event_name}, owned by "
                    f"cluster {owner_cluster_name}. Cross-cluster "
                    f"event handling couples two aggregates; "
                    f"consider a ProcessManager to mediate the "
                    f"interaction if the events have causal "
                    f"dependencies.",
                )
            )

    def _apply_suppressions(self) -> None:
        """Remove suppressed diagnostics from :attr:`_diagnostics`.

        Applies two suppressions in order:

        1. An element's ``suppress_checks`` option removes the named codes from
           that element's diagnostics. It works for every registered element
           type, including events, commands and value objects.
        2. ``[lint].suppressions``, a ``{code: N}`` map, removes the first ``N``
           remaining diagnostics of each code in ``(code, element, field,
           message)`` order.

        Runs after the custom lint rules and before the final sort in
        :meth:`build`.

        Raises:
            ConfigurationError: If ``[lint].suppressions`` is malformed.
        """
        fqn_suppress = self._element_suppressions()
        survivors = [
            d
            for d in self._diagnostics
            if d.get("code", "")
            not in fqn_suppress.get(d.get("element", ""), frozenset())
        ]

        # Sorting the survivors before counting makes the choice of the N
        # suppressed diagnostics of each code deterministic, whatever order the
        # rules ran in.
        survivors.sort(
            key=lambda d: (
                d.get("code", ""),
                d.get("element", ""),
                d.get("field", ""),
                d.get("message", ""),
            )
        )

        suppressions: dict[str, int] = self._domain.config.get("lint", {}).get(
            "suppressions", {}
        )
        # A malformed value raises ConfigurationError here. Without this check,
        # the loop would crash with a bare TypeError or AttributeError. Every IR
        # build path runs this check, and ``protean check`` is one of them.
        error = validate_lint_suppressions(suppressions)
        if error:
            raise ConfigurationError(error)
        seen: dict[str, int] = {}
        kept: list[Diagnostic | dict[str, Any]] = []
        for d in survivors:
            code = d.get("code", "")
            seen[code] = seen.get(code, 0) + 1
            if seen[code] <= suppressions.get(code, 0):
                continue
            kept.append(d)

        self._diagnostics = kept

    def _element_suppressions(self) -> dict[str, set[str]]:
        """Return element FQN -> the codes its ``suppress_checks`` option names.

        Elements that suppress nothing are left out.
        """
        registry = self._domain._domain_registry

        # Events, commands and value objects carry no IR ``options`` block, so
        # the codes come from the registry. An element type whose Root never
        # declared ``suppress_checks`` (such as UPCASTER) has no such key on
        # ``meta_``. ``getattr(..., ()) or ()`` guards that missing option. It
        # does not guard a missing ``meta_``. A bare string becomes a one-code
        # tuple, so ``suppress_checks="CODE"`` is not iterated character by
        # character.
        fqn_suppress: dict[str, set[str]] = {}
        for records in registry._elements.values():
            for record in records.values():
                if record.internal:
                    continue
                codes = getattr(record.cls.meta_, "suppress_checks", ()) or ()
                if isinstance(codes, str):
                    codes = (codes,)
                if codes:
                    fqn_suppress[fqn(record.cls)] = set(codes)
        return fqn_suppress

    def _diagnose_unhandled_events(self, ir: dict[str, Any]) -> None:
        """Report UNHANDLED_EVENT for each event with no registered handler.

        Published events (external by intent), fact events (generated from
        aggregate changes) and other auto-generated events (such as process
        manager transition events) are exempt.
        """
        handled_event_types = self._handled_event_types(ir)

        for cluster in ir["clusters"].values():
            for event in cluster["events"].values():
                if self._expects_no_handler(event):
                    continue

                event_type = event.get("__type__", "")
                if event_type and event_type not in handled_event_types:
                    self._diagnostics.append(
                        build_diagnostic(
                            DiagnosticCode.UNHANDLED_EVENT,
                            element=event["fqn"],
                            message=f"Event {event['name']} has no registered handler",
                        )
                    )

    @staticmethod
    def _handled_event_types(ir: dict[str, Any]) -> set[str]:
        handled_event_types: set[str] = set()

        for cluster in ir["clusters"].values():
            for eh in cluster["event_handlers"].values():
                handled_event_types.update(eh.get("handlers", {}).keys())

        for proj in ir["projections"].values():
            for projector in proj["projectors"].values():
                handled_event_types.update(projector.get("handlers", {}).keys())

        for pm in ir["flows"]["process_managers"].values():
            handled_event_types.update(pm.get("handlers", {}).keys())

        return handled_event_types

    @staticmethod
    def _expects_no_handler(event: dict[str, Any]) -> bool:
        """Return whether an event is exempt from UNHANDLED_EVENT."""
        if event.get("published", False):
            return True
        if event.get("is_fact_event", False):
            return True
        return bool(event.get("auto_generated", False))

    def _diagnose_unused_commands(self, ir: dict[str, Any]) -> None:
        handled_command_types: set[str] = set()

        for cluster in ir["clusters"].values():
            for ch in cluster["command_handlers"].values():
                handled_command_types.update(ch.get("handlers", {}).keys())

        for cluster in ir["clusters"].values():
            for command in cluster["commands"].values():
                command_type = command.get("__type__", "")
                if command_type and command_type not in handled_command_types:
                    self._diagnostics.append(
                        build_diagnostic(
                            DiagnosticCode.UNUSED_COMMAND,
                            element=command["fqn"],
                            message=f"Command {command['name']} has no registered handler",
                        )
                    )

    def _diagnose_es_missing_apply(self, ir: dict[str, Any]) -> None:
        """Report ES_EVENT_MISSING_APPLY for each event with no ``@apply`` handler.

        Every domain event of an event-sourced aggregate, except fact events and
        auto-generated events, needs an ``@apply`` handler on the aggregate.
        """
        for cluster in ir["clusters"].values():
            aggregate = cluster["aggregate"]
            options = aggregate.get("options", {})

            if not options.get("is_event_sourced", False):
                continue

            apply_handlers = aggregate.get("apply_handlers", {})

            for event in cluster["events"].values():
                if event.get("is_fact_event", False):
                    continue
                if event.get("auto_generated", False):
                    continue

                event_fqn = event["fqn"]
                if event_fqn not in apply_handlers:
                    self._diagnostics.append(
                        build_diagnostic(
                            DiagnosticCode.ES_EVENT_MISSING_APPLY,
                            element=event_fqn,
                            message=f"Event {event['name']} has no @apply handler "
                            f"on aggregate {aggregate['name']}",
                        )
                    )

    def _diagnose_published_no_external_broker(self, ir: dict[str, Any]) -> None:
        """Report published events when no external broker is configured.

        When events are marked ``published`` and no external broker is
        configured, they are dispatched only internally. That is likely not the
        intent.
        """
        external_brokers = self._domain.config.get("outbox", {}).get(
            "external_brokers", []
        )
        if external_brokers:
            return

        has_published = any(
            event.get("published", False)
            for cluster in ir["clusters"].values()
            for event in cluster["events"].values()
        )
        if has_published:
            self._diagnostics.append(
                build_diagnostic(
                    DiagnosticCode.PUBLISHED_NO_EXTERNAL_BROKER,
                    element=self._domain.name,
                    message="Domain has published events but no external_brokers "
                    "configured in outbox settings. Published events will "
                    "only be dispatched internally.",
                )
            )

    def _diagnose_aggregate_without_command_handler(self, ir: dict[str, Any]) -> None:
        """Report AGGREGATE_WITHOUT_COMMAND_HANDLER for an aggregate with no write path.

        An aggregate cluster with no command handlers cannot receive commands.
        The usual cause is a missing handler. Internal and infrastructure
        aggregates (from ``protean.adapters``) and abstract aggregates are
        exempt. An abstract base is never instantiated, so its concrete
        subclasses provide the write path.
        """
        abstract_fqns = self._abstract_aggregate_fqns()
        for cluster in ir["clusters"].values():
            aggregate = cluster["aggregate"]
            if aggregate["fqn"] in abstract_fqns:
                continue
            if not cluster["command_handlers"]:
                self._diagnostics.append(
                    build_diagnostic(
                        DiagnosticCode.AGGREGATE_WITHOUT_COMMAND_HANDLER,
                        element=aggregate["fqn"],
                        message=f"Aggregate `{aggregate['name']}` has no command handler, "
                        f"so no write path exists",
                    )
                )

    def _diagnose_projection_without_projector(self, ir: dict[str, Any]) -> None:
        for proj_entry in ir["projections"].values():
            proj = proj_entry["projection"]
            # A projection that a subscriber or event handler populates opts out
            # with ``@domain.projection(externally_populated=True)``. This is the
            # anti-corruption-layer or cross-domain pattern.
            if proj.get("options", {}).get("externally_populated"):
                continue
            if not proj_entry["projectors"]:
                self._diagnostics.append(
                    build_diagnostic(
                        DiagnosticCode.PROJECTION_WITHOUT_PROJECTOR,
                        element=proj["fqn"],
                        message=f"Projection `{proj['name']}` has no projector "
                        f"to populate it",
                    )
                )

    def _diagnose_unsourced_projection_field(self, ir: dict[str, Any]) -> None:
        """Report UNSOURCED_PROJECTION_FIELD for each field no projector writes.

        A projector method writes a field when it constructs the projection with
        the field as a keyword, or assigns an attribute of that name. Any method
        of any projector of the projection counts, helper methods as well as
        ``@on`` handlers. A delete does not count. A write on a handler's
        parameter or a helper's receiver does not count either. The rule emits
        nothing for a projection that is ``externally_populated``, or that is
        constructed with a ``**kwargs`` splat or a positional argument. It also
        emits nothing when the projectors show no write to any of the fields.
        The ``identity_field`` and a ``@computed`` field are never reported.
        """
        registry = self._domain._domain_registry
        projector_cls_by_fqn = {
            fqn(record.cls): record.cls
            for record in registry._elements.get("PROJECTOR", {}).values()
        }

        for proj_entry in ir["projections"].values():
            proj = proj_entry["projection"]
            if proj.get("options", {}).get("externally_populated"):
                continue

            written, dynamic = self._projection_writes(
                proj, proj_entry["projectors"], projector_cls_by_fqn
            )

            # A dynamic construction anywhere in the union makes the field set
            # unknowable. A union with no write gives no evidence, so the rule
            # reports nothing.
            if dynamic or not written:
                continue

            self._emit_unsourced_projection_fields(proj, written)

    def _projection_writes(
        self,
        proj: dict[str, Any],
        projectors: dict[str, Any],
        projector_cls_by_fqn: dict[str, type],
    ) -> tuple[set[str], bool]:
        """Return the projection fields its projectors write, and a dynamic flag.

        The flag is ``True`` when any projector method builds the projection
        from a ``**kwargs`` splat or a positional argument.
        """
        written: set[str] = set()
        dynamic = False
        for projector_fqn, projector_entry in projectors.items():
            cls = projector_cls_by_fqn.get(projector_fqn)
            entry = self.view.element_class_entry(cls) if cls is not None else None
            if entry is None:
                continue
            if self._projector_writes(entry, projector_entry, proj, written):
                dynamic = True
        return written, dynamic

    def _projector_writes(
        self,
        entry: Any,
        projector_entry: dict[str, Any],
        proj: dict[str, Any],
        written: set[str],
    ) -> bool:
        """Add the projection fields one projector writes to ``written``.

        Returns whether any of its methods builds the projection dynamically.
        """
        proj_fqn = proj["fqn"]
        proj_fields = proj.get("fields", {})
        handler_names = {
            name
            for names in projector_entry.get("handlers", {}).values()
            for name in names
        }
        dynamic = False
        for method in entry.methods:
            facts = self.view.method_facts(entry.module, method.node)
            if self._record_constructions(facts, proj_fqn, written):
                dynamic = True
            writes = self._record_attribute_writes(
                entry, method, facts, proj_fields, handler_names
            )
            written.update(attribute.name for attribute in writes)
        return dynamic

    @staticmethod
    def _record_constructions(facts: Any, proj_fqn: str, written: set[str]) -> bool:
        """Add the fields each construction of ``proj_fqn`` names to ``written``.

        Returns whether any such construction is dynamic.
        """
        dynamic = False
        for construction in facts.constructions:
            if construction.fqn != proj_fqn:
                continue
            # Only a construction can disable the rule. A
            # ``QuerySet.update(**data)`` also fills fields from a mapping, but its
            # ``CallFact`` carries only the callee name, so it cannot be told
            # apart from ``dict.update``.
            if construction.dynamic_kwargs or (construction.positional_template):
                dynamic = True
            written.update(construction.field_names)
        return dynamic

    def _record_attribute_writes(
        self,
        entry: Any,
        method: Any,
        facts: Any,
        proj_fields: dict[str, Any],
        handler_names: set[str],
    ) -> list[Any]:
        """Return a method's attribute writes that can be writes to the record."""
        writes = [
            attribute
            for attribute in facts.attributes
            if attribute.is_write
            and not attribute.is_delete
            and attribute.name in proj_fields
        ]
        if not writes:
            return writes
        if method.name in handler_names:
            # A handler's parameters are the projector and the message, so a
            # write on one is never a record write. The flow query walks the
            # whole method, so the code asks for it only when a write needs
            # judging.
            excluded = {
                definition.name
                for definition in self.view.method_flow(
                    entry.module, method.node
                ).parameters
            }
        else:
            excluded = self._helper_receiver(method)
        return [attribute for attribute in writes if attribute.receiver not in excluded]

    @staticmethod
    def _helper_receiver(method: Any) -> set[str]:
        """Return the receiver parameter name of a non-static helper method."""
        # A helper's parameter is often the record (``_apply(self, record,
        # event)``), so only the receiver is dropped. The first parameter of a
        # non-static method is the projector, never a record.
        positional = method.node.args.posonlyargs or method.node.args.args
        return (
            {positional[0].arg}
            if positional and "staticmethod" not in method.decorators
            else set()
        )

    def _emit_unsourced_projection_fields(
        self, proj: dict[str, Any], written: set[str]
    ) -> None:
        """Report UNSOURCED_PROJECTION_FIELD for each unwritten projection field."""
        proj_fqn = proj["fqn"]
        identity_field = proj.get("identity_field")
        exempt = {identity_field} if identity_field is not None else set()
        for field_name, entry in proj.get("fields", {}).items():
            # A ``@computed`` method fills its field, so no projector writes it.
            if field_name in written or field_name in exempt or "computed" in entry:
                continue
            self._diagnostics.append(
                build_diagnostic(
                    DiagnosticCode.UNSOURCED_PROJECTION_FIELD,
                    element=proj_fqn,
                    message=f"Field `{field_name}` on projection "
                    f"`{proj['name']}` is filled by no projector write, so "
                    f"it renders as a dead column.",
                    field=field_name,
                )
            )

    def _diagnose_unbounded_indexed_string(self, ir: dict[str, Any]) -> None:
        """Report UNBOUNDED_INDEXED_STRING for each indexed string or bytes field with no bound.

        The rule checks the aggregate fields a declared index includes. A
        ``"String"`` or ``"Bytes"`` field with no ``max_length`` key is
        unbounded. The rule skips a field of kind ``auto``. An index on an
        unbounded field produces DDL that fails on SQL Server, needs a prefix
        length on MySQL, and is inefficient on PostgreSQL.

        The rule emits one finding per flagged field per index. A field in two
        indexes yields two findings. A composite index over one bounded and one
        unbounded field yields one finding, for the unbounded field.
        """
        abstract_fqns = self._abstract_aggregate_fqns()
        for cluster in ir["clusters"].values():
            aggregate = cluster["aggregate"]
            # An abstract aggregate is a base that is never instantiated. It
            # emits no DDL. Its indexes describe a shape no table is built from,
            # because the concrete subclass does not carry them. The other
            # cluster-walking design rules skip it too.
            if aggregate["fqn"] in abstract_fqns:
                continue
            for index in aggregate.get("indexes", []):
                self._diagnose_unbounded_index(aggregate, index)

    def _diagnose_unbounded_index(
        self, aggregate: dict[str, Any], index: dict[str, Any]
    ) -> None:
        """Report UNBOUNDED_INDEXED_STRING for each unbounded field in one index."""
        fields = aggregate.get("fields", {})
        index_name = index.get("name", "(unnamed)")

        # A field listed twice in one index counts once, so a degenerate
        # ``Index("body", "body")`` yields one finding. ``dict.fromkeys`` keeps
        # declaration order.
        for field_name in dict.fromkeys(index["fields"]):
            # A field name can name a value-object or association attribute that
            # the scalar fields dict lacks, and the loop skips it without raising.
            field = fields.get(field_name)
            if field is None or field["kind"] == "auto":
                continue

            # The SQLAlchemy adapter gives a ``bytes`` field a binary column with
            # no length, so an index over it has the same DDL problem. The IR
            # records a ``Custom(bytes)`` field as ``Bytes`` too, so the rule
            # cannot tell the two apart.
            field_type = field.get("type")
            if field_type not in ("String", "Bytes") or "max_length" in field:
                continue

            if field_type == "Bytes":
                problem = (
                    "is an unbounded `Bytes` field. The SQL Server and MySQL "
                    "providers refuse the index, unless a custom database model "
                    "declares a sized column for the field"
                )
                suggestion = (
                    f"Leave {field_name} out of the index, or declare a sized "
                    f"column for it in a custom database model"
                )
            else:
                problem = (
                    f"is an unbounded string (`{field_type}`). SQL Server rejects "
                    f"indexes on unbounded strings, MySQL requires an explicit "
                    f"prefix length"
                )
                suggestion = (
                    f"{field_name}: str = field(max_length=255)  "
                    f"# size to the field's domain"
                )

            self._diagnostics.append(
                build_diagnostic(
                    DiagnosticCode.UNBOUNDED_INDEXED_STRING,
                    element=aggregate["fqn"],
                    message=f"Field `{field_name}` on aggregate "
                    f"`{aggregate['name']}` is included in index "
                    f"`{index_name}` but {problem}, and PostgreSQL builds "
                    f"the index with storage and performance overhead.",
                    field=field_name,
                    suggestion=suggestion,
                )
            )

    def _diagnose_unindexed_filter_path(self, ir: dict[str, Any]) -> None:
        """Report UNINDEXED_FILTER_PATH for each filtered field no index covers.

        The rule reads the repository ``filter``, ``get``, ``find``, ``find_by``
        and ``exclude`` calls in every registered element's methods. It checks
        each aggregate field such a call filters on. It skips a query whose
        target aggregate :meth:`_resolve_filter_target` cannot resolve, and a
        query on an abstract aggregate. :meth:`_covered_index_fields` decides
        coverage. The rule checks only scalar fields. For an operator lookup such
        as ``age__gte``, the rule checks the base field ``age``. The rule emits
        one diagnostic per uncovered field per call site.
        """
        clusters = ir["clusters"]
        aggregate_fqns = set(clusters.keys())
        abstract_fqns = self._abstract_aggregate_fqns()

        # The map reads each cluster's ``repositories`` section and does not
        # resolve each repository again. The map then holds only the
        # repositories of a real, non-internal cluster. Every value is a cluster
        # key.
        repo_to_aggregate = {
            repo_fqn: agg_fqn
            for agg_fqn, cluster in clusters.items()
            for repo_fqn in cluster["repositories"]
        }

        covered_cache: dict[str, set[str]] = {}

        for element_fqn, method_name, call in self._named_field_queries():
            target_fqn = self._resolve_filter_target(
                call.receiver_fqn,
                element_fqn,
                repo_to_aggregate,
                aggregate_fqns,
            )
            # The rule reports a finding only against a resolved target. Protean
            # creates no table for an abstract aggregate. ``target_fqn`` is a
            # cluster key.
            if target_fqn is None or target_fqn in abstract_fqns:
                continue

            aggregate = clusters[target_fqn]["aggregate"]
            if target_fqn not in covered_cache:
                covered_cache[target_fqn] = self._covered_index_fields(aggregate)

            self._diagnose_unindexed_filter_call(
                aggregate, covered_cache[target_fqn], call, element_fqn, method_name
            )

    def _named_field_queries(self) -> Iterator[tuple[str, str, Any]]:
        """Yield ``(element_fqn, method_name, call)`` for each field-filter query.

        A field-filter query is a repository query call to one of the
        ``FILTER_PATH_QUERY_METHODS`` that names at least one field.
        """
        # Sorted-FQN order makes the findings deterministic whatever the
        # registration order. ``element_fqn`` is the enclosing element, which
        # resolves a self-rooted query written inside a repository.
        for element_fqn, cls in self._registered_elements_by_key():
            for method_name, facts in self.view.element_facts(cls).items():
                for call in facts.calls:
                    if self._is_named_field_query(call):
                        yield element_fqn, method_name, call

    def _registered_elements_by_key(self) -> list[tuple[str, type]]:
        """Return ``(registry key, cls)`` of each non-internal element, key-sorted."""
        registry = self._domain._domain_registry
        elements: list[tuple[str, type]] = []
        for records in registry._elements.values():
            for element_fqn, record in records.items():
                if record.internal:
                    continue
                elements.append((element_fqn, record.cls))
        elements.sort(key=lambda item: item[0])
        return elements

    @staticmethod
    def _is_named_field_query(call: Any) -> bool:
        """Return whether a call is a field-filter repository query."""
        if call.receiver_role is not ReceiverRole.REPOSITORY_QUERY:
            return False
        # A persist (``add``) or a dynamic ``filter(**kwargs)`` names no field.
        return call.method in FILTER_PATH_QUERY_METHODS and bool(call.field_names)

    def _diagnose_unindexed_filter_call(
        self,
        aggregate: dict[str, Any],
        covered: set[str],
        call: Any,
        element_fqn: str,
        method_name: str,
    ) -> None:
        """Report UNINDEXED_FILTER_PATH for each uncovered field one query names."""
        fields = aggregate.get("fields", {})
        seen: set[str] = set()
        for raw_name in call.field_names:
            # An operator lookup (``age__gte``, ``status__in``) filters its base
            # field, so the loop strips the ``__<lookup>`` suffix. The loop
            # checks each base once per call site, because ``age__gte`` and
            # ``age__lte`` name the one field ``age``. A query reads a whole key
            # that names a field first, so a field called ``age__gte`` keeps its
            # name.
            field_name = (
                raw_name if raw_name in fields else raw_name.rpartition("__")[0]
            )
            if field_name in seen:
                continue
            seen.add(field_name)

            field = fields.get(field_name)
            # Only a real scalar field has a column of its own name that an
            # index can cover. An unknown name, a value-object attribute or an
            # association names no such column. ``UNBOUNDED_INDEXED_STRING``
            # checks the same scalar fields.
            if (
                field is None
                or field.get("kind") in NON_SCALAR_FILTER_FIELD_KINDS
                or field_name in covered
            ):
                continue
            self._emit_unindexed_filter_path(
                aggregate,
                field_name,
                element_fqn,
                method_name,
                call.location,
            )

    @staticmethod
    def _covered_index_fields(aggregate: dict[str, Any]) -> set[str]:
        """Return the fields an aggregate's declared indexes cover for a filter.

        The identity field is covered (every aggregate IR carries a non-empty
        ``identity_field``). So is any field with a single-column ``unique``
        constraint, and the leading column of each ``Index``. A non-leading composite
        column is not covered, because a filter on it alone cannot use the
        composite index.
        """
        # The extractor defaults ``identity_field`` to ``"id"``, so it is never
        # empty.
        covered: set[str] = {aggregate["identity_field"]}

        for field_name, field in aggregate.get("fields", {}).items():
            # A field-level ``unique`` constraint is a real index on a relational
            # backend. The extractor leaves the ``unique`` key off the identifier
            # field. This branch therefore adds only unique fields other than the
            # primary key.
            if field.get("unique"):
                covered.add(field_name)

        for index in aggregate.get("indexes", []):
            columns = index.get("fields")
            if columns:
                covered.add(columns[0])

        return covered

    @staticmethod
    def _resolve_filter_target(
        receiver_fqn: str | None,
        element_fqn: str,
        repo_to_aggregate: dict[str, str],
        aggregate_fqns: set[str],
    ) -> str | None:
        """Return the FQN of the aggregate a query call-site filters, or ``None``.

        1. A receiver that resolves to a registered repository gives that
           repository's aggregate.
        2. A receiver that resolves to a registered aggregate gives that
           aggregate.
        3. A self-rooted receiver (``self._dao``, so ``receiver_fqn`` is
           ``None``) inside a repository gives that repository's aggregate.
        4. Anything else gives ``None``.

        A returned FQN is always a key of ``ir["clusters"]``.
        """
        if receiver_fqn is None:
            # A receiver of ``None`` is case 3, a self-query inside a repository.
            # Outside a repository, ``get`` returns ``None``, which is case 4.
            return repo_to_aggregate.get(element_fqn)
        if receiver_fqn in repo_to_aggregate:
            return repo_to_aggregate[receiver_fqn]  # case 1
        if receiver_fqn in aggregate_fqns:
            return receiver_fqn  # case 2
        return None  # case 4

    def _emit_unindexed_filter_path(
        self,
        aggregate: dict[str, Any],
        field_name: str,
        source_fqn: str,
        method_name: str,
        location: SourceLocation,
    ) -> None:
        """Append one UNINDEXED_FILTER_PATH finding for a filtered field.

        The message names the call site by the enclosing element's FQN, its
        method and the source line. These are stable across machines. The
        message leaves out the absolute file path that ``location`` carries.
        Diagnostics are part of the content-checksummed IR (see
        :data:`~protean.ir.constants.VOLATILE_IR_KEYS`). An absolute path would
        make a committed baseline machine-specific.
        """
        where = f"{source_fqn}.{method_name}, line {location.line}"
        self._diagnostics.append(
            build_diagnostic(
                DiagnosticCode.UNINDEXED_FILTER_PATH,
                element=aggregate["fqn"],
                message=f"Field `{field_name}` on aggregate `{aggregate['name']}` is "
                f"filtered by `{where}` but no declared index covers it, so "
                f"the query scans the whole table.",
                field=field_name,
                suggestion=f'Index("{field_name}")  # add to `{aggregate["name"]}` indexes',
            )
        )

    def _diagnose_enum_compared_with_raw_value(self) -> None:
        """Report ENUM_COMPARED_WITH_RAW_VALUE for an Enum field compared with a raw value.

        The rule reads the comparison facts of every registered element's
        methods. It checks a comparison of ``self.<field>`` whose field type is
        an Enum class or ``<Enum> | None``. It skips an element without fields,
        a name that is no field, a field with no ``_python_type``, a method
        whose ``self`` is not the element instance, and a comparison where the
        method rebinds ``self``. A ``.value`` operand counts
        only when the dotted name before ``.value`` resolves to a live Enum
        member. The rule emits one diagnostic for each adjacent pair of a
        comparison chain.
        """
        for element_fqn, cls in self._registered_elements_by_key():
            if not has_fields(cls):
                continue
            for found in self._enum_raw_comparisons(cls):
                self._emit_enum_compared_with_raw_value(element_fqn, cls, *found)

    def _enum_raw_comparisons(
        self, cls: type
    ) -> Iterator[tuple[str, ComparisonFact, type[Enum], list[str | int], bool]]:
        """Yield each comparison of an Enum field of ``cls`` with raw values.

        Each item is the method name, the comparison, the field's Enum class,
        the raw values the comparison names, and whether the values stand for
        every operand of the comparison.
        """
        field_map = element_fields(cls)
        facts_by_name = self.view.element_facts(cls)
        for method in self.view.element_methods(cls):
            if not _self_is_instance(method):
                continue
            for comparison in facts_by_name[method.name].comparisons:
                if comparison.receiver != "self" or comparison.rebound_receiver:
                    continue
                field = field_map.get(comparison.name)
                enum_cls = _enum_class(getattr(field, "_python_type", None))
                if enum_cls is None:
                    continue
                values, complete = _comparison_values(comparison)
                if values:
                    yield method.name, comparison, enum_cls, values, complete

    def _emit_enum_compared_with_raw_value(
        self,
        element_fqn: str,
        cls: type,
        method_name: str,
        comparison: ComparisonFact,
        enum_cls: type[Enum],
        values: list[str | int],
        complete: bool,
    ) -> None:
        """Append one ENUM_COMPARED_WITH_RAW_VALUE finding for a comparison.

        The message names the member that holds each value, or states that no
        member holds it and lists the Enum's members. The suggestion rewrites
        the comparison with members only when ``complete`` is true and a member
        holds every value. Otherwise the registry's fix stands.
        """
        enum_name = _enum_display_name(enum_cls)
        held: list[str] = []
        parts: list[str] = []
        for value in values:
            text = json.dumps(value, ensure_ascii=False)
            member = _member_holding(enum_cls, value)
            if member is None:
                parts.append(f"no member of `{enum_name}` holds `{text}`")
            else:
                held.append(f"{enum_name}.{member.name}")
                parts.append(f"`{text}` is the value of `{held[-1]}`")
        message = (
            f"Method `{method_name}` of `{cls.__name__}` compares Enum field "
            f"`{comparison.name}` with a raw value (line {comparison.location.line}), "
            f"and the field holds a member of `{enum_name}`: {'; '.join(parts)}."
        )
        if len(held) < len(values):
            members = ", ".join(
                f"`{enum_name}.{m.name}`" for m in _declared_members(enum_cls)
            )
            message += f" The members of `{enum_name}` are {members}."
            suggestion = None
        elif not complete:
            suggestion = None
        elif comparison.operator in ("==", "!="):
            suggestion = f"self.{comparison.name} {comparison.operator} {held[0]}"
        else:
            # A one-item tuple needs its trailing comma.
            items = ", ".join(held) + ("," if len(held) == 1 else "")
            suggestion = f"self.{comparison.name} {comparison.operator} ({items})"
        self._diagnostics.append(
            build_diagnostic(
                DiagnosticCode.ENUM_COMPARED_WITH_RAW_VALUE,
                element=element_fqn,
                field=comparison.name,
                message=message,
                suggestion=suggestion,
            )
        )

    def _diagnose_plain_alias_field_type(self) -> None:
        """Report PLAIN_ALIAS_FIELD_TYPE for a field whose type uses a plain alias.

        The rule reports an alias that the domain's own modules assign. Apart
        from ``dict`` keys, its value holds only simple types and collections.
        The rule emits one diagnostic for each field and names every such alias
        in the field's annotation. The message and the suggestion hold the lines
        to write. The rule skips a field whose source it cannot read.
        """
        finder = PlainAliasFinder(self._domain, self.source, self.index)
        for element_fqn, cls in self._registered_elements_by_key():
            if not has_fields(cls):
                continue
            for field_name in element_fields(cls):
                found = finder.aliases_of(cls, field_name)
                if found is None:
                    continue
                named = ", and ".join(
                    f"the plain alias `{alias.name}` from `{alias.module}`"
                    for alias in found.aliases
                )
                lines = list(found.type_statements)
                fix = "Declare " + " and ".join(f"`{line}`" for line in lines)
                if found.declaration is not None:
                    fix += (
                        f", and write the field in `{found.owner}` as "
                        f"`{found.declaration}`"
                    )
                    lines.append(found.declaration)
                self._diagnostics.append(
                    build_diagnostic(
                        DiagnosticCode.PLAIN_ALIAS_FIELD_TYPE,
                        element=element_fqn,
                        field=field_name,
                        message=f"Field `{field_name}` of `{cls.__name__}` uses "
                        f"{named}, so the IR records no name for its type. "
                        f"{fix}.",
                        suggestion="\n".join(lines),
                    )
                )

    def _diagnose_value_object_entity_mismatch(self, ir: dict[str, Any]) -> None:
        """Report VALUE_OBJECT_ENTITY_MISMATCH for a value object that differs from the entity it is converted to.

        The rule reads each ``from_value_object`` call in the methods of the
        registered elements. It emits one diagnostic for each differing field of
        each value object and entity pair, and names the pair's first call site
        by element, method and line.
        """
        classes = dict(self._unique_registered_elements())
        finder = ConversionFinder(self.view, self.source, ir, classes)
        first_sites: dict[tuple[str, str], tuple[str, str, int]] = {}
        for element_fqn, cls in self._registered_elements_by_key():
            for conversion in finder.conversions_in(cls):
                pair = (conversion.value_object, conversion.entity)
                site = (element_fqn, conversion.method_name, conversion.line)
                first_sites[pair] = min(site, first_sites.get(pair, site))

        for (vo_fqn, entity_fqn), site in sorted(first_sites.items()):
            value_object = finder.value_objects[vo_fqn]
            entity = finder.entities[entity_fqn]
            mismatches = field_mismatches(
                value_object["fields"],
                entity["fields"],
                self._part_of_fqn(classes.get(entity_fqn)),
            )
            for field_name, differences in mismatches.items():
                self._emit_value_object_entity_mismatch(
                    value_object, entity, site, field_name, differences
                )

    def _part_of_fqn(self, cls: Any) -> str | None:
        """Return the FQN of the class ``cls`` is ``part_of``, or ``None``.

        The IR entry of an entity names only the aggregate at the root.
        """
        parent = getattr(getattr(cls, "meta_", None), "part_of", None)
        return None if parent is None else self._resolved_fqn(parent)

    def _emit_value_object_entity_mismatch(
        self,
        value_object: dict[str, Any],
        entity: dict[str, Any],
        site: tuple[str, str, int],
        field_name: str,
        differences: dict[str, tuple[Any, Any]] | None,
    ) -> None:
        """Append one VALUE_OBJECT_ENTITY_MISMATCH finding for a field.

        ``differences`` is ``None`` when the value object lacks the field.
        """
        element_fqn, method_name, line = site
        vo_name, entity_name = value_object["name"], entity["name"]
        # The message is part of the checksummed IR, so it leaves out the file
        # path, which differs between machines.
        converted = (
            f"`{element_fqn}.{method_name}, line {line}` converts `{vo_name}` "
            f"to `{entity_name}`"
        )
        if differences is None:
            message = (
                f"Value object `{vo_name}` does not declare field `{field_name}` "
                f"of `{entity_name}`. {converted}."
            )
        else:
            message = (
                f"Field `{field_name}` of value object `{vo_name}` differs from "
                f"the same field of `{entity_name}`: "
                f"{describe_differences(differences, vo_name, entity_name)}. "
                f"{converted}."
            )
        self._diagnostics.append(
            build_diagnostic(
                DiagnosticCode.VALUE_OBJECT_ENTITY_MISMATCH,
                element=value_object["fqn"],
                field=field_name,
                message=message,
            )
        )

    def _diagnose_upcaster_gap(self, ir: dict[str, Any]) -> None:
        """Report UPCASTER_GAP for an event with no upcaster path to its version.

        The rule flags an event at version N > 1 whose stored predecessors have
        no upcaster path to N. It flags the gap at build time, before a read
        fails. It reads the events from the registry, because the IR does not
        hold an event's ``abstract`` flag, and the upcaster edges from
        ``ir["upcasters"]``. A malformed chain (duplicate, cyclic, non-convergent)
        is already an error that stops ``init()``. The rule therefore reaches
        only two silent cases: no upcasters at all, or partial coverage of
        ``1..N-1``.
        """
        registry = self._domain._domain_registry

        edges_by_event: dict[str, list[tuple[int, int]]] = {
            name: [(edge["from_version"], edge["to_version"]) for edge in edges]
            for name, edges in ir.get("upcasters", {}).items()
        }

        for record in registry._elements.get("EVENT", {}).values():
            if record.internal or record.auto_generated:
                continue
            event_cls = record.cls
            if getattr(event_cls.meta_, "abstract", False):
                continue
            current_version = getattr(event_cls, "__version__", 1)
            if current_version <= 1:
                continue

            missing = missing_upcaster_source_versions(
                edges_by_event.get(event_cls.__name__, []), current_version
            )
            if missing:
                versions = ", ".join(f"v{v}" for v in missing)
                self._diagnostics.append(
                    build_diagnostic(
                        DiagnosticCode.UPCASTER_GAP,
                        element=fqn(event_cls),
                        message=f"Event `{event_cls.__name__}` is at version "
                        f"{current_version}; stored payloads at {versions}, if "
                        f"any exist, have no upcaster path to "
                        f"v{current_version} and would fail to deserialize. "
                        f"Add upcasters covering the missing versions.",
                    )
                )

    def _diagnose_post_init_never_called(self) -> None:
        """Report POST_INIT_NEVER_CALLED for an element that has ``__post_init__``.

        Elements built on a Pydantic model are in scope. Pydantic calls
        ``model_post_init`` and never ``__post_init__``, so the method never
        runs. The rule also reports a method the element inherits from a mixin
        or a base class. It skips internal, auto-generated and abstract
        elements, so an abstract base's method is reported on each concrete
        element that inherits it. A ``__post_init__`` set to ``None`` or to
        another non-callable value is not reported.
        """
        for kind, cls in self._concrete_model_elements():
            owner = next(
                (base for base in cls.__mro__ if "__post_init__" in vars(base)),
                None,
            )
            # Resolve through the class so a classmethod or other descriptor
            # is checked as the method it binds to.
            if owner is None or not callable(getattr(cls, "__post_init__", None)):
                continue
            label = kind.replace("_", " ").capitalize()
            if owner is cls:
                verb, source = "defines", ""
            else:
                # Two classes can share a short name across modules.
                owner_name = (
                    owner.__name__ if owner.__name__ != cls.__name__ else fqn(owner)
                )
                verb, source = "has", f", inherited from `{owner_name}`"
            self._diagnostics.append(
                build_diagnostic(
                    DiagnosticCode.POST_INIT_NEVER_CALLED,
                    element=fqn(cls),
                    message=f"{label} `{cls.__name__}` {verb} `__post_init__`"
                    f"{source}, which Protean never calls.",
                )
            )

    def _concrete_model_elements(self) -> Iterator[tuple[str, type]]:
        """Yield ``(kind, class)`` for each registered element built on a Pydantic model.

        Internal, auto-generated and abstract elements are left out.
        """
        registry = self._domain._domain_registry
        for kind, records in registry._elements.items():
            for record in records.values():
                cls = record.cls
                if record.internal or record.auto_generated:
                    continue
                if not issubclass(cls, BaseModel):
                    continue
                if getattr(getattr(cls, "meta_", None), "abstract", False):
                    continue
                yield kind, cls

    def _abstract_aggregate_fqns(self) -> set[str]:
        """Return the FQNs of registered aggregates marked ``abstract``.

        The ``options`` block of an aggregate's IR does not hold ``abstract``, so
        the registry is the source of truth, as in
        ``_diagnose_aggregate_no_invariants``. Abstract aggregates still get
        clusters, because ``_build_clusters`` skips only ``record.internal``. The
        design rules that walk clusters filter them out with this set. They then
        never flag a shape that exists only on a non-instantiable base.
        """
        registry = self._domain._domain_registry
        return {
            fqn(record.cls)
            for record in registry._elements.get("AGGREGATE", {}).values()
            if getattr(record.cls.meta_, "abstract", False)
        }

    def _diagnose_cross_aggregate_reference(self, ir: dict[str, Any]) -> None:
        """Report CROSS_AGGREGATE_REFERENCE for a reference to another aggregate's root.

        The rule applies Vernon's Rule 3 for aggregate design to ``Reference``
        fields: aggregates reference each other by identity. A child entity often
        references its own aggregate root. That reference stays inside one
        aggregate. Its ``target`` equals the enclosing cluster key, and the rule
        never flags it. The rule checks only ``kind == "reference"`` fields and
        leaves out ``has_one`` and ``has_many`` associations. It skips
        framework-injected back-references (``auto_generated``) and abstract
        aggregates.
        """
        cluster_keys = set(ir["clusters"])
        abstract_fqns = self._abstract_aggregate_fqns()
        for own, cluster in ir["clusters"].items():
            if cluster["aggregate"]["fqn"] in abstract_fqns:
                continue
            # The root and every child entity belong to this cluster, so the own
            # cluster of any field found here is the current cluster key.
            owners = [(cluster["aggregate"]["fqn"], cluster["aggregate"]["fields"])]
            owners.extend(
                (entity["fqn"], entity["fields"])
                for entity in cluster["entities"].values()
            )
            for element_fqn, fields in owners:
                self._diagnose_cross_references_in(
                    element_fqn, fields, own, cluster_keys
                )

    def _diagnose_cross_references_in(
        self,
        element_fqn: str,
        fields: dict[str, Any],
        own: str,
        cluster_keys: set[str],
    ) -> None:
        """Report CROSS_AGGREGATE_REFERENCE for each field that targets another root."""
        for field_name, field in fields.items():
            if field.get("kind") != "reference":
                continue
            if field.get("auto_generated"):
                continue
            target = field.get("target")
            if target in cluster_keys and target != own:
                self._diagnostics.append(
                    build_diagnostic(
                        DiagnosticCode.CROSS_AGGREGATE_REFERENCE,
                        element=element_fqn,
                        message=f"Reference `{field_name}` points at a "
                        f"different aggregate's root `{target}`; "
                        f"aggregates should reference each other by "
                        f"identity, not by `Reference`.",
                        field=field_name,
                    )
                )

    def _diagnose_es_aggregate_no_events(self, ir: dict[str, Any]) -> None:
        """Report ES_AGGREGATE_NO_EVENTS for an event-sourced aggregate with no events.

        An ``event_sourced=True`` aggregate with no domain events has no state
        history and cannot be rebuilt by replay. The framework generates a
        snapshot event for an aggregate with ``fact_events``. That event carries
        ``auto_generated``, and the rule does not count it. A fact-event
        snapshot cannot reconstitute an event-sourced aggregate by replay.
        Abstract aggregates are skipped.
        """
        abstract_fqns = self._abstract_aggregate_fqns()
        for cluster in ir["clusters"].values():
            aggregate = cluster["aggregate"]
            if aggregate["fqn"] in abstract_fqns:
                continue
            if not aggregate["options"].get("is_event_sourced"):
                continue
            domain_events = [
                event
                for event in cluster["events"].values()
                if not event.get("auto_generated", False)
            ]
            if len(domain_events) == 0:
                self._diagnostics.append(
                    build_diagnostic(
                        DiagnosticCode.ES_AGGREGATE_NO_EVENTS,
                        element=aggregate["fqn"],
                        message=f"Event-sourced aggregate `{aggregate['name']}` has "
                        f"no events; it records no state changes and cannot "
                        f"be rebuilt from its stream.",
                    )
                )

    def _diagnose_es_state_changed_outside_apply(self, ir: dict[str, Any]) -> None:
        """Report ES_STATE_CHANGED_OUTSIDE_APPLY for a field change outside ``@apply``.

        The rule reads the methods written in the body of each event-sourced
        aggregate and of each entity in its cluster. It reports a method that
        assigns, augments or deletes ``self.<field>``, or calls
        ``self.add_<field>`` or ``self.remove_<field>`` on a ``HasMany`` field.
        It also reports an in-place change to a ``List`` or ``Dict`` field: a
        call such as ``self.tags.append(tag)``, an item assignment or an item
        ``del``. It does not report a set method call such as
        ``self.labels.add(label)``, which raises at run time. ``self`` is the
        method's first parameter. A field is a declared field of the class or an
        attribute one stores, such as the ``<name>_id`` of a ``Reference``.

        The rule skips abstract aggregates, ``@apply`` methods, dunder methods,
        ``model_post_init``, class methods and static methods. A
        ``model_post_init`` override that assigns a field after calling
        ``super().model_post_init(context)`` raises at run time, and the rule
        does not report it. The rule also skips a method that an ``@apply``
        method calls, directly or through other methods, as
        :func:`_apply_reached` matches calls. Such a method is skipped even when
        other code also calls it.
        """
        fqn_to_cls = self._registered_classes_and_events()[0]
        abstract_fqns = self._abstract_aggregate_fqns()
        for agg_fqn, cluster in sorted(ir["clusters"].items()):
            event_sourced = cluster["aggregate"]["options"].get("is_event_sourced")
            if agg_fqn in abstract_fqns or not event_sourced:
                continue
            entities = [fqn_to_cls[ent_fqn] for ent_fqn in sorted(cluster["entities"])]
            self._diagnose_cluster_state_changes(fqn_to_cls[agg_fqn], entities)

    def _diagnose_cluster_state_changes(
        self, aggregate: type, entities: list[type]
    ) -> None:
        """Report each field change outside ``@apply`` in one event-sourced cluster."""
        methods: list[_ClusterMethod] = []
        fields: dict[type, _FieldNames] = {}
        for cls in (aggregate, *entities):
            facts_by_name = self.view.element_facts(cls)
            methods.extend(
                _ClusterMethod(cls, method, facts_by_name[method.name])
                for method in self.view.element_methods(cls)
            )
            fields[cls] = _field_names(cls)
        reached = _apply_reached(aggregate, methods, fields)
        for position, (cls, method, facts) in enumerate(methods):
            receiver = _receiver_parameter(method.node)
            if position in reached or receiver is None or not _may_change_state(method):
                continue
            changes = _state_changes(facts, method.node, receiver, fields[cls])
            if not changes:
                continue
            owner = (
                f"event-sourced aggregate `{cls.__name__}`"
                if cls is aggregate
                else f"entity `{cls.__name__}` of event-sourced aggregate "
                f"`{aggregate.__name__}`"
            )
            for field_name, (action, line) in changes.items():
                self._diagnostics.append(
                    build_diagnostic(
                        DiagnosticCode.ES_STATE_CHANGED_OUTSIDE_APPLY,
                        element=fqn(cls),
                        field=field_name,
                        message=f"Method `{method.name}` of {owner} {action} "
                        f"(line {line}) outside an `@apply` method, so Protean "
                        f"raises `IncorrectUsageError` if the method runs outside "
                        f"an `@apply` method.",
                    )
                )

    def _diagnose_handler_persists_and_calls_out(self, ir: dict[str, Any]) -> None:
        """Report HANDLER_PERSISTS_AND_CALLS_OUT for I/O after a handler persists.

        A handler method counts when one run of it calls a known I/O library
        after a ``repository_for(...)`` call. The rule reports the first such
        I/O call of each method, in source order. It scans event handlers,
        command handlers, projectors and process managers. Both calls must
        resolve statically, and only the method's own body is read. See
        ADR-0031.
        """
        # Process managers run their own dispatch loop. That loop also wraps each
        # method in a UnitOfWork, so the hazard is the same. ADR-0031 defers
        # process managers on sibling failure isolation, a state-transition
        # question. This rule is about transaction boundaries, which mean the
        # same for a process manager.
        handler_types = (
            "EVENT_HANDLER",
            "COMMAND_HANDLER",
            "PROJECTOR",
            "PROCESS_MANAGER",
        )

        # ``_elements[<type>]`` is keyed by FQN. The registry files each class
        # under exactly one type. No class appears twice in the list. Sorting
        # keeps the diagnostic order stable.
        registry = self._domain._domain_registry
        scanned = sorted(
            (element_fqn, record.cls)
            for element_type in handler_types
            for element_fqn, record in registry._elements.get(element_type, {}).items()
            if not record.internal
        )

        for element_fqn, cls in scanned:
            for calls in self.view.external_calls_after_persist(cls).values():
                io = calls[0]
                self._diagnostics.append(
                    build_diagnostic(
                        DiagnosticCode.HANDLER_PERSISTS_AND_CALLS_OUT,
                        element=element_fqn,
                        message=f"Handler `{cls.__name__}` method "
                        f"`{io.method_name}` persists, then calls "
                        f"`{io.callee_fqn}` (line {io.location.line}), which "
                        f"can hold the transaction open across the call.",
                    )
                )

    def _event_store_commits_on_own_connection(self) -> bool:
        """Return whether the event store commits appends on its own connection.

        Only a SQL event store with no ``database_uri`` shares the Unit of
        Work's transaction. Every other store, a third-party one included,
        commits on its own connection.
        """
        store = self._domain.config.get("event_store")
        if not isinstance(store, dict):
            # A non-table value names no provider. Skip this rule so that the
            # check still reports the other rules.
            return False
        return not (store.get("provider") == "sql" and not store.get("database_uri"))

    def _diagnose_es_append_mixed_with_database_write(self, ir: dict[str, Any]) -> None:
        """Report ES_APPEND_MIXED_WITH_DATABASE_WRITE for a mix the commit refuses.

        The rule runs only when the event store commits on its own connection.
        It reports a handler method only when one run adds an event-sourced
        aggregate and also adds a state-based aggregate or a projection through
        ``current_domain.repository_for``. It also reports an idempotent
        subscriber method that processes, in its own Unit of Work, a command an
        event-sourced aggregate handles. Only calls the view resolves count,
        and only the method's own body is read.
        """
        if not self._event_store_commits_on_own_connection():
            return

        registry = self._domain._domain_registry
        writable = {
            element_fqn: record.cls
            for element_type in ("AGGREGATE", "PROJECTION")
            for element_fqn, record in registry._elements.get(element_type, {}).items()
        }
        handler_types = (
            "EVENT_HANDLER",
            "COMMAND_HANDLER",
            "PROJECTOR",
            "PROCESS_MANAGER",
        )
        scanned = sorted(
            (element_fqn, record.cls)
            for element_type in handler_types
            for element_fqn, record in registry._elements.get(element_type, {}).items()
            if not record.internal
        )
        for element_fqn, cls in scanned:
            self._report_mixed_handler_writes(element_fqn, cls, writable)

        subscribers = sorted(
            (element_fqn, record.cls)
            for element_fqn, record in registry._elements.get("SUBSCRIBER", {}).items()
            if not record.internal and getattr(record.cls.meta_, "idempotent", False)
        )
        for element_fqn, cls in subscribers:
            self._report_idempotent_subscriber_processes(element_fqn, cls)

    def _report_mixed_handler_writes(
        self, element_fqn: str, cls: type, writable: dict[str, Any]
    ) -> None:
        """Report each method with a run that adds both kinds of element."""
        for method_name, pairs in self.view.repository_write_pairs(cls).items():
            participating = self._mixed_write_participants(pairs, writable)
            sourced, stored = self._mixed_write_buckets(participating, writable)
            if not sourced or not stored:
                continue
            appended = ", ".join(
                f"`{writable[element].__name__}`" for element in sourced
            )
            written = ", ".join(f"`{writable[element].__name__}`" for element in stored)
            self._diagnostics.append(
                build_diagnostic(
                    DiagnosticCode.ES_APPEND_MIXED_WITH_DATABASE_WRITE,
                    element=element_fqn,
                    message=f"Handler `{cls.__name__}` method `{method_name}` "
                    f"adds event-sourced {appended} and writes {written} to a "
                    f"database in one Unit of Work. The event store commits on its own "
                    f"connection, so the commit refuses the mix. Keep one "
                    f"aggregate per Unit of Work.",
                )
            )

    @staticmethod
    def _mixed_write_participants(
        pairs: tuple[tuple[RepositoryWrite, RepositoryWrite], ...],
        writable: dict[str, Any],
    ) -> set[RepositoryWrite]:
        """Keep writes in pairs that mix event-sourced and database elements."""
        participating: set[RepositoryWrite] = set()
        for first, second in pairs:
            first_target = writable.get(first.element_fqn)
            second_target = writable.get(second.element_fqn)
            if first_target is None or second_target is None:
                continue
            first_sourced = getattr(first_target.meta_, "is_event_sourced", False)
            second_sourced = getattr(second_target.meta_, "is_event_sourced", False)
            if first_sourced != second_sourced:
                participating.update((first, second))
        return participating

    @staticmethod
    def _mixed_write_buckets(
        participating: set[RepositoryWrite], writable: dict[str, Any]
    ) -> tuple[list[str], list[str]]:
        """Group participating element FQNs in source order without repeats."""
        sourced: list[str] = []
        stored: list[str] = []
        for write in sorted(
            participating,
            key=lambda write: (write.location.line, write.location.col),
        ):
            target = writable[write.element_fqn]
            bucket = (
                sourced if getattr(target.meta_, "is_event_sourced", False) else stored
            )
            if write.element_fqn not in bucket:
                bucket.append(write.element_fqn)
        return sourced, stored

    def _report_idempotent_subscriber_processes(
        self, element_fqn: str, cls: type
    ) -> None:
        """Report each synchronous ``process()`` of an event-sourced command."""
        # The runtime treats every value other than "async" as synchronous.
        sync_config = (
            self._domain.config.get("command_processing", Processing.ASYNC.value)
            != Processing.ASYNC.value
        )
        reported: set[tuple[str, str]] = set()
        for call in self.view.process_calls(cls):
            synchronous = call.asynchronous is AsynchronousArgument.FALSE or (
                call.asynchronous is AsynchronousArgument.ABSENT and sync_config
            )
            if not synchronous:
                continue
            command = self._handled_event_sourced_command(call.command_fqn)
            if command is None or (call.method_name, call.command_fqn) in reported:
                continue
            reported.add((call.method_name, call.command_fqn))
            self._diagnostics.append(
                build_diagnostic(
                    DiagnosticCode.ES_APPEND_MIXED_WITH_DATABASE_WRITE,
                    element=element_fqn,
                    message=f"Idempotent subscriber `{cls.__name__}` method "
                    f"`{call.method_name}` processes `{command.__name__}` "
                    f"(line {call.location.line}) in the Unit of Work that "
                    f"writes the processed-message marker, and an "
                    f"event-sourced aggregate handles the command. The event "
                    f"store commits on its own connection, so the commit "
                    f"refuses the mix. Drop `idempotent=True` and pass the "
                    f"subscriber's name and the broker message's id as the "
                    f"command's `idempotency_key`.",
                )
            )

    def _handled_event_sourced_command(self, command_fqn: str) -> type | None:
        """Return the command class when an event-sourced aggregate's handler handles it.

        The router finds a command's handler through the stream of the
        aggregate the command belongs to, so the check reads that aggregate and
        the handlers registered on its stream.
        """
        registry = self._domain._domain_registry
        record = registry._elements.get("COMMAND", {}).get(command_fqn)
        if record is None:
            return None
        command: Any = record.cls
        aggregate = getattr(command.meta_, "part_of", None)
        if aggregate is None or not getattr(aggregate.meta_, "is_event_sourced", False):
            return None
        stream_category = getattr(aggregate.meta_, "stream_category", None)
        command_type = getattr(command, "__type__", None)
        for handler_record in registry._elements.get("COMMAND_HANDLER", {}).values():
            handler = handler_record.cls
            handler_aggregate = getattr(handler.meta_, "part_of", None)
            if (
                handler_aggregate is not None
                and getattr(handler_aggregate.meta_, "stream_category", None)
                == stream_category
                and command_type in getattr(handler, "_handlers", {})
            ):
                return typing.cast("type", command)
        return None

    def _diagnose_unraised_event(self, ir: dict[str, Any]) -> None:
        """Report UNRAISED_EVENT for each cluster event that no cluster method raises.

        The rule reads the methods of the cluster's aggregate and entity
        classes. A method raises an event when it both calls ``raise_`` and
        constructs the event. The rule skips fact events and auto-generated
        events. It also skips a cluster whose aggregate is abstract, and a
        cluster none of whose classes resolve to indexed source. Published
        events are checked.
        """
        abstract_fqns = self._abstract_aggregate_fqns()

        # Cluster IR carries FQNs, so the registry maps each aggregate and
        # entity FQN back to its class for the view to read.
        registry = self._domain._domain_registry
        cls_by_fqn: dict[str, type] = {}
        for element_type in ("AGGREGATE", "ENTITY"):
            for record in registry._elements.get(element_type, {}).values():
                cls_by_fqn[fqn(record.cls)] = record.cls

        for _cluster_fqn, cluster in sorted(ir["clusters"].items()):
            if cluster["aggregate"]["fqn"] in abstract_fqns:
                continue

            class_fqns = [cluster["aggregate"]["fqn"], *cluster["entities"].keys()]
            classes = [cls_by_fqn[f] for f in class_fqns if f in cls_by_fqn]

            # Fail open on the class entry: the rule analyzes a cluster only when
            # at least one of its classes resolves to indexed source.
            analyzed = [
                cls for cls in classes if self.view.element_class_entry(cls) is not None
            ]
            if not analyzed:
                continue

            raised_fqns = self._raised_event_fqns(analyzed)
            self._emit_unraised_events(cluster, raised_fqns)

    def _raised_event_fqns(self, classes: list[type]) -> set[str]:
        """Return the FQNs constructed in any method of ``classes`` that raises."""
        # A method raises an event when it calls ``raise_`` and constructs the
        # event. The match is per method and ignores the argument span. The
        # match uses the method name. The factory idiom
        # ``user.raise_(Registered(...))`` leaves the receiver role UNKNOWN.
        raised_fqns: set[str] = set()
        for cls in classes:
            for facts in self.view.element_facts(cls).values():
                if not any(call.method == RAISE_METHOD for call in facts.calls):
                    continue
                for construction in facts.constructions:
                    raised_fqns.add(construction.fqn)
        return raised_fqns

    def _emit_unraised_events(
        self, cluster: dict[str, Any], raised_fqns: set[str]
    ) -> None:
        """Report UNRAISED_EVENT for each checked event missing from ``raised_fqns``."""
        for _event_fqn, event in sorted(cluster["events"].items()):
            if event.get("is_fact_event", False) or event.get("auto_generated", False):
                continue
            if event["fqn"] in raised_fqns:
                continue
            self._diagnostics.append(
                build_diagnostic(
                    DiagnosticCode.UNRAISED_EVENT,
                    element=event["fqn"],
                    message=f"Event {event['name']} is raised by no "
                    f"aggregate or entity method",
                )
            )

    def _diagnose_query_handler_without_query(self, ir: dict[str, Any]) -> None:
        """Report QUERY_HANDLER_WITHOUT_QUERY when a projection declares no query.

        Such a projection has a query handler and no registered ``Query``. No
        caller can invoke that read path.
        """
        for proj in ir["projections"].values():
            if len(proj["query_handlers"]) > 0 and len(proj["queries"]) == 0:
                projection = proj["projection"]
                self._diagnostics.append(
                    build_diagnostic(
                        DiagnosticCode.QUERY_HANDLER_WITHOUT_QUERY,
                        element=projection["fqn"],
                        message=f"Projection `{projection['name']}` has a query "
                        f"handler but no query to serve",
                    )
                )

    def _diagnose_projector_handles_orphaned_event(self, ir: dict[str, Any]) -> None:
        """Report PROJECTOR_HANDLES_ORPHANED_EVENT for each unregistered handled event.

        Such a projector handles an event ``__type__`` that the domain does not
        register. That event can never be dispatched. The cause is typically a
        stale reference after the event's rename or removal. The registered-type
        set holds every registered event. A projector can handle events that
        other aggregates own. The set includes events on ``internal`` aggregates,
        which have no cluster but are still registered and dispatchable.
        """
        registry = self._domain._domain_registry
        registered = {
            getattr(record.cls, "__type__", "")
            for record in registry._elements.get("EVENT", {}).values()
        }
        for proj in ir["projections"].values():
            for projector in proj["projectors"].values():
                for event_type in projector.get("handlers", {}):
                    if event_type not in registered:
                        self._diagnostics.append(
                            build_diagnostic(
                                DiagnosticCode.PROJECTOR_HANDLES_ORPHANED_EVENT,
                                element=projector["fqn"],
                                message=f"Projector `{projector['name']}` handles "
                                f"event `{event_type}` which the domain does "
                                f"not register",
                            )
                        )

    def _diagnose_command_handler_cross_cluster(self, ir: dict[str, Any]) -> None:
        """Report COMMAND_HANDLER_CROSS_CLUSTER when a handler takes a foreign command.

        A command handler in cluster A can handle a command that cluster B owns.
        The write path for that command is then outside B's cluster, across an
        aggregate boundary. A command registered in no cluster has no owner and
        is out of scope. A same-cluster command is the expected case. The rule
        checks commands only. Event handlers can react across clusters.
        """
        cmd_type_to_cluster = {
            command["__type__"]: agg_fqn
            for agg_fqn, cluster in ir["clusters"].items()
            for command in cluster["commands"].values()
        }
        for agg_fqn, cluster in ir["clusters"].items():
            for ch in cluster["command_handlers"].values():
                for command_type in ch.get("handlers", {}):
                    owner = cmd_type_to_cluster.get(command_type)
                    if owner is not None and owner != agg_fqn:
                        self._diagnostics.append(
                            build_diagnostic(
                                DiagnosticCode.COMMAND_HANDLER_CROSS_CLUSTER,
                                element=ch["fqn"],
                                message=f"Command handler `{ch['name']}` in cluster "
                                f"`{agg_fqn}` handles command `{command_type}` "
                                f"owned by cluster `{owner}`",
                            )
                        )

    def _diagnose_aggregate_too_large(self, ir: dict[str, Any]) -> None:
        """Report AGGREGATE_TOO_LARGE for a cluster with more entities than the limit.

        ``[lint] aggregate_size_limit`` in the domain config sets the limit
        (default 5).
        """
        limit = self._domain.config.get("lint", {}).get("aggregate_size_limit", 5)
        for cluster in ir["clusters"].values():
            aggregate = cluster["aggregate"]
            entity_count = len(cluster["entities"])
            if entity_count > limit:
                self._diagnostics.append(
                    build_diagnostic(
                        DiagnosticCode.AGGREGATE_TOO_LARGE,
                        element=aggregate["fqn"],
                        message=f"Aggregate `{aggregate['name']}` has {entity_count} "
                        f"entities (limit: {limit})",
                    )
                )

    def _diagnose_handler_too_broad(self, ir: dict[str, Any]) -> None:
        """Report HANDLER_TOO_BROAD for a handler of more message types than the limit.

        ``[lint] handler_breadth_limit`` in the domain config sets the limit
        (default 5).
        """
        limit = self._domain.config.get("lint", {}).get("handler_breadth_limit", 5)
        for cluster in ir["clusters"].values():
            for ch in cluster["command_handlers"].values():
                handler_count = len(ch.get("handlers", {}))
                if handler_count > limit:
                    self._diagnostics.append(
                        build_diagnostic(
                            DiagnosticCode.HANDLER_TOO_BROAD,
                            element=ch["fqn"],
                            message=f"Handler `{ch['name']}` handles {handler_count} "
                            f"message types (limit: {limit})",
                        )
                    )
            for eh in cluster["event_handlers"].values():
                handler_count = len(eh.get("handlers", {}))
                if handler_count > limit:
                    self._diagnostics.append(
                        build_diagnostic(
                            DiagnosticCode.HANDLER_TOO_BROAD,
                            element=eh["fqn"],
                            message=f"Handler `{eh['name']}` handles {handler_count} "
                            f"message types (limit: {limit})",
                        )
                    )

    def _diagnose_event_without_data(self, ir: dict[str, Any]) -> None:
        """Report EVENT_WITHOUT_DATA for an event with no user-defined fields.

        Such an event carries no information beyond its type name. That is
        usually a mistake, because an event should capture the data of the state
        change. Auto-generated fields (``id``, ``_metadata``) do not count.
        """
        for cluster in ir["clusters"].values():
            for event in cluster["events"].values():
                if event.get("is_fact_event", False):
                    continue
                if event.get("auto_generated", False):
                    continue
                if not self._event_user_fields(event):
                    self._diagnostics.append(
                        build_diagnostic(
                            DiagnosticCode.EVENT_WITHOUT_DATA,
                            element=event["fqn"],
                            message=f"Event `{event['name']}` has no user-defined fields",
                        )
                    )

    @staticmethod
    def _event_user_fields(event: dict[str, Any]) -> set[str]:
        """Return an event's field names other than ``id`` and ``_metadata``."""
        auto_field_names = {"id", "_metadata"}
        return {
            name for name in event.get("fields", {}) if name not in auto_field_names
        }

    def _diagnose_subscriber_no_streams(self, ir: dict[str, Any]) -> None:
        """Report SUBSCRIBER_NO_STREAMS for a subscriber with no stream to consume.

        A subscriber whose ``stream`` is empty or unset has nothing to subscribe
        to, so it is never invoked.
        """
        for sub in ir["flows"]["subscribers"].values():
            if not sub.get("stream"):
                self._diagnostics.append(
                    build_diagnostic(
                        DiagnosticCode.SUBSCRIBER_NO_STREAMS,
                        element=sub["fqn"],
                        message=f"Subscriber `{sub['name']}` declares no stream to consume",
                    )
                )

    def _diagnose_process_manager_unclosed(self, ir: dict[str, Any]) -> None:
        """Report PROCESS_MANAGER_UNCLOSED for a process manager with no end handler.

        A process manager with handlers and none marked ``end=True`` has no
        explicit completion. Its instances accumulate and are never retired. A
        process manager with no handlers has no flow to close, so this rule does
        not flag it. It is a different smell, an empty definition.
        """
        for pm in ir["flows"]["process_managers"].values():
            handlers = pm["handlers"]
            if handlers and not any(h.get("end") for h in handlers.values()):
                self._diagnostics.append(
                    build_diagnostic(
                        DiagnosticCode.PROCESS_MANAGER_UNCLOSED,
                        element=pm["fqn"],
                        message=f"Process manager `{pm['name']}` has no handler "
                        f"marked `end=True` to close its instances",
                    )
                )

    def _diagnose_deprecated_elements(self, ir: dict[str, Any]) -> None:
        """Report the deprecated elements and fields so ``protean check`` shows them.

        Deprecated elements and fields become INFO-level DEPRECATED_ELEMENT and
        DEPRECATED_FIELD diagnostics.
        """
        elements = itertools.chain(
            self._cluster_elements(ir),
            ir.get("value_objects", {}).values(),
            self._projection_elements(ir),
            (
                element
                for section in ("domain_services", "process_managers", "subscribers")
                for element in ir["flows"].get(section, {}).values()
            ),
        )
        for element in elements:
            self._check_element_deprecated(element)

    @staticmethod
    def _cluster_elements(ir: dict[str, Any]) -> Iterator[dict[str, Any]]:
        """Yield each cluster's aggregate, then the elements of its sections."""
        sections = (
            "entities",
            "value_objects",
            "commands",
            "events",
            "command_handlers",
            "event_handlers",
            "repositories",
            "database_models",
            "application_services",
        )
        for cluster in ir["clusters"].values():
            yield cluster["aggregate"]
            for section in sections:
                yield from cluster.get(section, {}).values()

    @staticmethod
    def _projection_elements(ir: dict[str, Any]) -> Iterator[dict[str, Any]]:
        """Yield each projection, then its projectors, queries and handlers."""
        for proj_entry in ir["projections"].values():
            yield proj_entry["projection"]
            for section in (
                "database_models",
                "projectors",
                "queries",
                "query_handlers",
            ):
                yield from proj_entry.get(section, {}).values()

    def _check_element_deprecated(self, element: dict[str, Any]) -> None:
        """Report the deprecations on one element and its fields."""
        name = element.get("name", element.get("fqn", "unknown"))
        fqn_val = element.get("fqn", name)

        deprecated = element.get("deprecated")
        if deprecated is not None:
            self._diagnostics.append(
                build_diagnostic(
                    DiagnosticCode.DEPRECATED_ELEMENT,
                    element=fqn_val,
                    message=self._element_deprecation_message(
                        name, deprecated, element.get("superseded_by")
                    ),
                )
            )

        # Fields are checked whether or not the element is deprecated.
        for field_name, field_info in element.get("fields", {}).items():
            self._check_field_deprecated(name, fqn_val, field_name, field_info)

    @staticmethod
    def _element_deprecation_message(
        name: str, deprecated: dict[str, Any], superseded_by: Any
    ) -> str:
        """Return the DEPRECATED_ELEMENT message for one element."""
        since = deprecated.get("since", "?")
        removal = deprecated.get("removal")
        if removal:
            msg = (
                f"`{name}` is deprecated since v{since}, "
                f"scheduled for removal in v{removal}"
            )
        else:
            msg = f"`{name}` is deprecated since v{since}"

        if superseded_by:
            msg += f"; superseded by `{superseded_by}`"
        return msg

    def _check_field_deprecated(
        self, name: str, fqn_val: str, field_name: str, field_info: dict[str, Any]
    ) -> None:
        """Report DEPRECATED_FIELD for one field of an element."""
        field_deprecated = field_info.get("deprecated")
        if field_deprecated is not None:
            f_since = field_deprecated.get("since", "?")
            f_removal = field_deprecated.get("removal")
            if f_removal:
                f_msg = (
                    f"Field `{name}.{field_name}` is deprecated since "
                    f"v{f_since}, scheduled for removal in v{f_removal}"
                )
            else:
                f_msg = f"Field `{name}.{field_name}` is deprecated since v{f_since}"
            self._diagnostics.append(
                build_diagnostic(
                    DiagnosticCode.DEPRECATED_FIELD,
                    element=fqn_val,
                    message=f_msg,
                    field=field_name,
                )
            )

    def _diagnose_aggregate_no_invariants(self, ir: dict[str, Any]) -> None:
        """Report AGGREGATE_NO_INVARIANTS for an aggregate with no invariants.

        An aggregate with no pre or post invariants usually only holds data, as
        in an anemic domain model. Such an aggregate is no true consistency
        boundary. The finding is INFO level and never fails the build. The
        ``options`` block of an aggregate's IR does not hold ``abstract``. The
        rule reads ``abstract`` from the registry, as ``_diagnose_upcaster_gap``
        does.
        """
        registry = self._domain._domain_registry
        for record in registry._elements.get("AGGREGATE", {}).values():
            if record.internal:
                continue
            if getattr(record.cls.meta_, "abstract", False):
                continue
            agg_fqn = fqn(record.cls)
            # ``_build_clusters`` gives every non-internal aggregate a cluster.
            invariants = ir["clusters"][agg_fqn]["aggregate"]["invariants"]
            if not invariants["pre"] and not invariants["post"]:
                self._diagnostics.append(
                    build_diagnostic(
                        DiagnosticCode.AGGREGATE_NO_INVARIANTS,
                        element=agg_fqn,
                        message=f"Aggregate `{record.cls.__name__}` has no pre/post "
                        f"invariants (own or inherited); it enforces no "
                        f"business rules and may be an anemic data holder.",
                    )
                )

    def _diagnose_event_not_past_tense(self, ir: dict[str, Any]) -> None:
        """Report EVENT_NOT_PAST_TENSE for a domain event named as a gerund.

        The check is an info-level naming advisory. A domain event records a
        fact that has already happened, so it reads best in the past tense
        (``OrderPlaced``). A gerund name (``OrderPlacing``) describes an action
        in progress and reads like a command. The framework names fact events
        and auto-generated process-manager events. The rule skips them.
        """
        for cluster in ir["clusters"].values():
            for event in cluster["events"].values():
                if event.get("is_fact_event", False) or event.get(
                    "auto_generated", False
                ):
                    continue
                if event["name"].lower().endswith("ing"):
                    self._diagnostics.append(
                        build_diagnostic(
                            DiagnosticCode.EVENT_NOT_PAST_TENSE,
                            element=event["fqn"],
                            message=f"Event `{event['name']}` is named as a gerund; "
                            f"domain events read best in the past tense",
                        )
                    )

    def _diagnose_command_not_imperative(self, ir: dict[str, Any]) -> None:
        """Report COMMAND_NOT_IMPERATIVE for a command name without an imperative verb.

        The check is an info-level naming advisory. A command expresses an
        intent to act, so it reads best as an imperative verb phrase
        (``PlaceOrder``). A name that does not begin with a known imperative
        verb (``OrderCreation``, ``OrderCommand``) reads like a noun or an
        event. The prefix match ignores case and requires a CamelCase token
        boundary right after the verb. So ``AddressChange`` does not count as
        ``Add``-prefixed the way ``AddItem`` does. The rule accepts the verbs in
        ``[lint].command_verbs`` as well as :data:`IMPERATIVE_VERBS`, under the
        same rules.
        """
        project_verbs = self._domain.config.get("lint", {}).get("command_verbs", [])
        verbs = IMPERATIVE_VERBS | {verb.lower() for verb in project_verbs}
        for cluster in ir["clusters"].values():
            for command in cluster["commands"].values():
                raw_name = command["name"]
                name = raw_name.lower()
                if not any(
                    name.startswith(verb)
                    and (len(raw_name) == len(verb) or raw_name[len(verb)].isupper())
                    for verb in verbs
                ):
                    self._diagnostics.append(
                        build_diagnostic(
                            DiagnosticCode.COMMAND_NOT_IMPERATIVE,
                            element=command["fqn"],
                            message=f"Command `{command['name']}` does not start "
                            f"with an imperative verb; commands read best "
                            f"as verb-first phrases",
                        )
                    )

    def _diagnose_aggregate_not_noun(self, ir: dict[str, Any]) -> None:
        """Report AGGREGATE_NOT_NOUN for an aggregate whose name is not a noun.

        The check is an info-level naming advisory. An aggregate models a thing
        in the domain, so it reads best as a noun (``Order``, ``Customer``). A
        gerund, verb or adjective name (``OrderProcessing``, ``Notify``,
        ``Recursive``) reads like a process or a capability. Agent nouns end in
        ``-er``, ``-or`` or ``-ator`` (``Customer``, ``Auditor``) and are not
        flagged.
        """
        for cluster in ir["clusters"].values():
            aggregate = cluster["aggregate"]
            name = aggregate["name"]
            lowered = name.lower()
            for suffix in NON_NOUN_AGGREGATE_SUFFIXES:
                # A name equal to a suffix fails the length check, so it never
                # matches itself.
                if lowered.endswith(suffix) and len(name) > len(suffix):
                    self._diagnostics.append(
                        build_diagnostic(
                            DiagnosticCode.AGGREGATE_NOT_NOUN,
                            element=aggregate["fqn"],
                            message=f"Aggregate `{name}` is named as a verb, "
                            f"gerund, or adjective; aggregates read best "
                            f"as nouns",
                        )
                    )
                    break

    _VALID_LEVELS = frozenset({"warning", "info"})
    _REQUIRED_KEYS = frozenset({"code", "element", "level", "message"})

    def _run_custom_lint_rules(self, ir: dict[str, Any]) -> None:
        """Run the user-defined lint rules that ``[lint] rules`` names.

        Each entry is a dotted import path to a callable with the signature
        ``(ir: dict) -> list[dict]``. Each field of ``ir`` already carries its
        shared type's keys, so a rule must not call ``resolve_shared_types``.
        Each returned dict must hold the keys ``code``, ``element``, ``level``
        and ``message``. The builder logs and skips an invalid result. The
        builder catches a rule's exceptions, so a rule never crashes ``protean
        check``.
        """
        logger = logging.getLogger(__name__)

        rule_paths: list[str] = self._domain.config.get("lint", {}).get("rules", [])
        if not rule_paths:
            return

        for path in rule_paths:
            results = self._custom_rule_results(path, ir, logger)
            if results is None:
                continue
            for item in results:
                if not self._is_valid_custom_item(path, item, logger):
                    continue
                # The builder gives a custom finding the ``custom`` category by
                # default. The finding then has the same schema shape as a
                # built-in diagnostic. A custom finding may leave out the ``rule``
                # and ``suggestion`` keys. The builder accepts a finding from a
                # rule written before the schema had those keys.
                item.setdefault("category", "custom")
                self._diagnostics.append(item)

    def _custom_rule_results(
        self, path: str, ir: dict[str, Any], logger: logging.Logger
    ) -> list[Any] | None:
        """Import and run one custom lint rule.

        Returns the rule's result list, or ``None`` after logging a warning
        when the rule cannot be imported, raises, or returns a non-list.
        """
        try:
            callable_fn = self._import_callable(path)
        except Exception as exc:  # noqa: BLE001 - importing a rule runs user code
            logger.warning(
                "Custom lint rule %r could not be imported (%r), skipped",
                path,
                exc,
            )
            return None

        try:
            results = callable_fn(ir)
        except Exception as exc:  # noqa: BLE001 - a rule is user code
            logger.warning("Custom lint rule %r raised %r, skipped", path, exc)
            return None

        if not isinstance(results, list):
            logger.warning(
                "Custom lint rule %r returned %s instead of a list, so it was skipped",
                path,
                type(results).__name__,
            )
            return None
        return results

    def _is_valid_custom_item(
        self, path: str, item: Any, logger: logging.Logger
    ) -> bool:
        """Return whether one custom rule result is a well-formed diagnostic.

        Logs a warning for a result that is not.
        """
        if not isinstance(item, dict):
            logger.warning(
                "Custom lint rule %r returned a non-dict item, so it was skipped",
                path,
            )
            return False
        missing = self._REQUIRED_KEYS - set(item)
        if missing:
            logger.warning(
                "Custom lint rule %r returned item missing keys %s, so it was skipped",
                path,
                missing,
            )
            return False
        if item["level"] not in self._VALID_LEVELS:
            logger.warning(
                "Custom lint rule %r returned invalid level %r, so it was skipped",
                path,
                item["level"],
            )
            return False
        return True

    @staticmethod
    def _import_callable(dotted_path: str) -> Any:
        """Import a callable from a dotted path like ``'my_app.lint.check_names'``."""
        module_path, _, attr_name = dotted_path.rpartition(".")
        if not module_path:
            raise ImportError(f"Invalid dotted path: {dotted_path!r}")
        module = importlib.import_module(module_path)
        return getattr(module, attr_name)

    @staticmethod
    def _compute_checksum(ir: dict[str, Any]) -> str:
        """Return the SHA-256 of the canonical JSON IR, minus volatile and version keys.

        The checksum leaves out :data:`protean.ir.constants.VOLATILE_IR_KEYS`, so
        it reflects domain content only and agrees with ``ir diff``.

        It also strips ``teaching_skills`` from each diagnostic before hashing.
        That key names the skills that teach the diagnostic's code. Those skills
        ship in the optional developer-experience (DX) skill pack. Protean adds
        the key only when the pack is installed. A CI runner without the pack
        builds an IR with no ``teaching_skills``. Protean versions before the key
        also built an IR without it. If the hash covered the key, the staleness
        check would report STALE for the same domain in both cases. The checksum
        leaves the key out to prevent those two STALE reports.
        ``ir diff`` also ignores ``teaching_skills``. It matches diagnostics by
        ``(code, element)`` and does not compare their inner fields.
        """
        ir_copy = {k: v for k, v in ir.items() if k not in VOLATILE_IR_KEYS}
        diagnostics = ir_copy.get("diagnostics")
        if isinstance(diagnostics, list):
            ir_copy["diagnostics"] = [
                {k: v for k, v in diag.items() if k != "teaching_skills"}
                if isinstance(diag, dict)
                else diag
                for diag in diagnostics
            ]
        canonical = json.dumps(ir_copy, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return f"sha256:{digest}"
