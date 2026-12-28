"""Field factories, field classes and validators for domain elements."""

from . import validators
from .association import HasMany, HasOne, Reference
from .base import Field, FieldBase
from .basic import ValueObjectList
from .computed import computed
from .containers import Dict, List
from .embedded import ValueObject, ValueObjectFromEntity
from .resolved import ResolvedField
from .simple import (
    Auto,
    Boolean,
    Custom,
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
    "Custom",
    "Date",
    "DateTime",
    "Decimal",
    "Dict",
    # ``Field`` is the descriptor base of ``Reference`` and the value object
    # fields, and the base class for a custom field.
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
    "ValueObject",
    "ValueObjectFromEntity",
    "ValueObjectList",
    "auto",
    "computed",
    "field",
    "timestamp",
    "validators",
]
