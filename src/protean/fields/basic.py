"""The ``ValueObjectList`` descriptor field."""

import datetime
from collections.abc import Callable
from typing import Any, ClassVar, cast, override

from protean.exceptions import ValidationError
from protean.fields import Field

# Re-exported so that ``from protean.fields.basic import String`` keeps working.
from protean.fields.base import dict_refusal_message
from protean.fields.containers import Dict, List
from protean.fields.embedded import ValueObject
from protean.fields.simple import (
    Auto,
    Boolean,
    Date,
    DateTime,
    Float,
    Identifier,
    Integer,
    String,
    Text,
)

_SUPPORTED_CONTENT_TYPES = (
    bool,
    datetime.date,
    datetime.datetime,
    float,
    int,
    str,
    dict,
)


class ValueObjectList(Field):
    """A list of primitive values or of value objects.

    Args:
        content_type: A primitive item type, or a ``ValueObject`` descriptor for a
            list of value objects.
        pickled: Whether the list is pickled when stored.
        **kwargs: Options passed on to ``Field``.

    Raises:
        ValidationError: ``content_type`` is not a supported type.
    """

    default_error_messages: ClassVar[dict[str, str]] = {
        "invalid": '"{value}" value must be of list type.',
        "invalid_content": "Invalid value {value}",
    }

    def __init__(
        self,
        content_type: type | ValueObject = str,
        pickled: bool = False,
        **kwargs: Any,
    ) -> None:
        if content_type not in _SUPPORTED_CONTENT_TYPES and not isinstance(
            content_type, ValueObject
        ):
            raise ValidationError({"content_type": ["Content type not supported"]})
        self.content_type = content_type
        self.pickled = pickled

        super().__init__(**kwargs)

    @override
    def _cast_to_type(self, value: Any) -> Any:
        """Return ``value`` with each item converted to ``content_type``.

        Raises:
            ValidationError: ``value`` is not a list, an item cannot be converted,
                or an item is a dict where a value object is expected.
        """
        if not isinstance(value, list):
            self.fail("invalid", value=value)

        if isinstance(self.content_type, ValueObject):
            self._refuse_dict_items(self.content_type, value)
            try:
                new_value = [self.content_type._load(item) for item in value]
            except ValidationError:
                self.fail("invalid_content", value=value)
            return new_value

        # ``date`` and any other constructor that needs more than one argument raise
        # ``TypeError`` here, so ``TypeError`` counts as invalid content.
        cast_fn = cast(Callable[[Any], Any], self.content_type)
        new_value = []
        try:
            for item in value:
                new_value.append(cast_fn(item))
        except (ValueError, TypeError):
            self.fail("invalid_content", value=value)
        return new_value

    def _refuse_dict_items(self, content_type: ValueObject, items: list[Any]) -> None:
        value_object_cls = content_type.value_object_cls
        # ``_resolve_to_cls`` has replaced a forward-reference string by now.
        assert not isinstance(value_object_cls, str)
        for item in items:
            if isinstance(item, dict):
                message = dict_refusal_message(value_object_cls, item)
                raise ValidationError({self.field_name or "_entity": [message]})

    @override
    def as_dict(self, value: Any) -> Any:
        """Return the list in a JSON-compatible form.

        A value object item becomes a dict. A date or datetime item becomes a string.
        An empty date or datetime item becomes ``None``. An unset field gives
        ``None``.
        """
        if value is None:
            return None

        if isinstance(self.content_type, ValueObject):
            return [self.content_type.as_dict(item) for item in value]

        if self.content_type in (datetime.date, datetime.datetime):
            return [str(item) if item else None for item in value]

        return list(value)


__all__ = [
    "Auto",
    "Boolean",
    "Date",
    "DateTime",
    "Dict",
    "Float",
    "Identifier",
    "Integer",
    "List",
    "String",
    "Text",
    "ValueObjectList",
]
