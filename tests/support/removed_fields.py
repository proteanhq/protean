"""Stand-ins for the names that ``protean.fields`` no longer exports.

``protean upgrade`` leaves some old declarations as they were, so a rewritten module can
still import an old name. A test that runs such a module binds these stand-ins first.

``python removed_fields.py <script> <args>`` binds them in a fresh process, and then
runs the script.
"""

import datetime
import decimal
import runpy
import sys
import typing
from collections.abc import Callable
from enum import Enum
from pathlib import Path
from types import UnionType
from typing import Any

import pytest

import protean.fields
from protean.exceptions import IncorrectUsageError
from protean.fields import FieldSpec
from protean.fields.association import _HasMany, _HasOne, _Reference
from protean.fields.base import _Field, _FieldBase


def String(
    max_length: int | None = 255,
    min_length: int | None = None,
    sanitize: bool | None = None,
    **kwargs: Any,
) -> FieldSpec:
    return FieldSpec(
        str, max_length=max_length, min_length=min_length, sanitize=sanitize, **kwargs
    )


def Text(sanitize: bool | None = None, **kwargs: Any) -> FieldSpec:
    return FieldSpec(str, field_kind="text", sanitize=sanitize, **kwargs)


def Integer(min_value: Any = None, max_value: Any = None, **kwargs: Any) -> FieldSpec:
    return FieldSpec(int, min_value=min_value, max_value=max_value, **kwargs)


def Float(min_value: Any = None, max_value: Any = None, **kwargs: Any) -> FieldSpec:
    return FieldSpec(float, min_value=min_value, max_value=max_value, **kwargs)


def Decimal(
    min_value: Any = None,
    max_value: Any = None,
    precision: int | None = None,
    scale: int | None = None,
    **kwargs: Any,
) -> FieldSpec:
    return FieldSpec(
        decimal.Decimal,
        min_value=min_value,
        max_value=max_value,
        precision=precision,
        scale=scale,
        **kwargs,
    )


def Boolean(**kwargs: Any) -> FieldSpec:
    return FieldSpec(bool, **kwargs)


def Date(**kwargs: Any) -> FieldSpec:
    return FieldSpec(datetime.date, **kwargs)


def DateTime(**kwargs: Any) -> FieldSpec:
    return FieldSpec(datetime.datetime, **kwargs)


def Identifier(identifier: bool = False, **kwargs: Any) -> FieldSpec:
    return FieldSpec(str, field_kind="identifier", identifier=identifier, **kwargs)


def Auto(
    *,
    identifier: bool = False,
    identity_strategy: str | None = None,
    identity_function: str | Callable[..., Any] | None = None,
    identity_type: str | None = None,
    **kwargs: Any,
) -> FieldSpec:
    if "increment" in kwargs:
        raise IncorrectUsageError("`Auto()` does not accept `increment`.")
    kwargs["required"] = False
    spec = FieldSpec(str, field_kind="auto", identifier=identifier, **kwargs)
    spec._identity_strategy = identity_strategy
    spec._identity_function = identity_function
    spec._identity_type = identity_type
    return spec


def Status(enum_cls: type, *, transitions: Any = None, **kwargs: Any) -> FieldSpec:
    if isinstance(kwargs.get("default"), Enum):
        kwargs["default"] = kwargs["default"].value
    return FieldSpec(
        str, field_kind="status", choices=enum_cls, transitions=transitions, **kwargs
    )


def List(content_type: Any = None, **kwargs: Any) -> FieldSpec:
    if (
        callable(content_type)
        and typing.get_origin(content_type) is None
        and not isinstance(content_type, (type, FieldSpec))
    ):
        content_type = content_type()
    if not kwargs.get("required", False):
        kwargs.setdefault("default", list)
    item_type = _item_type(content_type)
    return FieldSpec(list[item_type], content_type=content_type, **kwargs)  # type: ignore[valid-type]


def _item_type(content_type: Any) -> Any:
    if content_type is None:
        return Any
    if not isinstance(content_type, FieldSpec):
        return content_type
    resolved = content_type.resolve_type()
    if typing.get_origin(resolved) in (UnionType, typing.Union):
        return next(arg for arg in typing.get_args(resolved) if arg is not type(None))
    return resolved


def Dict(**kwargs: Any) -> FieldSpec:
    if not kwargs.get("required", False):
        kwargs.setdefault("default", dict)
    return FieldSpec(typing.cast(type, dict | list), **kwargs)


STAND_INS = {
    **{
        function.__name__: function
        for function in (
            *(String, Text, Integer, Float, Decimal, Boolean, Date, DateTime),
            *(Identifier, Auto, Status, List, Dict),
        )
    },
    "HasMany": _HasMany,
    "HasOne": _HasOne,
    "Reference": _Reference,
    "Field": _Field,
    "FieldBase": _FieldBase,
}


def bind(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bind every stand-in on ``protean.fields`` until the patch is undone."""
    for name, value in STAND_INS.items():
        monkeypatch.setattr(protean.fields, name, value, raising=False)


if __name__ == "__main__":
    del sys.argv[0]
    # Python puts the folder of the script it starts first on the path.
    sys.path[0] = str(Path(sys.argv[0]).parent)
    bind(pytest.MonkeyPatch())
    runpy.run_path(sys.argv[0], run_name="__main__")
