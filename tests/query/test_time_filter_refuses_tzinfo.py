"""A filter or an update on a ``datetime.time`` field refuses a time with a ``tzinfo``."""

import copy
from datetime import UTC, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from protean import Aggregate, ValueObject
from protean.exceptions import ValidationError
from protean.fields import field
from protean.utils.query import F, Q

MESSAGE = (
    "A `time` field takes a time with no `tzinfo` or UTC offset. Pass a naive "
    "`time`, and keep the time zone in a field of its own"
)
NINE = time(9)
AWARE = time(9, tzinfo=UTC)
AWARE_TIMES = [
    pytest.param(AWARE, id="utc"),
    pytest.param(time(9, tzinfo=timezone(timedelta(hours=1))), id="fixed-offset"),
    pytest.param(time(9, tzinfo=ZoneInfo("Europe/Paris")), id="named-zone"),
]


class Window(ValueObject):
    opens: time


class Desk(Aggregate):
    name: str
    opens: time | None = None
    closes: time | None = field(default=None, choices=[time(17), time(18)])
    breaks: list[time] = field(default_factory=list)
    window: Window | None = None
    checked_at: datetime | None = None


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(Window)
    test_domain.register(Desk)
    test_domain.init(traverse=False)


@pytest.fixture
def dao(test_domain):
    repo = test_domain.repository_for(Desk)
    repo.add(
        Desk(
            name="early",
            opens=time(8),
            closes=time(17),
            breaks=[time(10), time(12)],
            window=Window(opens=time(8)),
            checked_at=datetime(2026, 1, 1, 9, tzinfo=UTC),
        )
    )
    repo.add(
        Desk(name="late", opens=time(10), closes=time(18), window=Window(opens=NINE))
    )
    repo.add(Desk(name="shut"))
    return repo._dao


def names(query):
    return {desk.name for desk in query.all().items}


def refused(name, call):
    """Assert that ``call`` raises the aware time error keyed on ``name``."""
    with pytest.raises(ValidationError) as exc:
        call()
    assert exc.value.messages == {name: [MESSAGE]}


# ``filter()`` raises before the query is evaluated, so these tests never call
# ``all()``.
class TestFilterRefusesAnAwareTime:
    @pytest.mark.parametrize("aware", AWARE_TIMES)
    @pytest.mark.parametrize(
        ("lookup", "wrap"),
        [
            ("opens", lambda v: v),
            ("opens__exact", lambda v: v),
            ("opens__gt", lambda v: v),
            ("opens__gte", lambda v: v),
            ("opens__lt", lambda v: v),
            ("opens__lte", lambda v: v),
            ("opens__in", lambda v: [time(8), v]),
            ("opens__in", lambda v: (time(8), v)),
            ("opens__in", lambda v: {time(8), v}),
        ],
    )
    def test_each_lookup(self, dao, lookup, wrap, aware):
        condition = {lookup: wrap(aware)}

        refused("opens", lambda: dao.query.filter(**condition))
        refused("opens", lambda: dao.query.exclude(**condition))
        refused("opens", lambda: dao.query.filter(Q(**condition)))

    @pytest.mark.parametrize(
        "criteria",
        [
            ~Q(opens=AWARE),
            Q(name="early") | Q(opens__lt=AWARE),
            Q(name="early") & ~(Q(name="late") | Q(opens__gt=AWARE)),
        ],
    )
    def test_a_negated_or_nested_q(self, dao, criteria):
        before = copy.deepcopy(criteria)

        refused("opens", lambda: dao.query.filter(criteria))
        assert criteria == before

    def test_a_field_with_choices(self, dao):
        paris = time(17, tzinfo=ZoneInfo("Europe/Paris"))

        refused("closes", lambda: dao.query.filter(closes=paris))

    def test_a_value_object_column_is_named(self, dao):
        refused("window_opens", lambda: dao.query.filter(window_opens__lt=AWARE))

    @pytest.mark.parametrize("lookup", ["any", "overlap", "contains"])
    def test_a_list_lookup(self, dao, lookup):
        value = AWARE if lookup == "any" else [time(10), AWARE]

        refused("breaks", lambda: dao.query.filter(**{f"breaks__{lookup}": value}))

    def test_find_by(self, dao):
        refused("opens", lambda: dao.find_by(opens=AWARE))


class TestWritesRefuseAnAwareTime:
    def test_update_all_changes_no_row(self, dao):
        refused("opens", lambda: dao.update_all(Q(name="early"), {"opens": AWARE}))

        assert dao.find_by(name="early").opens == time(8)

    def test_update_all_refuses_an_aware_item(self, dao):
        refused("breaks", lambda: dao.update_all(Q(name="early"), {"breaks": [AWARE]}))

        assert dao.find_by(name="early").breaks == [time(10), time(12)]

    def test_update_all_refuses_an_aware_time_in_its_criteria(self, dao):
        refused("opens", lambda: dao.update_all(Q(opens__lt=AWARE), {"name": "x"}))

        assert names(dao.query) == {"early", "late", "shut"}

    def test_delete_all_deletes_no_row(self, dao):
        refused("opens", lambda: dao.delete_all(Q(opens__lt=AWARE)))

        assert names(dao.query) == {"early", "late", "shut"}

    def test_claim_changes_no_row(self, dao):
        refused("opens", lambda: dao.claim(Q(name="early"), {"opens": AWARE}, limit=1))

        assert dao.find_by(name="early").opens == time(8)


class TestOtherValuesPass:
    @pytest.mark.parametrize(
        ("condition", "matched"),
        [
            ({"opens": time(8)}, {"early"}),
            ({"opens__gt": NINE}, {"late"}),
            ({"opens__gte": time(10)}, {"late"}),
            ({"opens__lt": NINE}, {"early"}),
            ({"opens__lte": time(8)}, {"early"}),
            ({"opens__in": [time(8), time(10)]}, {"early", "late"}),
            ({"closes": time(18)}, {"late"}),
            ({"window_opens": NINE}, {"late"}),
            ({"breaks__any": time(12)}, {"early"}),
            ({"breaks__contains": [time(10)]}, {"early"}),
            # A filter by ``None`` matches no row.
            ({"opens": None}, set()),
            ({"opens": F("window_opens")}, {"early"}),
        ],
    )
    def test_a_filter_matches(self, dao, condition, matched):
        assert names(dao.query.filter(**condition)) == matched

    def test_an_aware_datetime_filters_a_datetime_field(self, dao):
        in_paris = datetime(2026, 1, 1, 10, tzinfo=ZoneInfo("Europe/Paris"))

        assert names(dao.query.filter(checked_at=in_paris)) == {"early"}

    def test_update_all_writes_a_naive_time(self, dao):
        assert dao.update_all(Q(name="early"), {"opens": time(7, 30)}) == 1

        assert dao.find_by(name="early").opens == time(7, 30)
