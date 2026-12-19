"""A ``time`` maps to ``keyword``, a ``timedelta`` to ``long``, and a ``set`` keeps the dynamic mapping.

These tests build mappings and stored values in memory and need no
Elasticsearch server.
"""

from datetime import time, timedelta

import pytest

from protean import Aggregate, ValueObject
from protean.adapters.database.elasticsearch import (
    _es_field_mapping_for,
    _es_stored_value,
    _loaded_value,
)
from protean.fields import ValueObject as ValueObjectField
from protean.fields import field
from protean.utils.reflection import attributes


class Window(ValueObject):
    length: timedelta | None = None


class Slot(Aggregate):
    opens: time | None = None
    length: timedelta | None = None
    seats: int | None = None
    tags: set[str] = field(default_factory=set)
    window = ValueObjectField(Window)


def mapping_of(attribute):
    return _es_field_mapping_for(attributes(Slot)[attribute]).to_dict()


class TestMapping:
    def test_a_time_maps_to_keyword(self):
        assert mapping_of("opens") == {"type": "keyword"}

    def test_a_timedelta_maps_to_long(self):
        assert mapping_of("length") == {"type": "long"}

    def test_a_shadow_field_of_a_timedelta_maps_to_long(self):
        assert mapping_of("window_length") == {"type": "long"}

    def test_a_set_keeps_the_dynamic_mapping(self):
        assert _es_field_mapping_for(attributes(Slot)["tags"]) is None


class TestStoredValue:
    def test_a_time_is_stored_as_iso_text(self):
        assert _es_stored_value(time(9, 5, 0, 500)) == "09:05:00.000500"

    @pytest.mark.parametrize(
        ("value", "micros"),
        [
            (timedelta(hours=2, microseconds=5), 7_200_000_005),
            (timedelta(days=-1, seconds=3600, microseconds=7), -82_799_999_993),
        ],
    )
    def test_a_timedelta_is_stored_as_whole_microseconds(self, value, micros):
        assert _es_stored_value(value) == micros

    def test_each_item_of_a_list_is_converted(self):
        assert _es_stored_value([time(1), timedelta(seconds=1)]) == [
            "01:00:00",
            1_000_000,
        ]

    def test_any_other_value_is_unchanged(self):
        assert _es_stored_value("09:05") == "09:05"
        assert _es_stored_value(42) == 42


class TestLoadedValue:
    def test_a_timedelta_field_loads_microseconds_as_a_timedelta(self):
        loaded = _loaded_value(attributes(Slot)["length"], -82_799_999_993)

        assert loaded == timedelta(days=-1, seconds=3600, microseconds=7)

    def test_a_shadow_field_of_a_timedelta_loads_a_timedelta(self):
        loaded = _loaded_value(attributes(Slot)["window_length"], 5)

        assert loaded == timedelta(microseconds=5)

    def test_an_int_field_loads_its_number_unchanged(self):
        assert _loaded_value(attributes(Slot)["seats"], 5) == 5
