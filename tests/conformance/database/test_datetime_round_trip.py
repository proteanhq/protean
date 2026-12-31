"""A ``datetime`` value or item loads in UTC, and a filter the provider supports finds it by its instant."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from protean import Aggregate
from protean.fields import FieldSpec, field
from protean.port.database import DatabaseCapabilities

NAIVE_NINE = datetime(2026, 1, 1, 9)
NINE_UTC = datetime(2026, 1, 1, 9, tzinfo=UTC)
ELEVEN_PLUS_TWO = datetime(2026, 1, 1, 11, tzinfo=timezone(timedelta(hours=2)))

# These providers store a collection as JSON and refuse item filters on it.
JSON_PROVIDERS = {"sqlite", "mysql", "mariadb", "mssql"}


class Appointment(Aggregate):
    at: datetime | None = None
    moment: datetime | None = field(
        choices=[datetime(2026, 1, 1, 9), datetime(2026, 1, 1, 17)], default=None
    )


class Log(Aggregate):
    ats: list[datetime] | None = None
    maybe_ats: list[datetime | None] | None = None
    aset: set[datetime] | None = None
    by_key: dict[str, datetime] | None = None
    sets = FieldSpec(list[set[datetime]], content_type=set[datetime], default=list)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Appointment)
    test_domain.register(Log)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
def test_loaded_values_equal_the_held_values_and_are_utc_aware(test_domain, db):
    # Requests ``db`` so the table exists before the row is added.
    repo = test_domain.repository_for(Appointment)
    appointment = Appointment(
        at=datetime(2026, 1, 1, 11, tzinfo=timezone(timedelta(hours=2))),
        moment=datetime(2026, 1, 1, 9),
    )
    held_at, held_moment = appointment.at, appointment.moment
    repo.add(appointment)

    loaded = repo.get(appointment.id)

    assert held_at == held_moment == datetime(2026, 1, 1, 9, tzinfo=UTC)
    assert loaded.at == held_at
    assert loaded.moment == held_moment
    assert loaded.at.utcoffset() == timedelta(0)
    assert loaded.moment.utcoffset() == timedelta(0)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
def test_set_items_and_dict_values_load_in_utc(test_domain, db):
    repo = test_domain.repository_for(Log)
    log = Log(aset={NAIVE_NINE}, by_key={"k": ELEVEN_PLUS_TWO}, sets=[{NAIVE_NINE}])
    repo.add(log)

    loaded = repo.get(log.id)

    [item], [[nested]] = loaded.aset, loaded.sets
    for value in (item, nested, loaded.by_key["k"]):
        assert value == NINE_UTC
        assert value.utcoffset() == timedelta(0)


def _provider(test_domain):
    return test_domain.config["databases"]["default"]["provider"]


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
@pytest.mark.parametrize(
    ("name", "container"), [("ats", list), ("maybe_ats", list), ("aset", set)]
)
class TestCollectionFilters:
    @pytest.fixture
    def saved_id(self, test_domain, db, name, container):
        repo = test_domain.repository_for(Log)
        log = Log(**{name: container([NAIVE_NINE])})
        repo.add(log)
        repo.add(Log(**{name: container([datetime(2026, 1, 1, 10)])}))
        return log.id

    @pytest.mark.parametrize("value", [NAIVE_NINE, ELEVEN_PLUS_TWO])
    def test_exact_and_in_find_the_row(
        self, test_domain, saved_id, name, container, value
    ):
        if _provider(test_domain) == "elasticsearch":
            pytest.skip("Elasticsearch refuses `exact` on a list or set field")
        query = test_domain.repository_for(Log)._dao.query
        collection = container([value])

        exact = query.filter(**{name: collection}).all().items
        within = query.filter(**{f"{name}__in": [collection]}).all().items

        assert [log.id for log in exact] == [saved_id]
        assert [log.id for log in within] == [saved_id]

    @pytest.mark.parametrize("value", [NAIVE_NINE, ELEVEN_PLUS_TWO])
    def test_contains_finds_the_row_where_item_filters_run(
        self, test_domain, saved_id, name, container, value
    ):
        query = test_domain.repository_for(Log)._dao.query
        query = query.filter(**{f"{name}__contains": [value]})

        if _provider(test_domain) in JSON_PROVIDERS:
            with pytest.raises(NotImplementedError):
                query.all()
            return
        assert [log.id for log in query.all().items] == [saved_id]


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
def test_a_dict_filter_reads_a_naive_datetime_as_utc(test_domain, db):
    provider = _provider(test_domain)
    if provider == "elasticsearch":
        pytest.skip("A dict filter on Elasticsearch is not covered here")
    repo = test_domain.repository_for(Log)
    log = Log(by_key={"k": NAIVE_NINE})
    repo.add(log)
    repo.add(Log(by_key={"k": datetime(2026, 1, 1, 10)}))

    for value in (NAIVE_NINE, ELEVEN_PLUS_TWO):
        for criteria in ({"by_key": {"k": value}}, {"by_key__in": [{"k": value}]}):
            query = repo._dao.query.filter(**criteria)
            if provider == "postgresql":
                with pytest.raises(NotImplementedError, match="on `by_key`"):
                    query.all()
            else:
                assert [item.id for item in query.all().items] == [log.id]
