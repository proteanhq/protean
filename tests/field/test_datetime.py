from datetime import UTC, datetime, timedelta, timezone

from protean.core.value_object import BaseValueObject
from protean.fields import DateTime, List
from protean.utils.reflection import fields


def utc_now():
    return datetime.now(UTC)


class Timestamped(BaseValueObject):
    at: DateTime(required=True)


class Schedule(BaseValueObject):
    slots: List(content_type=DateTime())
    weeks: List(content_type=List(content_type=DateTime()))


def _serialize(value):
    return Timestamped(at=value).to_dict()["at"]


def test_datetime_repr_and_str():
    dt_obj1 = DateTime()
    dt_obj2 = DateTime(required=True)
    dt_obj3 = DateTime(default="2020-01-01T00:00:00")
    dt_obj4 = DateTime(default=utc_now)

    assert repr(dt_obj1) == str(dt_obj1) == "DateTime()"
    assert repr(dt_obj2) == str(dt_obj2) == "DateTime(required=True)"
    assert repr(dt_obj3) == str(dt_obj3) == "DateTime(default='2020-01-01T00:00:00')"
    assert repr(dt_obj4) == str(dt_obj4) == "DateTime(default=utc_now)"


def test_naive_datetime_serialized_as_isoformat():
    assert _serialize(datetime(2024, 1, 2, 3, 4, 5)) == "2024-01-02T03:04:05"


def test_aware_datetime_preserves_offset():
    aware = datetime(
        2024, 1, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=5, minutes=30))
    )
    assert _serialize(aware) == "2024-01-02T03:04:05+05:30"


def test_serialized_datetime_round_trips():
    for value in (
        datetime(2024, 1, 2, 3, 4, 5),  # naive
        datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC),  # aware, UTC
        datetime(  # aware, non-UTC offset
            2024, 1, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=5, minutes=30))
        ),
    ):
        encoded = _serialize(value)
        assert Timestamped(at=encoded).at == value


def test_offset_string_is_parsed_to_a_stdlib_timezone():
    at = Timestamped(at="2024-01-02T03:04:05+05:30").at

    assert type(at.tzinfo) is timezone
    assert at.utcoffset() == timedelta(hours=5, minutes=30)


def test_z_suffix_is_parsed_to_utc():
    at = Timestamped(at="2024-01-02T03:04:05Z").at

    assert type(at.tzinfo) is timezone
    assert at == datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)


def test_naive_string_stays_naive():
    assert Timestamped(at="2024-01-02T03:04:05").at.tzinfo is None


def test_list_elements_parsed_from_strings_carry_a_stdlib_timezone():
    slots = Schedule(slots=["2024-01-02T03:04:05Z", "2024-01-02T03:04:05+05:30"]).slots

    assert [type(slot.tzinfo) for slot in slots] == [timezone, timezone]
    assert slots[1].utcoffset() == timedelta(hours=5, minutes=30)


def test_list_element_type_stays_a_plain_datetime():
    assert fields(Schedule)["slots"].content_type is datetime


def test_nested_list_elements_parsed_from_strings_carry_a_stdlib_timezone():
    weeks = Schedule(
        weeks=[["2024-01-02T03:04:05Z"], ["2024-01-09T03:04:05+05:30"]]
    ).weeks

    assert [type(day.tzinfo) for week in weeks for day in week] == [timezone, timezone]
    assert weeks[1][0].utcoffset() == timedelta(hours=5, minutes=30)


def test_nested_list_element_type_stays_a_list_of_plain_datetimes():
    assert fields(Schedule)["weeks"].content_type == list[datetime]
