"""Each non-JSON scalar type loads, filters and orders by value on every database.

Every case declares one aggregate with the type as a scalar, a list item, a
dict value and a value object field.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

from protean import Aggregate, ValueObject
from protean.fields import ValueObject as ValueObjectField
from protean.fields import field
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q

IST = timezone(timedelta(hours=5, minutes=30))


class DecFixedBox(ValueObject):
    v: Decimal | None = field(precision=19, scale=4, default=None)


class DecFixed(Aggregate):
    one: Decimal | None = field(precision=19, scale=4, default=None)
    many: list[Decimal] = field(default_factory=list)
    by_key: dict[str, Decimal] | None = None
    box = ValueObjectField(DecFixedBox)


class DecBareBox(ValueObject):
    v: Decimal | None = None


class DecBare(Aggregate):
    one: Decimal | None = None
    many: list[Decimal] = field(default_factory=list)
    by_key: dict[str, Decimal] | None = None
    box = ValueObjectField(DecBareBox)


class DtBox(ValueObject):
    v: datetime | None = None


class Dt(Aggregate):
    one: datetime | None = None
    many: list[datetime] = field(default_factory=list)
    by_key: dict[str, datetime] | None = None
    box = ValueObjectField(DtBox)


class DBox(ValueObject):
    v: date | None = None


class D(Aggregate):
    one: date | None = None
    many: list[date] = field(default_factory=list)
    by_key: dict[str, date] | None = None
    box = ValueObjectField(DBox)


class TBox(ValueObject):
    v: time | None = None


class T(Aggregate):
    one: time | None = None
    many: list[time] = field(default_factory=list)
    by_key: dict[str, time] | None = None
    box = ValueObjectField(TBox)


class TdBox(ValueObject):
    v: timedelta | None = None


class Td(Aggregate):
    one: timedelta | None = None
    many: list[timedelta] = field(default_factory=list)
    by_key: dict[str, timedelta] | None = None
    box = ValueObjectField(TdBox)


class BBox(ValueObject):
    v: bytes | None = None


class B(Aggregate):
    one: bytes | None = None
    many: list[bytes] = field(default_factory=list)
    by_key: dict[str, bytes] | None = None
    box = ValueObjectField(BBox)


class UBox(ValueObject):
    v: uuid.UUID | None = None


class U(Aggregate):
    one: uuid.UUID | None = None
    many: list[uuid.UUID] = field(default_factory=list)
    by_key: dict[str, uuid.UUID] | None = None
    box = ValueObjectField(UBox)


@dataclass(frozen=True)
class Case:
    agg: type
    box: type
    # Ascending order. Text order differs from value order where possible.
    values: tuple[Any, ...]
    orderable: bool = True


CASES = {
    "decimal_fixed": Case(
        DecFixed,
        DecFixedBox,
        (Decimal("-0.0001"), Decimal("9.5000"), Decimal("123456789012345.1234")),
    ),
    "decimal_bare": Case(
        DecBare,
        DecBareBox,
        (Decimal("-1.5"), Decimal(9), Decimal("10.12345678901234567890123")),
    ),
    "datetime": Case(
        Dt,
        DtBox,
        (
            datetime(1999, 12, 31, 23, 0, tzinfo=IST),
            datetime(2026, 1, 2, 3, 4, 5, 123456, tzinfo=UTC),
            datetime(2026, 10, 1, tzinfo=UTC),
        ),
    ),
    "date": Case(D, DBox, (date(1999, 12, 31), date(2026, 1, 2), date(2026, 10, 1))),
    "time": Case(T, TBox, (time(1, 0), time(9, 0, 0, 500), time(10, 0))),
    "timedelta": Case(
        Td,
        TdBox,
        (
            timedelta(days=-1, seconds=3600, microseconds=7),
            timedelta(hours=2),
            timedelta(hours=10),
        ),
    ),
    "bytes": Case(B, BBox, (b"\x00\xff", b"abc", b"\xfe\x01"), orderable=False),
    "uuid": Case(
        U,
        UBox,
        (
            uuid.UUID("00000000-0000-4000-8000-000000000001"),
            uuid.UUID("00000000-0000-4000-8000-000000000002"),
            uuid.UUID("f0000000-0000-4000-8000-000000000003"),
        ),
        orderable=False,
    ),
}

ORDERABLE = [k for k, c in CASES.items() if c.orderable]


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for case in CASES.values():
        test_domain.register(case.box)
        test_domain.register(case.agg)
    test_domain.init(traverse=False)


def _same(loaded: Any, expected: Any) -> bool:
    return loaded == expected and type(loaded) is type(expected)


def _save_all(test_domain, case: Case) -> list[Any]:
    repo = test_domain.repository_for(case.agg)
    saved = []
    for value in case.values:
        item = case.agg(one=value)
        repo.add(item)
        saved.append(item)
    return saved


def _ids(test_domain, case: Case, *args, **kwargs) -> list[Any]:
    query = test_domain.repository_for(case.agg)._dao.query
    return [item.id for item in query.filter(*args, **kwargs).all().items]


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.parametrize("key", list(CASES))
class TestLoad:
    def test_scalar(self, test_domain, db, key):
        case = CASES[key]
        repo = test_domain.repository_for(case.agg)
        for value in case.values:
            item = case.agg(one=value)
            repo.add(item)
            loaded = repo.get(item.id).one
            assert _same(loaded, value), f"{value!r} loaded as {loaded!r}"

    def test_list(self, test_domain, db, key):
        case = CASES[key]
        repo = test_domain.repository_for(case.agg)
        item = case.agg(many=list(case.values))
        repo.add(item)
        loaded = repo.get(item.id).many
        assert loaded == list(case.values), f"loaded {loaded!r}"
        assert all(type(a) is type(b) for a, b in zip(loaded, case.values, strict=True))

    def test_dict(self, test_domain, db, key):
        case = CASES[key]
        repo = test_domain.repository_for(case.agg)
        expected = {str(i): v for i, v in enumerate(case.values)}
        item = case.agg(by_key=expected)
        repo.add(item)
        loaded = repo.get(item.id).by_key
        assert loaded == expected, f"loaded {loaded!r}"
        assert all(type(loaded[k]) is type(v) for k, v in expected.items())

    def test_value_object(self, test_domain, db, key):
        case = CASES[key]
        repo = test_domain.repository_for(case.agg)
        for value in case.values:
            item = case.agg(box=case.box(v=value))
            repo.add(item)
            loaded = repo.get(item.id).box.v
            assert _same(loaded, value), f"{value!r} loaded as {loaded!r}"

    def test_update_all(self, test_domain, db, key):
        case = CASES[key]
        repo = test_domain.repository_for(case.agg)
        item = case.agg(one=case.values[0])
        repo.add(item)
        repo._dao.update_all(Q(id=item.id), {"one": case.values[2]})
        loaded = repo.get(item.id).one
        assert _same(loaded, case.values[2]), f"loaded {loaded!r}"


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
@pytest.mark.parametrize("key", list(CASES))
class TestFilter:
    def test_exact(self, test_domain, db, key):
        case = CASES[key]
        saved = _save_all(test_domain, case)
        for item, value in zip(saved, case.values, strict=True):
            assert _ids(test_domain, case, one=value) == [item.id], repr(value)

    def test_in(self, test_domain, db, key):
        case = CASES[key]
        saved = _save_all(test_domain, case)
        found = _ids(test_domain, case, one__in=[case.values[0], case.values[2]])
        assert set(found) == {saved[0].id, saved[2].id}


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
@pytest.mark.parametrize("key", ORDERABLE)
class TestOrder:
    def test_greater_than(self, test_domain, db, key):
        case = CASES[key]
        saved = _save_all(test_domain, case)
        found = _ids(test_domain, case, one__gt=case.values[0])
        assert set(found) == {saved[1].id, saved[2].id}

    def test_less_than(self, test_domain, db, key):
        case = CASES[key]
        saved = _save_all(test_domain, case)
        found = _ids(test_domain, case, one__lt=case.values[2])
        assert set(found) == {saved[0].id, saved[1].id}

    def test_order_by(self, test_domain, db, key):
        case = CASES[key]
        saved = _save_all(test_domain, case)
        query = test_domain.repository_for(case.agg)._dao.query
        found = [i.id for i in query.order_by("-one").all().items]
        assert found == [s.id for s in reversed(saved)]


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestDecimalByValue:
    def test_exact_matches_another_scale(self, test_domain, db):
        repo = test_domain.repository_for(DecBare)
        item = DecBare(one=Decimal("10.50"))
        repo.add(item)
        found = _ids(test_domain, CASES["decimal_bare"], one=Decimal("10.5"))
        assert found == [item.id]
