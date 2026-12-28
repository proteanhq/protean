"""A typed dict field loads each value equal and of the same type, on every database adapter."""

from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from enum import Enum
from uuid import UUID

import pytest

from protean import Aggregate, ValueObject
from protean.fields import ValueObject as ValueObjectField
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q


class Size(Enum):
    SMALL = "S"
    LARGE = "L"


class Slot(ValueObject):
    opens: time


class Rules(ValueObject):
    times: dict[str, time] | None = None
    dates: dict[str, date] | None = None
    stamps: dict[str, datetime] | None = None
    lengths: dict[str, timedelta] | None = None
    prices: dict[str, Decimal] | None = None
    blobs: dict[str, bytes] | None = None
    keys: dict[str, UUID] | None = None
    sizes: dict[str, Size] | None = None


class Shop(Aggregate):
    times: dict[str, time] | None = None
    dates: dict[str, date] | None = None
    stamps: dict[str, datetime] | None = None
    lengths: dict[str, timedelta] | None = None
    prices: dict[str, Decimal] | None = None
    blobs: dict[str, bytes] | None = None
    keys: dict[str, UUID] | None = None
    sizes: dict[str, Size] | None = None
    slots: dict[str, Slot] | None = None
    stamp_list: list[datetime] | None = None
    length_list: list[timedelta] | None = None
    rules = ValueObjectField(Rules)


class SparseShop(Aggregate):
    times: dict[str, time | None] | None = None
    dates: dict[str, date | None] | None = None
    stamps: dict[str, datetime | None] | None = None
    lengths: dict[str, timedelta | None] | None = None
    prices: dict[str, Decimal | None] | None = None
    blobs: dict[str, bytes | None] | None = None
    keys: dict[str, UUID | None] | None = None
    sizes: dict[str, Size | None] | None = None


VALUES = [
    ("times", time(9, 30, 0, 500), time(17)),
    ("dates", date(2024, 5, 9), date(2025, 1, 1)),
    (
        "stamps",
        datetime(2024, 5, 9, 11, 0, 0, 7, tzinfo=UTC),
        datetime(2025, 1, 1, tzinfo=UTC),
    ),
    ("lengths", timedelta(days=-1, seconds=3600, microseconds=7), timedelta(hours=2)),
    ("prices", Decimal("10.50"), Decimal(-3)),
    ("blobs", b"\xff\x00", b""),
    ("keys", UUID(int=1), UUID(int=2)),
    ("sizes", Size.SMALL, Size.LARGE),
]


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Slot)
    test_domain.register(Rules)
    test_domain.register(Shop)
    test_domain.register(SparseShop)
    test_domain.init(traverse=False)


def _saved_and_loaded(test_domain, aggregate):
    repo = test_domain.repository_for(type(aggregate))
    repo.add(aggregate)
    return repo.get(aggregate.id)


def _assert_same_values(loaded, expected):
    assert loaded == expected
    assert {key: type(value) for key, value in loaded.items()} == {
        key: type(value) for key, value in expected.items()
    }


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.parametrize(("name", "value", "other"), VALUES)
class TestTypedDictRoundTrip:
    def test_a_field_loads_each_value_equal(self, test_domain, db, name, value, other):
        values = {"mon": value, "tue": other}

        loaded = _saved_and_loaded(test_domain, Shop(**{name: values}))

        _assert_same_values(getattr(loaded, name), values)

    def test_a_changed_field_loads_the_new_value(
        self, test_domain, db, name, value, other
    ):
        shop = _saved_and_loaded(test_domain, Shop(**{name: {}}))
        assert getattr(shop, name) == {}
        getattr(shop, name)["mon"] = value

        loaded = _saved_and_loaded(test_domain, shop)

        _assert_same_values(getattr(loaded, name), {"mon": value})

    def test_a_none_value_loads_as_none(self, test_domain, db, name, value, other):
        values = {"mon": value, "tue": None, "wed": other}

        loaded = _saved_and_loaded(test_domain, SparseShop(**{name: values}))

        _assert_same_values(getattr(loaded, name), values)

    def test_a_field_of_an_embedded_value_object_loads_each_value_equal(
        self, test_domain, db, name, value, other
    ):
        values = {"mon": value, "tue": other}

        loaded = _saved_and_loaded(test_domain, Shop(rules=Rules(**{name: values})))

        _assert_same_values(getattr(loaded.rules, name), values)


def _update_all(dao, values):
    assert dao.update_all(Q(), values) == 1


def _claim(dao, values):
    (claimed,) = dao.claim(Q(), values, limit=1)
    assert {name: getattr(claimed, name) for name in values} == values


def _written_and_loaded(test_domain, write, aggregate_cls, values):
    repo = test_domain.repository_for(aggregate_cls)
    aggregate = aggregate_cls()
    repo.add(aggregate)
    write(repo._dao, values)
    return repo.get(aggregate.id)


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.BULK_OPERATIONS,
)
@pytest.mark.parametrize("write", [_update_all, _claim])
class TestTypedDictBulkWrite:
    @pytest.mark.parametrize(("name", "value", "other"), VALUES)
    def test_a_written_field_loads_each_value_equal(
        self, test_domain, db, write, name, value, other
    ):
        values = {"mon": value, "tue": other}

        loaded = _written_and_loaded(test_domain, write, Shop, {name: values})

        _assert_same_values(getattr(loaded, name), values)

    @pytest.mark.parametrize(("name", "value", "other"), VALUES)
    def test_a_written_none_value_loads_as_none(
        self, test_domain, db, write, name, value, other
    ):
        values = {"mon": value, "tue": None, "wed": other}

        loaded = _written_and_loaded(test_domain, write, SparseShop, {name: values})

        _assert_same_values(getattr(loaded, name), values)

    def test_a_written_dict_of_value_objects_loads_equal(self, test_domain, db, write):
        values = {"mon": Slot(opens=time(9, 30)), "tue": Slot(opens=time(17))}

        loaded = _written_and_loaded(test_domain, write, Shop, {"slots": values})

        _assert_same_values(loaded.slots, values)

    def test_a_written_datetime_value_loads_in_utc(self, test_domain, db, write):
        at = datetime(2024, 5, 9, 11, tzinfo=timezone(timedelta(hours=2)))

        loaded = _written_and_loaded(test_domain, write, Shop, {"stamps": {"mon": at}})

        assert loaded.stamps == {"mon": at}
        assert loaded.stamps["mon"].utcoffset() == timedelta(0)

    @pytest.mark.parametrize(
        ("name", "values"),
        [
            (
                "stamp_list",
                [datetime(2024, 5, 9, 11, tzinfo=timezone(timedelta(hours=2)))],
            ),
            ("length_list", [timedelta(hours=-1), timedelta(days=2)]),
        ],
    )
    def test_a_written_list_loads_equal(self, test_domain, db, write, name, values):
        loaded = _written_and_loaded(test_domain, write, Shop, {name: values})

        assert getattr(loaded, name) == values


@pytest.mark.requires(DatabaseCapabilities.CRUD)
def test_a_datetime_value_loads_in_utc(test_domain, db):
    at = datetime(2024, 5, 9, 11, tzinfo=timezone(timedelta(hours=2)))

    loaded = _saved_and_loaded(
        test_domain, Shop(stamps={"mon": at}, rules=Rules(stamps={"mon": at}))
    )

    for stamps in (loaded.stamps, loaded.rules.stamps):
        assert stamps == {"mon": at}
        assert stamps["mon"].utcoffset() == timedelta(0)
