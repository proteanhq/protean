from datetime import UTC, datetime, timedelta, timezone

from protean import ValueObject
from protean.fields import FieldSpec, field
from protean.utils.reflection import fields


def utc_now():
    return datetime.now(UTC)


class Timestamped(ValueObject):
    at: datetime


class Schedule(ValueObject):
    slots: list[datetime] = field(default_factory=list)
    weeks = FieldSpec(list[list[datetime]], content_type=list[datetime], default=list)


def _serialize(value):
    return Timestamped(at=value).to_dict()["at"]


def test_datetime_repr_and_str():
    dt_obj1 = FieldSpec(datetime)
    dt_obj2 = FieldSpec(datetime, required=True)
    dt_obj3 = FieldSpec(datetime, default="2020-01-01T00:00:00")
    dt_obj4 = FieldSpec(datetime, default=utc_now)

    assert repr(dt_obj1) == str(dt_obj1) == "DateTime()"
    assert repr(dt_obj2) == str(dt_obj2) == "DateTime(required=True)"
    assert repr(dt_obj3) == str(dt_obj3) == "DateTime(default='2020-01-01T00:00:00')"
    assert repr(dt_obj4) == str(dt_obj4) == "DateTime(default=utc_now)"


def test_naive_datetime_serialized_as_utc_isoformat():
    assert _serialize(datetime(2024, 1, 2, 3, 4, 5)) == "2024-01-02T03:04:05+00:00"


def test_aware_datetime_serialized_in_utc():
    aware = datetime(
        2024, 1, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=5, minutes=30))
    )
    assert _serialize(aware) == "2024-01-01T21:34:05+00:00"


def test_serialized_datetime_round_trips():
    for value, expected in (
        (  # naive
            datetime(2024, 1, 2, 3, 4, 5),
            datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC),
        ),
        (  # aware, UTC
            datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC),
            datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC),
        ),
        (  # aware, non-UTC offset
            datetime(
                2024, 1, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=5, minutes=30))
            ),
            datetime(2024, 1, 1, 21, 34, 5, tzinfo=UTC),
        ),
    ):
        loaded = Timestamped(at=_serialize(value)).at
        assert loaded == expected
        assert (loaded.hour, loaded.minute, loaded.tzinfo) == (
            expected.hour,
            expected.minute,
            UTC,
        )


def test_offset_string_is_parsed_to_stdlib_utc():
    at = Timestamped(at="2024-01-02T03:04:05+05:30").at

    assert at.tzinfo is UTC
    assert at == datetime(2024, 1, 1, 21, 34, 5, tzinfo=UTC)


def test_z_suffix_is_parsed_to_utc():
    at = Timestamped(at="2024-01-02T03:04:05Z").at

    assert type(at.tzinfo) is timezone
    assert at == datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)


def test_naive_string_is_read_as_utc():
    at = Timestamped(at="2024-01-02T03:04:05").at

    assert at.tzinfo is UTC
    assert at == datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)


def test_list_elements_parsed_from_strings_carry_stdlib_utc():
    slots = Schedule(slots=["2024-01-02T03:04:05Z", "2024-01-02T03:04:05+05:30"]).slots

    assert [slot.tzinfo for slot in slots] == [UTC, UTC]
    assert slots[1] == datetime(2024, 1, 1, 21, 34, 5, tzinfo=UTC)


def test_list_element_type_stays_a_plain_datetime():
    assert fields(Schedule)["slots"].content_type is datetime


def test_nested_list_elements_parsed_from_strings_carry_stdlib_utc():
    weeks = Schedule(
        weeks=[["2024-01-02T03:04:05Z"], ["2024-01-09T03:04:05+05:30"]]
    ).weeks

    assert [day.tzinfo for week in weeks for day in week] == [UTC, UTC]
    assert weeks[1][0] == datetime(2024, 1, 8, 21, 34, 5, tzinfo=UTC)


def test_nested_list_element_type_stays_a_list_of_plain_datetimes():
    assert fields(Schedule)["weeks"].content_type == list[datetime]
