"""Factories for the ``List`` and ``Dict`` fields, each returning a ``FieldSpec``."""

import types as _types
import typing
from typing import TYPE_CHECKING, Any, cast

from protean.exceptions import ValidationError
from protean.fields.embedded import ValueObject as VODescriptor
from protean.fields.spec import FieldSpec


def List(  # pyright: ignore[reportRedeclaration]
    content_type: Any = None, **kwargs: Any
) -> FieldSpec:
    """Declare a list field.

    The field defaults to an empty list unless it is required or has a default.

    Args:
        content_type: The item type. ``List(String(max_length=30))`` gives
            ``list[str]``, ``List(content_type=ValueObject(Addr))`` gives
            ``list[dict]``, ``List(int)`` gives ``list[int]``, and ``List()`` gives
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
        and not isinstance(content_type, (type, FieldSpec, VODescriptor))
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
    if isinstance(content_type, VODescriptor):
        # The value object class itself lets Pydantic accept its instances.
        return content_type.value_object_cls
    if content_type is not None:
        return content_type
    return Any


def Dict(  # pyright: ignore[reportRedeclaration]
    value_type: Any = None, **kwargs: Any
) -> FieldSpec:
    """Declare a dict or JSON field.

    The field defaults to an empty dict unless it is required or has a default.

    Args:
        value_type: ``None`` gives an untyped ``dict | list`` that holds JSON
            content: ``None``, ``bool``, ``int``, finite ``float``, ``str``, and
            lists and ``str``-keyed dicts of these at any depth, each of exactly
            that type. Other content raises ``ValidationError`` keyed on the
            field. A ``ValueObject`` descriptor, as in
            ``Dict(value_type=ValueObject(Addr))``, gives ``dict[str, Addr]``: a
            map from a string key to a value object. The field refuses a dict
            in place of a value object.
        **kwargs: Field options, as listed on ``FieldSpec``.

    Raises:
        ValidationError: ``value_type`` is neither ``None`` nor a ``ValueObject``
            descriptor.
    """
    if "default" not in kwargs and not kwargs.get("required", False):
        kwargs["default"] = dict

    # FieldSpec accepts the ``dict | list`` union at runtime, because it guards
    # every use of ``python_type`` with ``isinstance(..., type)``. Its signature
    # still declares ``python_type: type``, so the cast stays until the signature
    # takes ``type | UnionType``.
    if value_type is None:
        return FieldSpec(cast(type, dict | list), **kwargs)

    if not isinstance(value_type, VODescriptor):
        raise ValidationError(
            {
                "value_type": [
                    "value_type must be a ValueObject; use Dict() for untyped values"
                ]
            }
        )

    # With the value object class, or its forward-reference string, Pydantic
    # accepts the value object's instances.
    python_type = dict[str, value_type.value_object_cls]

    return FieldSpec(python_type, content_type=value_type, **kwargs)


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
