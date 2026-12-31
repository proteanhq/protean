"""Factories for the ``List`` and ``Dict`` fields, each returning a ``FieldSpec``."""

import types as _types
import typing
from typing import TYPE_CHECKING, Any, cast

from protean.exceptions import ValidationError
from protean.fields.spec import FieldSpec


def List(  # pyright: ignore[reportRedeclaration]
    content_type: Any = None, **kwargs: Any
) -> FieldSpec:
    """Declare a list field.

    The field defaults to an empty list unless it is required or has a default.

    Args:
        content_type: The item type. ``List(String(max_length=30))`` gives
            ``list[str]``, ``List(int)`` gives ``list[int]``, and ``List()`` gives
            an untyped ``list``. A factory such as ``Integer`` works in place of
            ``Integer()``.
        **kwargs: Field options, as listed on ``FieldSpec``.

    Raises:
        ValidationError: ``content_type`` is an ``Auto`` field.
    """
    # A typing form such as ``Literal[1]`` or ``list[int]`` is callable too, and
    # calling it raises or gives a value in place of a type.
    if (
        callable(content_type)
        and typing.get_origin(content_type) is None
        and not isinstance(content_type, (type, FieldSpec))
    ):
        content_type = content_type()

    if isinstance(content_type, FieldSpec) and content_type.field_kind == "auto":
        raise ValidationError({"content_type": ["Content type not supported"]})

    inner_type = _list_element_type(content_type)

    python_type = list[inner_type]  # type: ignore[valid-type]

    if "default" not in kwargs and not kwargs.get("required", False):
        kwargs["default"] = list

    return FieldSpec(python_type, content_type=content_type, **kwargs)


def _list_element_type(content_type: Any) -> Any:
    """Return the element type ``List`` declares for ``content_type``."""
    if isinstance(content_type, FieldSpec):
        # The resolved type keeps a ``choices`` Literal. A list item needs no
        # Optional wrapper, so it is stripped.
        resolved = content_type.resolve_type()
        origin = typing.get_origin(resolved)
        if origin is _types.UnionType or origin is typing.Union:
            args = [a for a in typing.get_args(resolved) if a is not type(None)]
            return args[0] if args else content_type.python_type
        return resolved
    if content_type is not None:
        return content_type
    return Any


def Dict(  # pyright: ignore[reportRedeclaration]
    value_type: Any = None, **kwargs: Any
) -> FieldSpec:
    """Declare a dict or JSON field.

    The field defaults to an empty dict unless it is required or has a default.

    Args:
        value_type: Only ``None`` is accepted. It gives an untyped
            ``dict | list`` that holds JSON content: ``None``, ``bool``, ``int``,
            finite ``float``, ``str``, and lists and ``str``-keyed dicts of these
            at any depth, each of exactly that type. Other content raises
            ``ValidationError`` keyed on the field.
        **kwargs: Field options, as listed on ``FieldSpec``.

    Raises:
        ValidationError: ``value_type`` is not ``None``.
    """
    if value_type is not None:
        message = (
            "Dict() takes no value_type. To map a string to a value object, "
            "annotate the field, such as `dict[str, Address]`"
        )
        raise ValidationError({"value_type": [message]})

    if "default" not in kwargs and not kwargs.get("required", False):
        kwargs["default"] = dict

    # FieldSpec accepts the ``dict | list`` union at runtime, because it guards
    # every use of ``python_type`` with ``isinstance(..., type)``. Its signature
    # still declares ``python_type: type``, so the cast stays until the signature
    # takes ``type | UnionType``.
    return FieldSpec(cast(type, dict | list), **kwargs)


# Type checkers see each factory return the field's Python type, as in ``simple.py``.
if TYPE_CHECKING:

    def List(  # type: ignore[misc]
        content_type: Any = None, **kwargs: Any
    ) -> list[Any]:
        """Declare a list field."""
        ...

    def Dict(  # type: ignore[misc]
        value_type: Any = None, **kwargs: Any
    ) -> dict[str, Any]:
        """Declare a dict or JSON field."""
        ...
