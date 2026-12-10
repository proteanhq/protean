"""``hash()`` names the value object and the field that holds an unhashable value."""

from datetime import date, datetime, time, timedelta
from uuid import UUID

import pytest

from protean.core.value_object import BaseValueObject
from protean.fields import Custom, Date, DateTime, List, String, ValueObject


class UnhashableDate(date):
    __hash__ = None  # type: ignore[assignment]


class UnhashableDateTime(datetime):
    __hash__ = None  # type: ignore[assignment]


class UnhashableTime(time):
    __hash__ = None  # type: ignore[assignment]


class UnhashableTimedelta(timedelta):
    __hash__ = None  # type: ignore[assignment]


class UnhashableBytes(bytes):
    __hash__ = None  # type: ignore[assignment]


class UnhashableUUID(UUID):
    __hash__ = None  # type: ignore[assignment]


class HashableDate(date):
    pass


class ValueErrorDate(date):
    def __hash__(self):
        raise ValueError("hash failed")


class Delivery(BaseValueObject):
    on: Date()


class Appointment(BaseValueObject):
    at: DateTime()


class OpeningHours(BaseValueObject):
    opens: Custom(time)


class Shift(BaseValueObject):
    length: Custom(timedelta)


class Checksum(BaseValueObject):
    digest: Custom(bytes)


class Reference(BaseValueObject):
    token: Custom(UUID)


class Period(BaseValueObject):
    starts: Date()


class Booking(BaseValueObject):
    period: ValueObject(Period)


class Window(BaseValueObject):
    opens: Date()
    closes: Date()


class Agenda(BaseValueObject):
    on: Date()
    topics: List(content_type=String)


class Badge(BaseValueObject):
    color: String(choices=["red", "blue"])


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Delivery,
        Appointment,
        OpeningHours,
        Shift,
        Checksum,
        Reference,
        Period,
        Booking,
        Window,
        Agenda,
        Badge,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


UNHASHABLE_CASES = [
    (Delivery, "on", UnhashableDate(2026, 1, 2)),
    (Appointment, "at", UnhashableDateTime(2026, 1, 2, 3, 4)),
    (OpeningHours, "opens", UnhashableTime(9, 30)),
    (Shift, "length", UnhashableTimedelta(hours=8)),
    (Checksum, "digest", UnhashableBytes(b"abc")),
    (Reference, "token", UnhashableUUID(int=1)),
]


@pytest.mark.parametrize(("vo_cls", "fname", "value"), UNHASHABLE_CASES)
class TestUnhashableSubclassValue:
    def test_field_keeps_the_subclass_instance(self, vo_cls, fname, value):
        vo = vo_cls(**{fname: value})
        assert type(getattr(vo, fname)) is type(value)

    def test_hash_names_the_class_and_the_field(self, vo_cls, fname, value):
        vo = vo_cls(**{fname: value})
        with pytest.raises(TypeError) as exc_info:
            hash(vo)
        assert str(exc_info.value) == (
            f"{vo_cls.__name__}.{fname} holds an unhashable value"
            f" of type {type(value).__name__}"
        )

    def test_hash_error_chains_the_original_error(self, vo_cls, fname, value):
        vo = vo_cls(**{fname: value})
        with pytest.raises(TypeError) as exc_info:
            hash(vo)
        cause = exc_info.value.__cause__
        assert isinstance(cause, TypeError)
        assert str(cause) == f"unhashable type: '{type(value).__name__}'"


class TestNestedUnhashableValue:
    def test_outer_error_chains_the_inner_error(self):
        booking = Booking(period=Period(starts=UnhashableDate(2026, 1, 2)))
        with pytest.raises(TypeError) as exc_info:
            hash(booking)

        assert str(exc_info.value) == (
            "Booking.period holds an unhashable value of type Period"
        )
        inner = exc_info.value.__cause__
        assert isinstance(inner, TypeError)
        assert str(inner) == (
            "Period.starts holds an unhashable value of type UnhashableDate"
        )
        original = inner.__cause__
        assert isinstance(original, TypeError)
        assert str(original) == "unhashable type: 'UnhashableDate'"


class TestHashableValues:
    def test_equal_value_objects_hash_equal(self):
        first = Delivery(on=date(2026, 1, 2))
        second = Delivery(on=date(2026, 1, 2))
        assert hash(first) == hash(second)

    def test_hashable_subclass_hashes_like_the_base_value(self):
        subclassed = Delivery(on=HashableDate(2026, 1, 2))
        plain = Delivery(on=date(2026, 1, 2))
        assert type(subclassed.on) is HashableDate
        assert subclassed == plain
        assert hash(subclassed) == hash(plain)

    def test_nested_hashable_value_object_hashes(self):
        first = Booking(period=Period(starts=date(2026, 1, 2)))
        second = Booking(period=Period(starts=date(2026, 1, 2)))
        assert hash(first) == hash(second)


class TestFieldNaming:
    def test_hash_names_the_field_that_holds_the_unhashable_value(self):
        window = Window(opens=date(2026, 1, 2), closes=UnhashableDate(2026, 1, 3))
        with pytest.raises(TypeError) as exc_info:
            hash(window)
        assert str(exc_info.value) == (
            "Window.closes holds an unhashable value of type UnhashableDate"
        )


class TestOtherHashErrors:
    def test_value_error_from_a_value_passes_through(self):
        delivery = Delivery(on=ValueErrorDate(2026, 1, 2))
        with pytest.raises(ValueError, match="hash failed") as exc_info:
            hash(delivery)
        assert exc_info.value.__cause__ is None


class TestHashValue:
    def test_hash_combines_the_field_hashes_in_order(self):
        opens = date(2026, 1, 2)
        closes = date(2026, 1, 3)
        window = Window(opens=opens, closes=closes)
        assert hash(window) == hash((hash(opens), hash(closes)))

    def test_field_not_hashed_by_value_adds_zero(self):
        on = date(2026, 1, 2)
        agenda = Agenda(on=on, topics=["budget"])
        assert hash(agenda) == hash((hash(on), 0))

    def test_string_with_choices_adds_zero(self):
        assert hash(Badge(color="red")) == hash((0,))
