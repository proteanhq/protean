"""Field factories, field classes and validators for domain elements."""

from . import validators
from .association import HasMany, HasOne, Reference
from .base import Field, FieldBase
from .basic import ValueObjectList
from .computed import computed
from .containers import Dict, List
from .resolved import ResolvedField
from .simple import (
    Auto,
    Boolean,
    Date,
    DateTime,
    Decimal,
    Float,
    Identifier,
    Integer,
    Status,
    String,
    Text,
    auto,
)
from .spec import FieldSpec, field, timestamp

__all__ = [
    "Auto",
    "Boolean",
    "Date",
    "DateTime",
    "Decimal",
    "Dict",
    # ``Field`` is the descriptor base of ``Reference`` and ``ValueObjectList``,
    # and the base class for a custom field.
    "Field",
    "FieldBase",
    "FieldSpec",
    "Float",
    "HasMany",
    "HasOne",
    "Identifier",
    "Integer",
    "List",
    "Reference",
    "ResolvedField",
    "Status",
    "String",
    "Text",
    "ValueObjectList",
    "auto",
    "computed",
    "field",
    "timestamp",
    "validators",
]
