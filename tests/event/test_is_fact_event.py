from datetime import UTC, date, datetime, timedelta, timezone
from enum import Enum
from typing import Annotated, Literal

import pytest

from protean import Aggregate, Entity, Event, ValueObject
from protean.core.aggregate import element_to_fact_event
from protean.exceptions import ValidationError
from protean.fields import FieldSpec, computed, field, timestamp
from protean.fields.embedded import embedded_value_object_cls
from protean.utils.eventing import MessageEnvelope
from protean.utils.reflection import fields


class University(Aggregate, fact_events=True):
    name: str | None = field(max_length=50, default=None)


class UniversityRegistered(Event, part_of=University):
    name: str | None = field(max_length=50, default=None)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(University)
    test_domain.register(UniversityRegistered)
    test_domain.init(traverse=False)


class TestIsFactEventMetaOption:
    def test_base_event_is_fact_event_defaults_to_false(self):
        assert UniversityRegistered.meta_.is_fact_event is False

    def test_generated_fact_event_has_is_fact_event_true(self, test_domain):
        registry = test_domain.registry
        event_records = registry._elements["EVENT"]
        fact_events = [r for r in event_records.values() if r.cls.meta_.is_fact_event]
        assert len(fact_events) >= 1

    def test_fact_event_is_subclass_of_base_event(self):
        fact_cls = element_to_fact_event(University)
        assert issubclass(fact_cls, Event)

    def test_fact_event_name_convention_preserved(self):
        # The `FactEvent` suffix stays for readability.
        fact_cls = element_to_fact_event(University)
        assert fact_cls.__name__ == "UniversityFactEvent"


class TestIsFactEventInEventSourcing:
    """Test that fact events behave correctly during ES aggregate operations."""

    def test_fact_event_on_persistence(self, test_domain):
        user = University(name="MIT")
        test_domain.repository_for(University).add(user)

        messages = test_domain.event_store.read(f"test::university-fact-{user.id}")
        assert len(messages) == 1

        event = messages[0].to_domain_object()
        assert event.__class__.meta_.is_fact_event is True
        assert event.name == "MIT"


class TestIsFactEventInVersionDetermination:
    def test_fact_event_expected_version_is_none(self, test_domain):
        from protean.utils.eventing import Message

        user = University(name="MIT")
        test_domain.repository_for(University).add(user)

        messages = test_domain.event_store.read(f"test::university-fact-{user.id}")
        event = messages[0].to_domain_object()

        result = Message._determine_expected_version(event)
        assert result is None

    def test_regular_event_expected_version_is_set(self, test_domain):
        from protean.utils.eventing import Message

        user = University(name="MIT")
        user.raise_(UniversityRegistered(name="MIT"))
        test_domain.repository_for(University).add(user)

        messages = test_domain.event_store.read(f"test::university-{user.id}")
        for msg in messages:
            event = msg.to_domain_object()
            if not event.__class__.meta_.is_fact_event:
                result = Message._determine_expected_version(event)
                assert result is not None
                break


NAIVE = datetime(2024, 1, 2, 3, 4, 5)
IN_UTC = datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)
AT_OFFSET = datetime(2024, 1, 2, 8, 34, 5, tzinfo=timezone(timedelta(hours=5.5)))
TEXT = "2024-01-02T03:04:05"


type OffsetChoice = Annotated[datetime, field(choices=[AT_OFFSET])]


class Phase(Enum):
    OPENED = AT_OFFSET


class Span(ValueObject):
    starts: datetime

    @computed
    def ends(self) -> datetime:
        return self.starts + timedelta(hours=1)


class Badge(Entity, part_of="Visit"):
    issued: datetime


class Stop(Entity, part_of="Visit"):
    reached: datetime


class PlainTimes:
    noted: datetime | None = None


class Visit(PlainTimes, Aggregate, fact_events=True):
    at: datetime | None = None
    moments: list[datetime] = field(default_factory=list)
    seen: set[datetime] = field(default_factory=set)
    named: dict[str, datetime] = field(default_factory=dict)
    maybe_moments: list[datetime | None] = field(default_factory=list)
    maybe_seen: set[datetime | None] = field(default_factory=set)
    maybe_named: dict[str, datetime | None] = field(default_factory=dict)
    pair: set[datetime] | None = field(default=None, min_length=2)
    rounds = FieldSpec(list[set[datetime]], default=list)
    checked_at: datetime | None = field(unique=True, default=None)
    opened_at: datetime = timestamp(on="create")
    phases = FieldSpec(
        list[Literal[AT_OFFSET]],
        content_type=FieldSpec(str, field_kind="status", choices=Phase),
        default=list,
    )
    choices: list[OffsetChoice] = field(default_factory=list)
    naive_choices = FieldSpec(list[Literal[NAIVE] | None], default=list)
    offset_choices = FieldSpec(list[Literal[AT_OFFSET] | None], default=list)
    span: Span | None = None
    badge: Badge | None = None
    stops: list[Stop] = field(default_factory=list)


class Loan(Aggregate, fact_events=True):
    title: str

    @computed
    def naive_due(self) -> datetime:
        return NAIVE

    @computed
    def offset_due(self) -> datetime:
        return AT_OFFSET

    @computed
    def reminders(self) -> list[datetime]:
        return [NAIVE, AT_OFFSET]


class Pass(Aggregate, fact_events=True):
    title: str

    @computed
    def expires(self) -> datetime:
        return datetime(9999, 12, 31, 23, 59, 59, tzinfo=timezone(timedelta(hours=-5)))


@pytest.fixture
def visit_fact(test_domain):
    test_domain.register(Span)
    test_domain.register(Visit)
    test_domain.register(Badge)
    test_domain.register(Stop)
    test_domain.init(traverse=False)
    return Visit._fact_event_cls


def _assert_in_utc(value):
    # ``==`` between aware values ignores the offset.
    assert value == IN_UTC
    assert value.utcoffset() == timedelta(0)


def _held_class(fact_cls, name):
    """Return the value object class that the fact event class holds for a field."""
    field_obj = fields(fact_cls)[name]
    return field_obj.content_type or embedded_value_object_cls(field_obj)


class TestDatetimesInUTC:
    @pytest.mark.parametrize("value", [NAIVE, AT_OFFSET, TEXT])
    def test_each_field_shape_holds_utc(self, visit_fact, value):
        fact = visit_fact(
            id="1",
            at=value,
            moments=[value],
            seen={value},
            named={"a": value},
            rounds=[[value]],
            checked_at=value,
            opened_at=value,
        )

        [seen] = fact.seen
        [moment] = fact.moments
        [[in_round]] = fact.rounds
        for held in (
            fact.at,
            moment,
            seen,
            in_round,
            fact.named["a"],
            fact.checked_at,
            fact.opened_at,
        ):
            _assert_in_utc(held)

    @pytest.mark.parametrize("value", [NAIVE, AT_OFFSET])
    def test_items_that_accept_none_hold_utc_and_keep_none(self, visit_fact, value):
        fact = visit_fact(
            id="1",
            maybe_moments=[value, None],
            maybe_seen={value, None},
            maybe_named={"a": value, "b": None},
        )

        [moment, no_moment] = fact.maybe_moments
        assert no_moment is None
        assert None in fact.maybe_seen
        [seen] = fact.maybe_seen - {None}
        assert fact.maybe_named["b"] is None
        for held in (moment, seen, fact.maybe_named["a"]):
            _assert_in_utc(held)

    def test_unset_optional_fields_stay_none(self, visit_fact):
        fact = visit_fact(id="1", at=None, checked_at=None, opened_at=None)

        assert (fact.at, fact.checked_at, fact.opened_at) == (None, None, None)

    def test_text_with_seconds_in_the_offset_holds_utc(self, visit_fact):
        text = "1900-01-01T10:00:00+05:53:28"

        fact = visit_fact(id="1", at=text, named={"a": text}, maybe_moments=[text])

        for held in (fact.at, fact.named["a"], fact.maybe_moments[0]):
            assert held == datetime(1900, 1, 1, 4, 6, 32, tzinfo=UTC)
            assert held.utcoffset() == timedelta(0)

    def test_children_hold_utc(self, visit_fact):
        badge_cls = _held_class(visit_fact, "badge")
        stop_cls = _held_class(visit_fact, "stops")

        fact = visit_fact(
            id="1",
            badge=badge_cls(id="b", issued=NAIVE),
            stops=[stop_cls(id="s", reached=NAIVE)],
        )

        _assert_in_utc(fact.badge.issued)
        [stop] = fact.stops
        _assert_in_utc(stop.reached)

    def test_a_projected_computed_field_holds_utc(self, visit_fact):
        span_cls = _held_class(visit_fact, "span")
        assert span_cls is not Span

        span = visit_fact(id="1", span=span_cls(starts=NAIVE, ends=NAIVE)).span

        _assert_in_utc(span.starts)
        _assert_in_utc(span.ends)

    def test_a_raised_fact_event_holds_computed_datetimes_in_utc(self, test_domain):
        test_domain.register(Loan)
        test_domain.init(traverse=False)
        loan = Loan(title="Dune")
        test_domain.repository_for(Loan).add(loan)
        [message] = test_domain.event_store.read(f"test::loan-fact-{loan.id}")
        fact = message.to_domain_object()

        assert type(fact) is Loan._fact_event_cls
        assert loan.naive_due.tzinfo is None
        assert loan.offset_due.utcoffset() == timedelta(hours=5.5)
        [naive_reminder, offset_reminder] = fact.reminders
        for held in (
            fact.naive_due,
            fact.offset_due,
            naive_reminder,
            offset_reminder,
        ):
            _assert_in_utc(held)

    def test_a_save_fails_when_a_computed_datetime_is_outside_the_range_in_utc(
        self, test_domain
    ):
        test_domain.register(Pass)
        test_domain.init(traverse=False)
        repository = test_domain.repository_for(Pass)

        with pytest.raises(ValidationError) as exc:
            repository.add(Pass(title="Museum"))

        assert list(exc.value.messages) == ["expires"]
        assert repository.query.all().total == 0

    @pytest.mark.parametrize(
        ("name", "value"), [("naive_choices", NAIVE), ("offset_choices", AT_OFFSET)]
    )
    def test_a_raised_fact_event_keeps_choices_that_skip_the_rule(
        self, test_domain, visit_fact, name, value
    ):
        visit = Visit(**{name: [value, None]})
        test_domain.repository_for(Visit).add(visit)

        [message] = test_domain.event_store.read(f"test::visit-fact-{visit.id}")
        fact = message.to_domain_object()

        assert type(fact) is visit_fact
        [held, no_choice] = getattr(fact, name)
        assert no_choice is None
        assert held == value
        assert held.utcoffset() == value.utcoffset()

    def test_a_copy_of_choices_that_skip_the_rule_refuses_a_naive_value(
        self, visit_fact
    ):
        for build in (Visit, visit_fact):
            with pytest.raises(ValidationError) as exc:
                build(id="1", offset_choices=[NAIVE])
            assert list(exc.value.messages) == ["offset_choices"]

    @pytest.mark.parametrize("name", ["phases", "choices"])
    def test_choice_items_hold_the_value_of_the_aggregate(self, visit_fact, name):
        values = {name: [AT_OFFSET]}

        [in_aggregate] = getattr(Visit(**values), name)
        [in_fact] = getattr(visit_fact(id="1", **values), name)

        _assert_in_utc(in_aggregate)
        _assert_in_utc(in_fact)

    @pytest.mark.parametrize(
        "pair",
        [
            [TEXT, "2024-01-02T08:34:05+05:30"],
            [date(2024, 1, 2), "2024-01-02T00:00:00"],
        ],
    )
    def test_equal_instants_in_a_set_count_once_toward_min_length(
        self, visit_fact, pair
    ):
        for build in (Visit, visit_fact):
            with pytest.raises(ValidationError) as exc:
                build(id="1", pair=pair)
            assert list(exc.value.messages) == ["pair"]

    def test_a_stored_payload_with_naive_text_reads_as_utc(
        self, test_domain, visit_fact
    ):
        visit = Visit(at=AT_OFFSET)
        test_domain.repository_for(Visit).add(visit)
        store = test_domain.event_store._adapter
        [raised] = store.get_stream_messages(f"test::visit-fact-{visit.id}")
        stream = "test::visit-fact-old"
        data = {**raised["data"], "at": TEXT}
        envelope = {
            **raised["metadata"]["envelope"],
            "checksum": MessageEnvelope.compute_checksum(data),
        }
        store.write_message(
            stream, raised["type"], data, {**raised["metadata"], "envelope": envelope}
        )

        [stored] = store.get_stream_messages(stream)
        assert stored["data"]["at"] == TEXT
        [message] = test_domain.event_store.read(stream)
        event = message.to_domain_object()

        assert type(event) is visit_fact
        _assert_in_utc(event.at)

    @pytest.mark.parametrize("value", [NAIVE, AT_OFFSET])
    def test_a_copy_of_a_bare_mixin_field_keeps_the_value(self, visit_fact, value):
        noted = visit_fact(id="1", noted=value).noted

        assert noted == value
        assert noted.utcoffset() == value.utcoffset()

    def test_a_copy_of_a_bare_mixin_field_reads_seconds_in_the_offset(self, visit_fact):
        noted = visit_fact(id="1", noted="1900-01-01T10:00:00+05:53:28").noted

        assert noted.replace(tzinfo=None) == datetime(1900, 1, 1, 10)
        assert noted.utcoffset() == timedelta(hours=5, minutes=53, seconds=28)

    def test_text_that_is_no_datetime_raises_on_the_field(self, visit_fact):
        with pytest.raises(ValidationError) as exc:
            visit_fact(id="1", at="hello")

        assert list(exc.value.messages) == ["at"]

    def test_a_value_outside_the_range_in_utc_raises_on_the_field(self, visit_fact):
        with pytest.raises(ValidationError) as exc:
            visit_fact(id="1", at="9999-12-31T23:59:59-05:00")

        assert list(exc.value.messages) == ["at"]
        assert "outside the supported datetime range" in exc.value.messages["at"][0]
