"""The ``ValueObjectList`` descriptor field."""

import datetime
from collections.abc import Callable
from typing import Any, ClassVar, cast, override

from protean.exceptions import ValidationError
from protean.fields import Field

# Re-exported so that ``from protean.fields.basic import String`` keeps working.
from protean.fields.containers import Dict, List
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
    """A list of primitive values.

    Args:
        content_type: The primitive item type.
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
        content_type: type = str,
        pickled: bool = False,
        **kwargs: Any,
    ) -> None:
        if content_type not in _SUPPORTED_CONTENT_TYPES:
            raise ValidationError({"content_type": ["Content type not supported"]})
        self.content_type = content_type
        self.pickled = pickled

        super().__init__(**kwargs)

    @override
    def _cast_to_type(self, value: Any) -> Any:
        """Return ``value`` with each item converted to ``content_type``.

        Raises:
            ValidationError: ``value`` is not a list, or an item cannot be
                converted.
        """
        if not isinstance(value, list):
            self.fail("invalid", value=value)

        # ``date`` and any other constructor that needs more than one argument raise
        # ``TypeError`` here, so ``TypeError`` counts as invalid content.
        cast_fn = cast(Callable[[Any], Any], self.content_type)
        try:
            return [cast_fn(item) for item in value]
        except (ValueError, TypeError):
            self.fail("invalid_content", value=value)

    @override
    def as_dict(self, value: Any) -> Any:
        """Return the list in a JSON-compatible form.

        A date or datetime item becomes a string. An empty date or datetime item
        becomes ``None``. An unset field gives ``None``.
        """
        if value is None:
            return None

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
