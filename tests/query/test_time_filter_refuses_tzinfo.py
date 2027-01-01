"""A filter or an update on a ``datetime.time`` field refuses a time with a ``tzinfo``."""

import copy
from collections import deque
from datetime import UTC, datetime, time, timedelta, timezone
from enum import Enum
from types import MappingProxyType
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from protean import Aggregate, ValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import FieldSpec, field
from protean.utils.query import F, Q

MESSAGE = (
    "A `time` field takes a time with no `tzinfo` or UTC offset. Pass a naive "
    "`time`, and keep the time zone in a field of its own"
)
NUMBER_MESSAGE = "A `time` field takes a `time` or ISO 8601 text, not a number"
NINE = time(9)
AWARE = time(9, tzinfo=UTC)
AWARE_TIMES = [
    pytest.param(AWARE, id="utc"),
    pytest.param(time(9, tzinfo=timezone(timedelta(hours=1))), id="fixed-offset"),
    pytest.param(time(9, tzinfo=ZoneInfo("Europe/Paris")), id="named-zone"),
]


class Opening(Enum):
    MORNING = time(7)
    AWARE = time(9, tzinfo=UTC)


type ClockTime = time


class CheckedMixin:
    checked: time | None = None


class Window(ValueObject):
    opens: time


class Desk(CheckedMixin, Aggregate):
    name: str
    opens: time | None = None
    closes: time | None = field(default=None, choices=[time(17), time(18)])
    breaks: list[time] = field(default_factory=list)
    alarms: set[time | None] | None = None
    window: Window | None = None
    checked_at: datetime | None = None
    named: dict[str, time] | None = None
    notes: dict[str, Any] | None = None
    aliased: list[ClockTime] = field(default_factory=list)
    # An annotation refuses a list of lists, and ``FieldSpec`` accepts one.
    nested = FieldSpec(
        list[list[time]], content_type=FieldSpec(list[time]), default=list
    )
    grid = FieldSpec(list[list[int]], content_type=FieldSpec(list[int]), default=list)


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


def refused(name, call, message=MESSAGE):
    """Assert that ``call`` raises ``message`` keyed on ``name``."""
    with pytest.raises(ValidationError) as exc:
        call()
    assert exc.value.messages == {name: [message]}


class RecordingAdapter:
    """Passes each call to the adapter it wraps, and records the name of each method called."""

    def __init__(self, adapter):
        self._wrapped = adapter
        self.calls = []

    def __getattr__(self, name):
        self.calls.append(name)
        return getattr(self._wrapped, name)


# ``filter()`` raises before the query is evaluated, so the tests that call it
# never call ``all()``.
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
        refused("window__opens", lambda: dao.query.filter(window__opens__lt=AWARE))

    @pytest.mark.parametrize("lookup", ["any", "overlap", "contains"])
    def test_a_list_lookup(self, dao, lookup):
        value = AWARE if lookup == "any" else [time(10), AWARE]

        refused("breaks", lambda: dao.query.filter(**{f"breaks__{lookup}": value}))

    def test_an_enum_member(self, dao):
        refused("opens", lambda: dao.query.filter(opens=Opening.AWARE))

    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("aliased", [AWARE]),
            ("nested", [[AWARE]]),
            ("named", {"mon": AWARE}),
            ("breaks", (NINE, AWARE)),
            ("alarms", {AWARE}),
            ("alarms", [Opening.AWARE]),
        ],
    )
    def test_a_time_inside_a_collection(self, dao, name, value):
        refused(name, lambda: dao.query.filter(**{name: value}))

    @pytest.mark.parametrize("name", ["breaks", "alarms"])
    def test_a_time_inside_a_member_of_an_in_list(self, dao, name):
        value = [[NINE], [AWARE]]

        refused(name, lambda: dao.query.filter(**{f"{name}__in": value}))

    @pytest.mark.parametrize("value", [deque([AWARE]), deque([Opening.AWARE])])
    def test_a_deque(self, dao, value):
        refused("opens", lambda: dao.query.filter(opens__in=value))
        with pytest.raises(IncorrectUsageError, match="compares the whole collection"):
            dao.query.filter(breaks=value)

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

    @pytest.mark.parametrize(
        ("name", "value", "message"),
        [
            ("opens", Opening.AWARE, MESSAGE),
            ("opens", "09:00:00Z", MESSAGE),
            ("opens", "09:00:00+00:00:30", MESSAGE),
            ("opens", 3600, NUMBER_MESSAGE),
            ("breaks", [Opening.AWARE], MESSAGE),
            ("breaks", deque([Opening.AWARE]), MESSAGE),
            ("breaks", {"mon": Opening.AWARE}.values(), MESSAGE),
            ("nested", [deque([Opening.AWARE])], MESSAGE),
            ("named", MappingProxyType({"mon": Opening.AWARE}), MESSAGE),
            ("breaks", ["09:00:00Z"], MESSAGE),
            ("breaks", ["09:00:00+00:00:30"], MESSAGE),
            ("breaks", "09:00:00+00:00:30", MESSAGE),
            ("alarms", {NINE, "09:00:00Z"}, MESSAGE),
            ("breaks", [3600], NUMBER_MESSAGE),
            ("aliased", [AWARE], MESSAGE),
            ("nested", [[AWARE]], MESSAGE),
            ("named", {"mon": AWARE}, MESSAGE),
            ("window__opens", AWARE, MESSAGE),
            ("window__opens", "09:00:00Z", MESSAGE),
            # The value does not have the shape of the field.
            ("breaks", AWARE, MESSAGE),
            ("breaks", "09:00:00Z", MESSAGE),
            ("breaks", 3600, NUMBER_MESSAGE),
            ("breaks", {"mon": AWARE}, MESSAGE),
            ("nested", [AWARE], MESSAGE),
            ("named", AWARE, MESSAGE),
            ("named", [3600], NUMBER_MESSAGE),
            ("opens", [AWARE], MESSAGE),
        ],
    )
    def test_each_value_the_field_refuses(self, dao, name, value, message):
        early = Q(name="early")
        before = dao.find_by(name="early").to_dict()

        refused(name, lambda: dao.update_all(early, {name: value}), message)
        refused(name, lambda: dao.claim(early, {name: value}, limit=1), message)

        assert dao.find_by(name="early").to_dict() == before

    @pytest.mark.parametrize(
        ("criteria", "values"),
        [(Q(name="early"), {"opens": AWARE}), (Q(opens=AWARE), {"name": "x"})],
    )
    def test_update_all_raises_before_the_adapter_runs_a_query(
        self, dao, monkeypatch, criteria, values
    ):
        adapter = RecordingAdapter(dao._adapter)
        monkeypatch.setattr(dao, "_adapter", adapter)

        refused("opens", lambda: dao.update_all(criteria, values))
        assert adapter.calls == ["claim_lock"]

        dao.update_all(Q(name="early"), {"opens": NINE})
        assert "update_all" in adapter.calls


class TestAFieldAnnotatedOnAPlainMixin:
    """A filter and an update accept an aware ``time``, as the field does."""

    def test_a_filter_matches(self, test_domain, dao):
        test_domain.repository_for(Desk).add(Desk(name="mixed", checked=AWARE))

        assert names(dao.query.filter(checked=AWARE)) == {"mixed"}

    def test_update_all_writes_the_value(self, dao):
        assert dao.update_all(Q(name="early"), {"checked": AWARE}) == 1

        assert dao.find_by(name="early").checked == AWARE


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
            ({"window__opens": NINE}, {"late"}),
            ({"breaks__any": time(12)}, {"early"}),
            ({"breaks__contains": [time(10)]}, {"early"}),
            ({"opens": F("window__opens")}, {"early"}),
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

    @pytest.mark.parametrize(
        ("name", "value", "held"),
        [
            ("opens", "07:30:00", time(7, 30)),
            ("opens", Opening.MORNING, time(7)),
            ("opens", None, None),
            ("breaks", ["07:30:00"], [time(7, 30)]),
            ("named", {"mon": time(7)}, {"mon": time(7)}),
        ],
    )
    def test_update_all_writes_what_the_field_holds(self, dao, name, value, held):
        assert dao.update_all(Q(name="early"), {name: value}) == 1

        assert getattr(dao.find_by(name="early"), name) == held

    def test_naive_text_is_stored_as_a_time(self, dao):
        dao.update_all(Q(name="early"), {"opens": "09:30:00"})

        assert names(dao.query.filter(opens=time(9, 30))) == {"early"}
        assert names(dao.query.filter(opens__lt=time(9, 45))) == {"early"}

    @pytest.mark.parametrize(
        ("value", "held"),
        [
            ({time(7), "09:00:00"}, {time(7), NINE}),
            (frozenset({"07:00:00", NINE}), {time(7), NINE}),
            ({Opening.MORNING, "09:00:00"}, {time(7), NINE}),
            ({NINE, "09:00:00"}, {NINE}),
            ({NINE, "07:00:00", None}, {time(7), NINE, None}),
        ],
    )
    def test_an_updated_set_matches_an_exact_filter(self, dao, value, held):
        dao.update_all(Q(name="early"), {"alarms": value})

        assert dao.find_by(name="early").alarms == held
        assert names(dao.query.filter(alarms=held)) == {"early"}

    def test_update_all_reads_the_items_of_a_deque(self, dao):
        dao.update_all(Q(name="early"), {"breaks": deque(["07:30:00"])})

        assert dao.find_by(name="early").breaks == [time(7, 30)]

    def test_a_claim_with_an_iterator_reaches_each_row_and_entity(self, dao):
        both = Q(name__in=["early", "late"])

        claimed = dao.claim(both, {"breaks": iter([NINE, "10:00:00"])}, limit=2)

        assert [desk.breaks for desk in claimed] == [[NINE, time(10)]] * 2
        assert [desk.breaks for desk in dao.query.filter(both).all().items] == [
            [NINE, time(10)]
        ] * 2

    @pytest.mark.parametrize(
        ("name", "value", "held"),
        [
            ("nested", lambda: [iter([NINE])], [[NINE]]),
            ("nested", lambda: iter([iter([NINE])]), [[NINE]]),
            ("nested", lambda: (iter([NINE]),), [[NINE]]),
            ("notes", lambda: {"at": iter(["a", "b"])}, {"at": ["a", "b"]}),
            ("notes", lambda: {"at": {"in": iter([1])}}, {"at": {"in": [1]}}),
            ("grid", lambda: [iter([1, 2])], [[1, 2]]),
        ],
    )
    def test_a_claim_with_a_nested_iterator_writes_what_it_returns(
        self, dao, name, value, held
    ):
        both = Q(name__in=["early", "late"])

        claimed = dao.claim(both, {name: value()}, limit=2)

        assert [getattr(desk, name) for desk in claimed] == [held] * 2
        stored = dao.query.filter(both).all().items
        assert [getattr(desk, name) for desk in stored] == [held] * 2

    def test_a_filter_on_a_dict_of_any_value(self, dao):
        assert names(dao.query.filter(notes={"at": AWARE})) == set()
