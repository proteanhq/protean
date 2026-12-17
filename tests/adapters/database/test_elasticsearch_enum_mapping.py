"""An Enum field maps by its value type, and a ``uuid.UUID`` field maps to ``keyword``.

These tests build mappings in memory and need no Elasticsearch server.
"""

import enum
import uuid

from protean import Aggregate, ValueObject
from protean.adapters.database.elasticsearch import _es_field_mapping_for
from protean.fields import ValueObject as ValueObjectField
from protean.fields import field
from protean.utils.reflection import attributes


class Color(enum.Enum):
    RED = "red"


class Size(enum.Enum):
    SMALL = 1


class Grade(enum.IntEnum):
    LOW = 1


class Tone(enum.StrEnum):
    WARM = "warm"


class Tag(ValueObject):
    size: Size | None = None


class Swatch(Aggregate):
    color: Color | None = None
    size: Size | None = None
    grade: Grade | None = None
    tone: Tone | None = None
    ref: uuid.UUID | None = None
    sizes: list[Size] = field(default_factory=list)
    tag = ValueObjectField(Tag)


def mapping_of(attribute):
    return _es_field_mapping_for(attributes(Swatch)[attribute]).to_dict()


def test_an_enum_with_int_values_maps_to_integer():
    assert mapping_of("size") == {"type": "integer"}
    assert mapping_of("grade") == {"type": "integer"}


def test_an_enum_with_str_values_maps_to_keyword():
    # A ``str`` field with no ``max_length`` maps to ``text`` with a wildcard
    # sub-field. An Enum with ``str`` values has no ``max_length`` either.
    assert mapping_of("color") == {"type": "keyword"}
    assert mapping_of("tone") == {"type": "keyword"}


def test_a_uuid_maps_to_keyword():
    assert mapping_of("ref") == {"type": "keyword"}


def test_a_shadow_field_maps_as_its_field():
    assert mapping_of("tag_size") == {"type": "integer"}


def test_a_list_of_members_keeps_the_dynamic_mapping():
    assert _es_field_mapping_for(attributes(Swatch)["sizes"]) is None
