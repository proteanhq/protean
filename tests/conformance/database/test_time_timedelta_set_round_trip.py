"""``time``, ``timedelta`` and ``set`` fields round-trip and filter on every database adapter."""

from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal

import pytest

from protean import Aggregate, ValueObject
from protean.fields import ValueObject as ValueObjectField
from protean.fields import field
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q


class Window(ValueObject):
    opens: time | None = None
    length: timedelta | None = None


class Slot(Aggregate):
    opens: time | None = None
    length: timedelta | None = None
    tags: set[str] = field(default_factory=set)
    counts: set[int] = field(default_factory=set)
    window = ValueObjectField(Window)


class Opening(Aggregate):
    opens: time
    length: timedelta


class Money(ValueObject):
    amount: int
    currency: str


class Labels(ValueObject):
    names: set[str] = field(default_factory=set)
    lines: list[str] = field(default_factory=list)
    prices: dict[str, Money] | None = None


class Basket(Aggregate):
    # ``field()`` declares no value object yet, so these are bare annotations.
    prices: set[Money] | None = None
    refunds: list[Money] | None = None
    by_day: dict[str, Money] | None = None
    gaps: set[timedelta] = field(default_factory=set)
    laps: list[timedelta] = field(default_factory=list)
    opens: set[time] = field(default_factory=set)
    weights: set[float] = field(default_factory=set)
    keys: set[bytes] = field(default_factory=set)
    chunks: list[bytes] = field(default_factory=list)
    stamps: list[datetime] = field(default_factory=list)
    moments: set[datetime] = field(default_factory=set)
    readings: list[datetime | None] = field(default_factory=list)
    days: set[date] = field(default_factory=set)
    rates: list[Decimal] = field(default_factory=list)
    labels = ValueObjectField(Labels)


def make_slot(**kwargs):
    kwargs.setdefault("tags", {"x"})
    kwargs.setdefault("counts", {0})
    return Slot(**kwargs)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Window)
    test_domain.register(Slot)
    test_domain.register(Opening)
    test_domain.register(Money)
    test_domain.register(Labels)
    test_domain.register(Basket)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestRoundTrip:
    def test_an_aggregate_loads_each_value_equal(self, test_domain, db):
        repo = test_domain.repository_for(Slot)
        slot = make_slot(
            opens=time(9, 0, 0, 500),
            length=timedelta(days=-1, seconds=3600, microseconds=7),
            tags={"a", "b"},
            counts={1, 2},
        )
        repo.add(slot)

        loaded = repo.get(slot.id)

        assert loaded.opens == time(9, 0, 0, 500)
        assert loaded.length == timedelta(days=-1, seconds=3600, microseconds=7)
        assert type(loaded.length) is timedelta
        assert loaded.tags == {"a", "b"}
        assert isinstance(loaded.tags, set)
        assert loaded.counts == {1, 2}
        assert isinstance(loaded.counts, set)

    def test_required_fields_load_each_value_equal(self, test_domain, db):
        repo = test_domain.repository_for(Opening)
        opening = Opening(opens=time(8, 15), length=timedelta(minutes=20))
        repo.add(opening)

        loaded = repo.get(opening.id)

        assert loaded.opens == time(8, 15)
        assert loaded.length == timedelta(minutes=20)

    def test_an_empty_set_loads_as_an_empty_set(self, test_domain, db):
        repo = test_domain.repository_for(Slot)
        slot = Slot()
        repo.add(slot)

        loaded = repo.get(slot.id)

        assert loaded.tags == set()
        assert isinstance(loaded.tags, set)

    def test_an_embedded_value_object_loads_a_time_and_a_timedelta(
        self, test_domain, db
    ):
        repo = test_domain.repository_for(Slot)
        slot = make_slot(
            window=Window(opens=time(7, 30, 0, 25), length=timedelta(minutes=45))
        )
        repo.add(slot)

        loaded = repo.get(slot.id)

        assert loaded.window.opens == time(7, 30, 0, 25)
        assert loaded.window.length == timedelta(minutes=45)

    def test_a_selected_timedelta_loads_as_a_timedelta(self, test_domain, db):
        repo = test_domain.repository_for(Slot)
        repo.add(make_slot(length=timedelta(hours=3, microseconds=1)))

        record = repo._dao.query.only("length").all().first

        assert record.length == timedelta(hours=3, microseconds=1)

    def test_a_selected_time_loads_as_a_time(self, test_domain, db):
        repo = test_domain.repository_for(Slot)
        repo.add(make_slot(opens=time(9, 0)))

        record = repo._dao.query.only("opens").all().first

        assert record.opens == time(9, 0)
        assert type(record.opens) is time


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestItemsOfAContainer:
    def _loaded(self, test_domain, basket):
        repo = test_domain.repository_for(Basket)
        repo.add(basket)
        return repo.get(basket.id)

    def test_value_objects_load_equal(self, test_domain, db):
        ten, nine = Money(amount=10, currency="USD"), Money(amount=9, currency="EUR")

        loaded = self._loaded(
            test_domain,
            Basket(prices={ten, nine}, refunds=[ten, nine], by_day={"mon": ten}),
        )

        assert loaded.prices == {ten, nine}
        assert loaded.refunds == [ten, nine]
        assert loaded.by_day == {"mon": ten}

    def test_negative_timedeltas_load_equal(self, test_domain, db):
        negative, positive = timedelta(hours=-1, microseconds=3), timedelta(days=2)

        loaded = self._loaded(
            test_domain,
            Basket(gaps={negative, positive}, laps=[positive, negative]),
        )

        assert loaded.gaps == {negative, positive}
        assert loaded.laps == [positive, negative]

    def test_times_load_equal(self, test_domain, db):
        loaded = self._loaded(
            test_domain, Basket(opens={time(9, 0, 0, 5), time(8, 30)})
        )

        assert loaded.opens == {time(9, 0, 0, 5), time(8, 30)}

    def test_containers_in_an_embedded_value_object_load_equal(self, test_domain, db):
        labels = Labels(
            names={"b", "a"},
            lines=["b", "a"],
            prices={"mon": Money(amount=1, currency="USD")},
        )

        loaded = self._loaded(test_domain, Basket(labels=labels))

        assert loaded.labels == labels
        assert isinstance(loaded.labels.names, set)

    def test_a_negative_zero_loads_equal(self, test_domain, db):
        loaded = self._loaded(test_domain, Basket(weights={-0.0, 1.5}))

        assert loaded.weights == {0.0, 1.5}

    def test_a_naive_datetime_beside_an_aware_one_loads_naive_except_on_postgresql(
        self, test_domain, db
    ):
        naive = datetime(2026, 1, 1, 9)
        aware = naive.replace(tzinfo=UTC)
        # PostgreSQL gives the field a ``TIMESTAMP[]`` column, and Protean loads
        # each item of that column as UTC-aware.
        provider = test_domain.config["databases"]["default"]["provider"]
        loaded_naive = aware if provider == "postgresql" else naive

        loaded = self._loaded(test_domain, Basket(readings=[naive, aware]))

        assert loaded.readings == [loaded_naive, aware]

    def test_bytes_that_are_not_utf8_load_equal(self, test_domain, db):
        loaded = self._loaded(
            test_domain, Basket(keys={b"\xff\x00", b"a"}, chunks=[b"\xfe", b""])
        )

        assert loaded.keys == {b"\xff\x00", b"a"}
        assert loaded.chunks == [b"\xfe", b""]


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestFilters:
    @pytest.fixture
    def saved(self, test_domain, db):
        # Depending on ``db`` creates the tables before the aggregates are saved.
        repo = test_domain.repository_for(Slot)
        slots = {
            hours: make_slot(opens=time(hours), length=timedelta(hours=hours))
            for hours in (1, 2, 10)
        }
        for slot in slots.values():
            repo.add(slot)
        return slots

    def _ids(self, test_domain, *args, **kwargs):
        items = test_domain.repository_for(Slot)._dao.query.filter(*args, **kwargs)
        items = items.all().items
        assert len(items) > 0, "Expected matching aggregates but got none"
        return {item.id for item in items}

    def test_timedelta_greater_than(self, test_domain, saved):
        # The ten-hour slot fails a filter that compares text, where "10:00"
        # sorts before "1:30".
        assert self._ids(test_domain, length__gt=timedelta(hours=1, minutes=30)) == {
            saved[2].id,
            saved[10].id,
        }

    def test_time_less_than(self, test_domain, db):
        repo = test_domain.repository_for(Slot)
        eight = make_slot(opens=time(8, 0))
        repo.add(eight)
        repo.add(make_slot(opens=time(10, 0)))

        assert self._ids(test_domain, opens__lt=time(9, 0)) == {eight.id}

    def test_times_sort_in_time_order(self, test_domain, db):
        repo = test_domain.repository_for(Slot)
        in_order = [time(0), time(1, 30), time(9), time(9, 0, 0, 5), time(9, 0, 1)]
        in_order.append(time(23, 59, 59, 999999))
        for position in (3, 0, 5, 2, 4, 1):
            repo.add(make_slot(opens=in_order[position]))

        items = repo._dao.query.order_by("opens").all().items

        assert [item.opens for item in items] == in_order

    def test_timedelta_exact(self, test_domain, saved):
        assert self._ids(test_domain, length=timedelta(hours=2)) == {saved[2].id}

    def test_time_in_a_list(self, test_domain, saved):
        assert self._ids(test_domain, opens__in=[time(1), time(10)]) == {
            saved[1].id,
            saved[10].id,
        }

    def test_time_in_a_tuple(self, test_domain, saved):
        assert self._ids(test_domain, opens__in=(time(1), time(10))) == {
            saved[1].id,
            saved[10].id,
        }

    def test_timedelta_in_a_q(self, test_domain, saved):
        assert self._ids(test_domain, Q(length__lte=timedelta(hours=1))) == {
            saved[1].id
        }


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestBulkWrites:
    def test_update_all_writes_a_time_and_a_timedelta(self, test_domain, db):
        repo = test_domain.repository_for(Slot)
        early = make_slot(opens=time(6), length=timedelta(hours=1))
        late = make_slot(opens=time(20), length=timedelta(hours=1))
        repo.add(early)
        repo.add(late)

        updated = repo._dao.update_all(
            Q(opens__lt=time(12)),
            {"opens": time(6, 30, 0, 9), "length": timedelta(minutes=90)},
        )

        assert updated == 1
        loaded = repo.get(early.id)
        assert loaded.opens == time(6, 30, 0, 9)
        assert loaded.length == timedelta(minutes=90)
        assert repo.get(late.id).length == timedelta(hours=1)


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestMicrosecondFilters:
    def test_timedelta_exact_to_the_microsecond(self, test_domain, db):
        repo = test_domain.repository_for(Slot)
        near = make_slot(length=timedelta(hours=2, microseconds=5))
        repo.add(near)
        repo.add(make_slot(length=timedelta(hours=2, microseconds=6)))

        items = (
            repo._dao.query.filter(length=timedelta(hours=2, microseconds=5))
            .all()
            .items
        )

        assert [item.id for item in items] == [near.id]

    def test_time_exact_to_the_microsecond(self, test_domain, db):
        repo = test_domain.repository_for(Slot)
        near = make_slot(opens=time(9, 0, 0, 5))
        repo.add(near)
        repo.add(make_slot(opens=time(9, 0, 0, 6)))

        items = repo._dao.query.filter(opens=time(9, 0, 0, 5)).all().items

        assert [item.id for item in items] == [near.id]


def skip_without_whole_set_filter(test_domain):
    config = test_domain.config["databases"]["default"]
    if config["provider"] == "elasticsearch":
        pytest.skip("Elasticsearch's term query takes no list of values")
    if str(config.get("database_uri", "")).startswith("mysql"):
        pytest.skip("MySQL compares a JSON column with a bound list as unequal")


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
def test_a_set_filter_matches_an_equal_set_with_the_other_zero_sign(test_domain, db):
    skip_without_whole_set_filter(test_domain)
    repo = test_domain.repository_for(Basket)
    basket = Basket(weights={-0.0})
    repo.add(basket)

    items = repo._dao.query.filter(weights={0.0}).all().items

    assert [item.id for item in items] == [basket.id]


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
@pytest.mark.parametrize(
    ("name", "value", "other"),
    [
        ("opens", {time(9, 0, 0, 5), time(8)}, {time(9)}),
        ("gaps", {timedelta(hours=-1), timedelta(days=2)}, {timedelta(days=2)}),
        ("laps", [timedelta(days=2), timedelta(hours=-1)], [timedelta(days=2)]),
        ("keys", {b"\xff\x00", b"a"}, {b"a"}),
        ("stamps", [datetime(2026, 1, 1, 9, tzinfo=UTC)], [datetime(2026, 1, 2)]),
        ("days", {date(2026, 1, 2), date(2026, 1, 1)}, {date(2026, 1, 1)}),
        ("rates", [Decimal("1.5"), Decimal(-2)], [Decimal("1.5")]),
    ],
)
def test_a_filter_by_a_whole_set_or_list_matches_the_equal_one(
    test_domain, db, name, value, other
):
    skip_without_whole_set_filter(test_domain)
    repo = test_domain.repository_for(Basket)
    basket = Basket(**{name: value})
    repo.add(basket)
    repo.add(Basket(**{name: other}))

    items = repo._dao.query.filter(**{name: value}).all().items

    assert [item.id for item in items] == [basket.id]


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
@pytest.mark.parametrize(("name", "container"), [("stamps", list), ("moments", set)])
def test_a_filter_matches_equal_instants_with_another_offset(
    test_domain, db, name, container
):
    skip_without_whole_set_filter(test_domain)
    repo = test_domain.repository_for(Basket)
    in_utc = datetime(2026, 1, 1, 9, tzinfo=UTC)
    in_another_zone = datetime(2026, 1, 1, 11, tzinfo=timezone(timedelta(hours=2)))
    saved_in_utc = Basket(**{name: container([in_utc])})
    saved_in_another_zone = Basket(**{name: container([in_another_zone])})
    repo.add(saved_in_utc)
    repo.add(saved_in_another_zone)

    for value in (in_utc, in_another_zone):
        items = repo._dao.query.filter(**{name: container([value])}).all().items

        assert {item.id for item in items} == {
            saved_in_utc.id,
            saved_in_another_zone.id,
        }


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
def test_update_all_writes_a_set_of_timedeltas(test_domain, db):
    repo = test_domain.repository_for(Basket)
    basket = Basket(gaps={timedelta(hours=1)})
    repo.add(basket)

    repo._dao.update_all(Q(id=basket.id), {"gaps": {timedelta(hours=-1)}})

    assert repo.get(basket.id).gaps == {timedelta(hours=-1)}


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
def test_a_set_filter_matches_an_equal_set_built_in_another_order(test_domain, db):
    skip_without_whole_set_filter(test_domain)
    repo = test_domain.repository_for(Slot)
    # 1 and 9 share a hash slot in a small set, so the set iterates them in
    # the order they were added.
    saved_counts, filter_counts = set(), set()
    for number in (1, 9):
        saved_counts.add(number)
    for number in (9, 1):
        filter_counts.add(number)
    assert list(saved_counts) != list(filter_counts)
    slot = make_slot(counts=saved_counts)
    repo.add(slot)

    items = repo._dao.query.filter(counts=filter_counts).all().items

    assert [item.id for item in items] == [slot.id]
