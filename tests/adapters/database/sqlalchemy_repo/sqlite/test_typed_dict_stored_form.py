"""The text a typed dict field stores in its SQLite column."""

import copy
import json
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from enum import Enum

import pytest
import sqlalchemy as sa

from protean import Aggregate, DatabaseModel
from protean.utils.query import Q
from tests.shared import provider_adapter

NINE_UTC = datetime(2024, 5, 9, 9, tzinfo=UTC)


class _Stamp(Enum):
    MORNING = datetime(2024, 5, 9, 9)


class Shop(Aggregate):
    times: dict[str, time] | None = None
    dates: dict[str, date] | None = None
    stamps: dict[str, datetime] | None = None
    lengths: dict[str, timedelta] | None = None
    prices: dict[str, Decimal] | None = None
    blobs: dict[str, bytes] | None = None
    visits: list[datetime] | None = None
    closures: set[datetime] | None = None
    checks: list[datetime | None] | None = None


class JSONText(sa.types.TypeDecorator):
    """A custom column type that takes JSON values only."""

    impl = sa.Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else json.dumps(value)

    def process_result_value(self, value, dialect):
        return None if value is None else json.loads(value)


class Diary(Aggregate):
    times: dict[str, time] | None = None
    alarms: list[time] | None = None


class DiaryModel(DatabaseModel, part_of=Diary):
    times = sa.Column(JSONText)
    alarms = sa.Column(JSONText)


STORED_FORMS = [
    ("times", time(10, 30), "10:30:00"),
    ("dates", date(2024, 5, 9), "2024-05-09"),
    (
        "stamps",
        datetime(2024, 5, 9, 11, tzinfo=timezone(timedelta(hours=2))),
        "2024-05-09T09:00:00+00:00",
    ),
    (
        "lengths",
        timedelta(days=1, hours=2, minutes=3, seconds=4.5),
        "P1DT2H3M4.5S",
    ),
    ("prices", Decimal("10.50"), "10.50"),
    ("blobs", b"\x00\xffhi", "AP9oaQ=="),
]


@pytest.fixture
def shop_repo(test_domain):
    test_domain.register(Shop)
    test_domain.init(traverse=False)
    repo = test_domain.repository_for(Shop)
    provider = provider_adapter(test_domain, "default")
    provider.create_schema()
    yield repo
    provider.drop_schema()


def _stored_text(test_domain, name, shop):
    return (
        test_domain.databases["default"]
        .raw(f"SELECT {name} FROM shop WHERE id = :id", {"id": shop.id})
        .scalar_one()
    )


@pytest.mark.sqlite
@pytest.mark.parametrize(("name", "value", "stored"), STORED_FORMS)
def test_each_value_is_stored_in_its_json_form(
    shop_repo, test_domain, name, value, stored
):
    shop = Shop(**{name: {"mon": value}})
    shop_repo.add(shop)

    assert json.loads(_stored_text(test_domain, name, shop)) == {"mon": stored}


@pytest.mark.sqlite
@pytest.mark.parametrize(("name", "value", "stored"), STORED_FORMS)
def test_update_all_stores_the_text_a_save_stores(
    shop_repo, test_domain, name, value, stored
):
    saved = Shop(**{name: {"mon": value}})
    updated = Shop()
    shop_repo.add(saved)
    shop_repo.add(updated)

    shop_repo._dao.update_all(Q(id=updated.id), {name: {"mon": value}})

    text = _stored_text(test_domain, name, updated)
    assert json.loads(text) == {"mon": stored}
    assert text == _stored_text(test_domain, name, saved)


@pytest.mark.sqlite
def test_update_all_stores_a_list_of_datetimes_in_utc_as_a_save_does(
    shop_repo, test_domain
):
    visits = [datetime(2024, 5, 9, 11, tzinfo=timezone(timedelta(hours=2)))]
    saved = Shop(visits=visits)
    updated = Shop()
    shop_repo.add(saved)
    shop_repo.add(updated)

    shop_repo._dao.update_all(Q(id=updated.id), {"visits": visits})

    text = _stored_text(test_domain, "visits", updated)
    assert json.loads(text) == ["2024-05-09T09:00:00+00:00"]
    assert text == _stored_text(test_domain, "visits", saved)


def _update_all(dao, shop_id, values):
    assert dao.update_all(Q(id=shop_id), values) == 1


def _claim(dao, shop_id, values):
    [claimed] = dao.claim(Q(id=shop_id), values, limit=1)
    assert claimed.id == shop_id


@pytest.mark.sqlite
@pytest.mark.parametrize("write", [_update_all, _claim])
@pytest.mark.parametrize(
    "value",
    [
        datetime(2024, 5, 9, 9),
        datetime(2024, 5, 9, 11, tzinfo=timezone(timedelta(hours=2))),
        "2024-05-09T09:00:00",
        _Stamp.MORNING,
    ],
    ids=["naive", "offset", "text", "enum"],
)
@pytest.mark.parametrize(
    ("name", "wrap", "stored"),
    [
        ("visits", lambda v: [v], ["2024-05-09T09:00:00+00:00"]),
        ("closures", lambda v: {v}, ["2024-05-09T09:00:00+00:00"]),
        ("stamps", lambda v: {"mon": v}, {"mon": "2024-05-09T09:00:00+00:00"}),
        ("checks", lambda v: [v, None], ["2024-05-09T09:00:00+00:00", None]),
    ],
)
def test_a_bulk_write_stores_datetimes_in_the_utc_text_a_save_stores(
    shop_repo, test_domain, write, value, name, wrap, stored
):
    # A field takes no Enum member, and an update stores its value.
    held = value.value if isinstance(value, Enum) else value
    saved, written = Shop(**{name: wrap(held)}), Shop()
    shop_repo.add(saved)
    shop_repo.add(written)

    write(shop_repo._dao, written.id, {name: wrap(value)})

    text = _stored_text(test_domain, name, written)
    assert json.loads(text) == stored
    assert text == _stored_text(test_domain, name, saved)


@pytest.mark.sqlite
@pytest.mark.parametrize(
    ("name", "collection"),
    [
        ("visits", (datetime(2024, 5, 9, 9),)),
        ("closures", frozenset({datetime(2024, 5, 9, 9)})),
    ],
)
def test_update_all_stores_a_tuple_and_a_frozenset_in_utc(
    shop_repo, test_domain, name, collection
):
    shop = Shop()
    shop_repo.add(shop)

    _update_all(shop_repo._dao, shop.id, {name: collection})

    assert _stored_text(test_domain, name, shop) == '["2024-05-09T09:00:00+00:00"]'


@pytest.mark.sqlite
@pytest.mark.parametrize(
    ("name", "value", "stored"),
    [
        ("visits", [NINE_UTC], '["2024-05-09T09:00:00"]'),
        ("closures", {NINE_UTC}, '["2024-05-09T09:00:00"]'),
        ("stamps", {"mon": NINE_UTC}, '{"mon": "2024-05-09T09:00:00"}'),
        ("stamps", {"mon": NINE_UTC}, '{"mon": "2024-05-09T11:00:00+02:00"}'),
    ],
)
def test_a_filter_misses_datetime_text_not_in_utc_until_a_new_save(
    shop_repo, test_domain, name, value, stored
):
    shop = Shop(**{name: value})
    shop_repo.add(shop)
    with provider_adapter(test_domain, "default")._engine.begin() as connection:
        connection.execute(
            sa.text(f"UPDATE shop SET {name} = :stored WHERE id = :id"),
            {"stored": stored, "id": shop.id},
        )
    query = shop_repo._dao.query
    exact, within = (
        query.filter(**{name: value}),
        query.filter(**{f"{name}__in": [value]}),
    )

    loaded = shop_repo.get(shop.id)
    assert getattr(loaded, name) == value
    assert exact.all().items == []
    assert within.all().items == []

    setattr(loaded, name, copy.copy(getattr(loaded, name)))
    shop_repo.add(loaded)

    assert [item.id for item in exact.all().items] == [shop.id]
    assert [item.id for item in within.all().items] == [shop.id]


@pytest.mark.sqlite
@pytest.mark.parametrize("sequence", [list, tuple])
def test_update_all_gives_a_custom_column_type_the_json_form(test_domain, sequence):
    test_domain.register(Diary)
    test_domain.register(DiaryModel)
    test_domain.init(traverse=False)
    times, alarms = {"mon": time(9)}, [time(7), time(8)]
    provider = provider_adapter(test_domain, "default")
    provider.create_schema()
    try:
        repo = test_domain.repository_for(Diary)
        diary = Diary()
        repo.add(diary)

        repo._dao.update_all(Q(), {"times": times, "alarms": sequence(alarms)})

        loaded = repo.get(diary.id)
        assert loaded.times == times
        assert loaded.alarms == alarms
    finally:
        provider.drop_schema()
