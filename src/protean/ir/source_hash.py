"""Name, hash and describe the callables the IR records.

The IR records each invariant and each field validator with a hash of its
source code, so ``protean ir diff`` shows an edit to its body. The hash is the
SHA-256 of ``ast.unparse`` output with docstrings removed, so a change to
comments, whitespace, quote style or a docstring keeps it.
"""

from __future__ import annotations

import ast
import datetime as _dt
import decimal
import functools
import hashlib
import inspect
import linecache
import math
import re
import sys
import types
import uuid
from enum import Enum
from typing import Any, cast

from protean.core.value_object import BaseValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields.resolved import enum_value_type, json_form
from protean.utils import _callable_qualname

_SCALAR_ARG_TYPES = (
    str,
    int,
    float,
    decimal.Decimal,
    _dt.date,
    _dt.time,
    _dt.timedelta,
    bytes,
    uuid.UUID,
    Enum,
    BaseValueObject,
)

_STANDARD_LIBRARY = sys.stdlib_module_names | {"builtins"}

# The letter of each flag in an inline ``(?aiLmsux)`` group.
_INLINE_FLAGS = (
    (re.ASCII, "a"),
    (re.IGNORECASE, "i"),
    (re.LOCALE, "L"),
    (re.MULTILINE, "m"),
    (re.DOTALL, "s"),
    (re.UNICODE, "u"),
    (re.VERBOSE, "x"),
)


def source_hash(fn: Any) -> str | None:
    """Return ``"sha256:<hex>"`` of the source of ``fn``, or ``None`` when Python cannot return or parse it.

    A ``functools.partial`` hashes the function it wraps. A lambda hashes its
    own expression. A callable object without its own ``__qualname__`` hashes
    the source of its class and of each base class outside the standard
    library, so an edit to an inherited ``__call__`` changes the hash.
    """
    while isinstance(fn, functools.partial):
        fn = fn.func
    text: str | None
    try:
        if not isinstance(getattr(fn, "__qualname__", None), str):
            text = _class_source(type(fn))
        else:
            fn = inspect.unwrap(fn)
            if isinstance(fn, types.FunctionType) and fn.__name__ == "<lambda>":
                text = _lambda_source(fn)
            else:
                text = _source_without_docstrings(fn)
    # ``ValueError`` comes from a ``__wrapped__`` loop, and ``RecursionError``
    # from ``ast`` on a deeply nested expression.
    except (OSError, TypeError, SyntaxError, ValueError, RecursionError):
        return None
    if text is None:
        return None
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _class_source(cls: type) -> str | None:
    texts = [
        _source_without_docstrings(base)
        for base in cls.__mro__
        if base.__module__.partition(".")[0] not in _STANDARD_LIBRARY
    ]
    return "\n".join(texts) if texts else None


def _source_without_docstrings(obj: Any) -> str:
    source = inspect.getsource(obj)
    if source[:1].isspace():
        # A method or a nested class keeps its indentation. Parsing it as the
        # body of an ``if`` block works where ``textwrap.dedent`` fails: a
        # line at column 0 inside a string stops dedent from removing anything.
        block = cast(ast.If, ast.parse("if True:\n" + source).body[0])
        tree = ast.Module(body=block.body, type_ignores=[])
    else:
        tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(
            node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
        ):
            _drop_docstring(node)
    return ast.unparse(tree)


def _drop_docstring(
    node: ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
) -> None:
    body = node.body
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        # A body that held only the docstring keeps a ``pass``, so the
        # unparsed text stays valid Python.
        node.body = body[1:] or [ast.Pass()]


def _lambda_source(fn: Any) -> str | None:
    """Return the unparsed text of the lambda expression that made ``fn``.

    ``inspect.getsource`` returns the whole statement that holds the lambda,
    other ``field()`` arguments included, and inside a multi-line call it
    returns a fragment that does not parse. The lambda is found in the parsed
    module instead.
    """
    code = fn.__code__
    filename = inspect.getsourcefile(fn)
    if filename is None:
        return None
    lines = linecache.getlines(filename, fn.__globals__)
    if not lines:
        return None
    position = _first_body_position(code)
    if position is None:
        return None
    node = _innermost_lambda(ast.parse("".join(lines)), position)
    return None if node is None else ast.unparse(node)


def _first_body_position(code: Any) -> tuple[int, int] | None:
    # The first entries sit at ``(co_firstlineno, 0)``, before the body runs.
    # Line and column are both counted as ``ast`` counts them, the column in
    # UTF-8 bytes.
    for line, _end_line, column, _end_column in code.co_positions():
        if line is None or column is None:
            continue
        if (line, column) != (code.co_firstlineno, 0):
            return line, column
    return None


def _innermost_lambda(tree: ast.Module, position: tuple[int, int]) -> ast.Lambda | None:
    # The match is on the body span: the first position of a lambda whose body
    # starts with another lambda falls inside the inner lambda.
    found: ast.Lambda | None = None
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Lambda)
            and _spans(node.body, position)
            and (found is None or _spans(found.body, (node.lineno, node.col_offset)))
        ):
            found = node
    return found


def _spans(node: ast.expr, position: tuple[int, int]) -> bool:
    start = (node.lineno, node.col_offset)
    end = (node.end_lineno or node.lineno, node.end_col_offset or 0)
    return start <= position < end


def validator_entry(validator: Any, owner: str) -> dict[str, Any]:
    """Return the IR entry of one field validator: its ``name``, its ``hash`` and its ``args``.

    ``owner`` names the field in an error message. The entry leaves out
    ``hash`` when Python cannot return the source, and ``args`` when the
    validator binds no named argument.

    Raises:
        IncorrectUsageError: An argument the validator was built with is a
            value outside the types a field annotation accepts, a validator
            object keeps a constructor argument under another attribute name
            or takes ``*args``, or a partial binds arguments that the wrapped
            function's signature cannot name.
    """
    entry: dict[str, Any] = {"name": _callable_qualname(validator)}
    digest = source_hash(validator)
    if digest is not None:
        entry["hash"] = digest
    args = validator_args(validator, owner)
    if args:
        entry["args"] = args
    return entry


def validator_args(validator: Any, owner: str) -> dict[str, Any]:
    """Return the arguments ``validator`` was built with, in their JSON form, by parameter name.

    A ``functools.partial`` gives the arguments it binds. A validator object
    gives the attribute named like each parameter of its class's ``__init__``,
    with a ``**kwargs`` parameter skipped. A function gives none.

    Raises:
        IncorrectUsageError: As ``validator_entry`` raises.
    """
    if isinstance(validator, functools.partial):
        return _partial_args(validator, owner)
    if isinstance(getattr(validator, "__qualname__", None), str):
        return {}
    return _object_args(validator, owner)


def _partial_args(validator: functools.partial[Any], owner: str) -> dict[str, Any]:
    name = _callable_qualname(validator)
    try:
        bound = inspect.signature(validator.func).bind_partial(
            *validator.args, **validator.keywords
        )
    except (TypeError, ValueError) as exc:
        raise IncorrectUsageError(
            f"Validator `{name}` of {owner} binds arguments the IR cannot name: {exc}."
        ) from exc
    parameters = inspect.signature(validator.func).parameters
    args: dict[str, Any] = {}
    for param_name, value in bound.arguments.items():
        kind = parameters[param_name].kind
        if kind is inspect.Parameter.VAR_POSITIONAL:
            raise _unnamed_parameter(name, param_name, owner)
        if kind is inspect.Parameter.VAR_KEYWORD:
            for key, item in value.items():
                args[key] = _arg_json(item, name, key, owner)
        else:
            args[param_name] = _arg_json(value, name, param_name, owner)
    return args


def _object_args(validator: Any, owner: str) -> dict[str, Any]:
    cls = type(validator)
    if cls.__init__ is object.__init__:
        return {}
    name = _callable_qualname(validator)
    # ``inspect.signature`` of a class can describe its ``__new__`` or its
    # metaclass's ``__call__``. The class still answers for an ``__init__``
    # written in C, and for a class that declares ``__signature__``, as a
    # Pydantic model does.
    declares = hasattr(cls, "__signature__")
    built_in = isinstance(cls.__init__, types.WrapperDescriptorType)
    constructor = cls if declares or built_in else validator.__init__
    try:
        parameters = inspect.signature(constructor).parameters
    except (TypeError, ValueError):
        return {}
    args: dict[str, Any] = {}
    for param_name, param in parameters.items():
        if param.kind is inspect.Parameter.VAR_KEYWORD:
            continue
        if param.kind is inspect.Parameter.VAR_POSITIONAL:
            raise _unnamed_parameter(name, param_name, owner)
        if not hasattr(validator, param_name):
            raise IncorrectUsageError(
                f"Validator `{name}` of {owner} takes `{param_name}` and keeps "
                f"no attribute of that name, so the IR cannot record it. Store "
                f"`{param_name}` as `self.{param_name}`."
            )
        args[param_name] = _arg_json(
            getattr(validator, param_name), name, param_name, owner
        )
    return args


def _unnamed_parameter(name: str, param_name: str, owner: str) -> IncorrectUsageError:
    return IncorrectUsageError(
        f"Validator `{name}` of {owner} takes `*{param_name}`, whose values have "
        f"no names, so the IR cannot record them. Give each argument a name."
    )


def _arg_json(value: Any, name: str, param_name: str, owner: str) -> Any:
    if isinstance(value, re.Pattern):
        value = _pattern_text(value)
    if not _is_legal_arg(value):
        raise IncorrectUsageError(
            f"Validator `{name}` of {owner} holds `{param_name}` = {value!r}, "
            f"a {type(value).__name__} with no JSON form, so the IR cannot "
            f"record it. Use a value of a type a field annotation accepts."
        )
    return json_form(value)


def _pattern_text(pattern: re.Pattern[Any]) -> Any:
    # Flags passed to ``re.compile`` go into an inline group, so two patterns
    # that match different values record different text.
    extra = pattern.flags & ~re.compile(pattern.pattern).flags
    letters = "".join(letter for flag, letter in _INLINE_FLAGS if extra & flag)
    if not letters:
        return pattern.pattern
    prefix = f"(?{letters})"
    return (prefix.encode() if isinstance(pattern.pattern, bytes) else prefix) + (
        pattern.pattern
    )


def _is_legal_arg(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, Enum):
        # ``json_form`` writes a member as its raw value, so only the all-str
        # or all-int Enum classes a field annotation accepts have a JSON form.
        return enum_value_type(type(value)) is not None
    if isinstance(value, float) and not math.isfinite(value):
        return False
    if isinstance(value, decimal.Decimal) and not value.is_finite():
        return False
    if isinstance(value, _SCALAR_ARG_TYPES):
        return True
    if isinstance(value, list | set):
        return all(_is_legal_arg(item) for item in value)
    if isinstance(value, dict):
        return all(
            isinstance(key, str) and _is_legal_arg(item) for key, item in value.items()
        )
    return False
