"""A ``time`` maps to ``keyword``, a ``timedelta`` to ``long``, and a ``set`` keeps the dynamic mapping.

These tests build mappings and stored values in memory. The folder's
``setup_db`` fixture still creates the schema on a server, so they carry the
``elasticsearch`` marker.
"""

import uuid
from datetime import date, datetime, time, timedelta
from typing import Any

import pytest

from protean import Aggregate, ValueObject
from protean.adapters.database.elasticsearch import (
    _es_field_mapping_for,
    _es_stored_field_value,
    _es_stored_value,
    _loaded_value,
)
from protean.fields import ValueObject as ValueObjectField
from protean.fields import field
from protean.utils.reflection import attributes

pytestmark = pytest.mark.elasticsearch


class Window(ValueObject):
    length: timedelta | None = None


class Slot(Aggregate):
    opens: time | None = None
    length: timedelta | None = None
    seats: int | None = None
    tags: set[str] = field(default_factory=set)
    gaps: set[timedelta] = field(default_factory=set)
    starts: dict[str, time] = field(default_factory=dict)
    notes: list[Any] = field(default_factory=list)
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

    def test_each_item_of_a_tuple_is_converted(self):
        assert _es_stored_value((time(1), time(10))) == ["01:00:00", "10:00:00"]

    @pytest.mark.parametrize(
        "value",
        [
            "09:05",
            42,
            date(2026, 1, 2),
            datetime(2026, 1, 2, 3, 4),
            uuid.UUID("12345678-1234-5678-1234-567812345678"),
        ],
    )
    def test_any_other_value_is_unchanged(self, value):
        assert _es_stored_value(value) == value


class TestStoredFieldValue:
    def test_each_value_of_a_dict_of_times_is_converted(self):
        stored = _es_stored_field_value(attributes(Slot)["starts"], {"mon": time(8)})

        assert stored == {"mon": "08:00:00"}

    def test_a_field_with_no_time_type_keeps_its_value(self):
        value = [timedelta(seconds=1)]

        assert _es_stored_field_value(attributes(Slot)["notes"], value) is value


class TestLoadedValue:
    def test_a_timedelta_field_loads_microseconds_as_a_timedelta(self):
        loaded = _loaded_value(attributes(Slot)["length"], -82_799_999_993)

        assert loaded == timedelta(days=-1, seconds=3600, microseconds=7)

    def test_a_shadow_field_of_a_timedelta_loads_a_timedelta(self):
        loaded = _loaded_value(attributes(Slot)["window_length"], 5)

        assert loaded == timedelta(microseconds=5)

    def test_an_int_field_loads_its_number_unchanged(self):
        assert _loaded_value(attributes(Slot)["seats"], 5) == 5

    def test_each_item_of_a_set_of_timedeltas_loads_as_a_timedelta(self):
        loaded = _loaded_value(attributes(Slot)["gaps"], [3_600_000_000, -3])

        assert loaded == [timedelta(hours=1), timedelta(microseconds=-3)]

    def test_each_value_of_a_dict_of_times_loads_as_a_time(self):
        loaded = _loaded_value(attributes(Slot)["starts"], {"mon": "08:00:00"})

        assert loaded == {"mon": time(8)}

    def test_a_time_field_loads_its_text_as_a_time(self):
        assert _loaded_value(attributes(Slot)["opens"], "09:00:00.000500") == time(
            9, 0, 0, 500
        )

    def test_a_field_with_no_time_type_loads_its_list_unchanged(self):
        assert _loaded_value(attributes(Slot)["notes"], [5]) == [5]
