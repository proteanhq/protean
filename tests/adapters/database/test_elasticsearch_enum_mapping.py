"""An Enum or ``choices`` field maps by its value type, and a ``uuid.UUID`` field maps to ``keyword``.

These tests build mappings in memory and need no Elasticsearch server.
"""

import datetime
import decimal
import enum
import typing
import uuid

import pytest
from pydantic.fields import FieldInfo

from protean import Aggregate, ValueObject
from protean.adapters.database.elasticsearch import _es_field_mapping_for
from protean.fields import (
    Boolean,
    Date,
    DateTime,
    FieldSpec,
    Float,
    Integer,
    String,
    field,
)
from protean.fields import Decimal as ProteanDecimal
from protean.fields import Status as StatusField
from protean.fields import ValueObject as ValueObjectField
from protean.fields.resolved import ResolvedField
from protean.utils.reflection import attributes


class Color(enum.Enum):
    RED = "red"


class Size(enum.Enum):
    SMALL = 1


class Grade(enum.IntEnum):
    LOW = 1
    HIGH = 2


class Tone(enum.StrEnum):
    WARM = "warm"


class SizeTwo(enum.Enum):
    SMALL = 2
    LARGE = 10


class Status(enum.Enum):
    DRAFT = "draft"
    PUBLISHED = "published"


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


class Item(Aggregate):
    plain_enum: SizeTwo | None = None
    enum_choices: Integer(choices=SizeTwo)
    int_choices: Integer(choices=[2, 10])
    open_status: str | None = field(choices=["x", "y"])


class Graded(Aggregate):
    status: String(max_length=20, choices=["draft", "published"])
    required_status: String(
        max_length=20, choices=["draft", "published"], required=True
    )
    enum_status: String(max_length=20, choices=Status)
    level: Integer(choices=[1, 2, 3])
    required_level: Integer(choices=[1, 2, 3], required=True)
    ratio: Float(choices=[1.5, 2.5])
    flag: Boolean(choices=[True, False])
    price: ProteanDecimal(
        choices=[decimal.Decimal("1.50"), decimal.Decimal("2.50")],
        precision=5,
        scale=2,
    )
    day: Date(choices=[datetime.date(2026, 1, 1), datetime.date(2026, 2, 1)])
    moment: DateTime(
        choices=[datetime.datetime(2026, 1, 1, 9), datetime.datetime(2026, 1, 1, 17)]
    )
    grade: Integer(choices=Grade)
    stage: StatusField(Grade)
    named_stage: StatusField(Status, max_length=10)
    opens = FieldSpec(datetime.time, choices=[datetime.time(9), datetime.time(17)])
    wait = FieldSpec(
        datetime.timedelta,
        choices=[datetime.timedelta(minutes=5), datetime.timedelta(minutes=10)],
    )


class TestChoicesMapping:
    @pytest.mark.parametrize("attribute", ["plain_enum", "enum_choices", "int_choices"])
    def test_an_int_enum_and_int_choices_map_to_integer(self, attribute):
        mapping = _es_field_mapping_for(attributes(Item)[attribute]).to_dict()
        assert mapping == {"type": "integer"}

    @pytest.mark.parametrize(
        "attribute, expected",
        [
            ("level", "integer"),
            ("required_level", "integer"),
            ("grade", "integer"),
            ("stage", "integer"),
            ("ratio", "float"),
            ("flag", "boolean"),
            ("day", "date"),
            ("moment", "date"),
            ("wait", "long"),
            ("opens", "keyword"),
            ("price", "keyword"),
            ("status", "keyword"),
            ("required_status", "keyword"),
            ("enum_status", "keyword"),
            ("named_stage", "keyword"),
        ],
    )
    def test_a_choices_field_maps_by_its_value_type(self, attribute, expected):
        mapping = _es_field_mapping_for(attributes(Graded)[attribute]).to_dict()
        assert mapping == {"type": expected}

    def test_str_choices_without_max_length_map_to_keyword_alone(self):
        mapping = _es_field_mapping_for(attributes(Item)["open_status"]).to_dict()
        assert mapping == {"type": "keyword"}

    def test_choices_of_mixed_types_map_to_keyword(self):
        # Class creation refuses mixed choices, so the test builds the field.
        code = ResolvedField(
            "code", FieldInfo(default=None), typing.Literal[1, "a"] | None
        )
        assert _es_field_mapping_for(code).to_dict() == {"type": "keyword"}


class Ranged(Aggregate):
    wide: Integer(choices=[2, 2**31])
    huge: Integer(choices=[2, 2**63])
    close: Float(choices=[16777216.0, 16777217.0])
    vast: Float(choices=[1.5, 1e300])
    rounded: Float(choices=[16777217.0, 16777220.0])
    tiny: Float(choices=[1e-50, 1.5])
    precise: DateTime(
        choices=[
            datetime.datetime(2026, 1, 1, 9, 0, 0, 100),
            datetime.datetime(2026, 1, 1, 9, 0, 0, 200),
        ]
    )
    millis: DateTime(choices=[datetime.datetime(2026, 1, 1, 9, 0, 0, 1000)])
    endless = FieldSpec(
        datetime.timedelta,
        choices=[datetime.timedelta(minutes=5), datetime.timedelta(days=200_000_000)],
    )


class TestChoicesRange:
    @pytest.mark.parametrize(
        "attribute, expected",
        [
            ("wide", "long"),
            ("huge", "keyword"),
            ("close", "double"),
            ("vast", "double"),
            ("rounded", "double"),
            ("tiny", "double"),
            ("precise", "keyword"),
            ("millis", "date"),
            ("endless", "keyword"),
        ],
    )
    def test_a_choices_field_maps_to_a_type_that_holds_every_choice(
        self, attribute, expected
    ):
        mapping = _es_field_mapping_for(attributes(Ranged)[attribute]).to_dict()
        assert mapping == {"type": expected}
