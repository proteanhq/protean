"""A ``DateTime`` field holds every value as a UTC-aware datetime, a naive one read as UTC."""

from collections import deque
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from enum import Enum, StrEnum

import pytest
from pydantic import TypeAdapter

from protean import Aggregate
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Date, DateTime, List
from protean.ir.builder import IRBuilder
from protean.utils.reflection import fields

NINE_UTC = datetime(2026, 1, 1, 9, tzinfo=UTC)
NAIVE_NINE = datetime(2026, 1, 1, 9)
ELEVEN_PLUS_TWO = datetime(2026, 1, 1, 11, tzinfo=timezone(timedelta(hours=2)))


class _Moments(Enum):
    MORNING = datetime(2026, 1, 1, 9)


class _IsoMoments(StrEnum):
    MORNING = "2026-01-01T09:00:00"


class _NoOffset(tzinfo):
    """A tzinfo that knows no offset, so a datetime that carries it is naive."""

    def utcoffset(self, dt):
        return None

    def dst(self, dt):
        return None


class Meeting(Aggregate):
    at = DateTime()
    moment = DateTime(choices=[datetime(2026, 1, 1, 9)])
    slot = DateTime(choices=(datetime(2026, 1, 1, 9),), required=True)
    named = DateTime(choices=_Moments)
    booked = DateTime(choices={datetime(2026, 1, 1, 9)})
    keyed = DateTime(choices={datetime(2026, 1, 1, 9): "morning"}.keys())
    default_at = DateTime(default=datetime(2026, 1, 1, 9))
    slots = List(content_type=DateTime())
    weeks = List(content_type=List(content_type=DateTime()))
    picked = List(content_type=DateTime(choices=[datetime(2026, 1, 1, 9)]))
    picked_weeks = List(
        content_type=List(content_type=DateTime(choices=[datetime(2026, 1, 1, 9)]))
    )
    day = Date(choices=[date(2026, 1, 1)])


class Bare(Aggregate):
    at: datetime
    maybe: datetime | None = None
    moments: list[datetime] | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Meeting)
    test_domain.register(Bare)
    test_domain.init(traverse=False)


def _meeting(**values):
    return Meeting(slot=NAIVE_NINE, **values)


class TestScalarValues:
    def test_naive_value_is_read_as_utc(self):
        at = _meeting(at=NAIVE_NINE).at

        assert at == NINE_UTC
        assert at.tzinfo is UTC

    def test_aware_value_is_converted_to_utc(self):
        at = _meeting(at=ELEVEN_PLUS_TWO).at

        assert at == NINE_UTC
        assert at.tzinfo is UTC
        assert at.hour == 9

    def test_timestamp_is_held_with_stdlib_utc(self):
        meeting = _meeting(at=0, slots=[0])

        assert meeting.at == datetime(1970, 1, 1, tzinfo=UTC)
        assert meeting.at.tzinfo is UTC
        assert meeting.slots[0].tzinfo is UTC

    def test_tzinfo_without_an_offset_is_read_as_utc(self):
        at = _meeting(at=datetime(2026, 1, 1, 9, tzinfo=_NoOffset())).at

        assert at == NINE_UTC
        assert at.tzinfo is UTC

    def test_value_outside_the_range_in_utc_raises_on_the_field(self):
        latest = datetime.max.replace(tzinfo=timezone(timedelta(hours=-2)))

        with pytest.raises(ValidationError) as exc:
            _meeting(at=latest)

        assert "at" in exc.value.messages

    def test_none_stays_none(self):
        assert _meeting(at=None).at is None

    def test_naive_default_is_read_as_utc(self):
        default_at = _meeting().default_at

        assert default_at == NINE_UTC
        assert default_at.tzinfo is UTC


class TestChoices:
    @pytest.mark.parametrize(
        "value",
        [NAIVE_NINE, NINE_UTC, ELEVEN_PLUS_TWO, "2026-01-01T09:00:00"],
    )
    def test_the_same_instant_passes_the_choice_check(self, value):
        meeting = _meeting(moment=value)

        assert meeting.moment == NINE_UTC
        assert meeting.moment.tzinfo is UTC

    def test_another_instant_raises_on_the_field(self):
        with pytest.raises(ValidationError) as exc:
            _meeting(moment=datetime(2026, 1, 1, 10, tzinfo=UTC))

        assert "moment" in exc.value.messages

    def test_required_tuple_choice_reads_an_offset_string_as_utc(self):
        meeting = Meeting(slot="2026-01-01T11:00:00+02:00")

        assert meeting.slot == NINE_UTC
        assert meeting.slot.tzinfo is UTC

    def test_set_choice_reads_a_naive_choice_as_utc(self):
        for value in (ELEVEN_PLUS_TWO, NAIVE_NINE):
            booked = _meeting(booked=value).booked

            assert booked == NINE_UTC
            assert booked.tzinfo is UTC

    def test_dict_keys_choice_reads_a_naive_choice_as_utc(self):
        for value in (ELEVEN_PLUS_TWO, NAIVE_NINE):
            keyed = _meeting(keyed=value).keyed

            assert keyed == NINE_UTC
            assert keyed.tzinfo is UTC

    def test_a_string_enum_choice_fails_at_class_creation(self):
        with pytest.raises(IncorrectUsageError, match="`iso`.*of type `str`"):

            class IsoMeeting(Aggregate):
                iso = DateTime(choices=_IsoMoments)

    def test_a_spec_outside_a_class_keeps_string_choices_unparsed(self):
        adapter = TypeAdapter(DateTime(choices=_IsoMoments).resolve_annotated())

        assert adapter.validate_python("2026-01-01T09:00:00") == "2026-01-01T09:00:00"

    def test_optional_choice_field_accepts_none(self):
        assert _meeting(moment=None).moment is None

    def test_enum_choice_compares_as_utc(self):
        named = _meeting(named=ELEVEN_PLUS_TWO).named

        assert named == NINE_UTC
        assert named.tzinfo is UTC

        with pytest.raises(ValidationError) as exc:
            _meeting(named=datetime(2026, 1, 1, 10, tzinfo=UTC))

        assert "named" in exc.value.messages


class TestDeclaredChoices:
    def test_spec_holds_each_choice_as_utc_aware(self):
        spec = DateTime(choices=[NAIVE_NINE])

        assert spec.choices == [NINE_UTC]
        assert spec.choices[0].tzinfo is UTC

    def test_spec_keeps_a_tuple_of_choices_a_tuple(self):
        spec = DateTime(choices=(NAIVE_NINE, ELEVEN_PLUS_TWO))

        assert spec.choices == (NINE_UTC, NINE_UTC)
        assert [choice.tzinfo for choice in spec.choices] == [UTC, UTC]

    def test_spec_keeps_a_frozenset_of_choices_a_frozenset(self):
        spec = DateTime(choices=frozenset({NAIVE_NINE}))

        assert spec.choices == frozenset({NINE_UTC})
        assert [choice.tzinfo for choice in spec.choices] == [UTC]

    @pytest.mark.parametrize(
        "choices",
        [
            {NAIVE_NINE: "morning"},
            {NAIVE_NINE: "morning"}.keys(),
            (choice for choice in [NAIVE_NINE]),
        ],
        ids=["dict", "dict-keys", "generator"],
    )
    def test_spec_holds_other_iterables_as_a_tuple_in_utc(self, choices):
        spec = DateTime(choices=choices)

        assert spec.choices == (NINE_UTC,)
        assert spec.choices[0].tzinfo is UTC

    def test_json_schema_lists_the_choice_in_utc(self):
        schema = Meeting.model_json_schema()["properties"]["moment"]
        consts = [entry.get("const") for entry in schema["anyOf"]]

        assert "2026-01-01T09:00:00Z" in consts

    def test_ir_lists_the_choice_in_utc(self, test_domain):
        ir = IRBuilder(test_domain).build()
        cluster = next(
            c for c in ir["clusters"].values() if c["aggregate"]["name"] == "Meeting"
        )
        meeting = cluster["aggregate"]["fields"]

        assert meeting["moment"]["choices"] == ["2026-01-01T09:00:00+00:00"]
        assert meeting["named"]["choices"] == ["2026-01-01T09:00:00+00:00"]

    def test_resolved_field_has_no_choices_attribute(self):
        assert not hasattr(fields(Meeting)["moment"], "choices")


class TestListValues:
    def test_elements_are_held_in_utc(self):
        slots = _meeting(slots=[NAIVE_NINE, ELEVEN_PLUS_TWO]).slots

        assert slots == [NINE_UTC, NINE_UTC]
        assert [slot.tzinfo for slot in slots] == [UTC, UTC]

    def test_nested_elements_are_held_in_utc(self):
        weeks = _meeting(weeks=[[NAIVE_NINE], [ELEVEN_PLUS_TWO]]).weeks

        assert weeks == [[NINE_UTC], [NINE_UTC]]
        assert [day.tzinfo for week in weeks for day in week] == [UTC, UTC]

    def test_optional_list_annotation_holds_utc_and_keeps_none(self):
        assert Bare(at=NAIVE_NINE).moments is None
        assert Bare(at=NAIVE_NINE, moments=[NAIVE_NINE]).moments == [NINE_UTC]

    def test_elements_with_choices_compare_as_utc(self):
        picked = _meeting(picked=[NAIVE_NINE, "2026-01-01T11:00:00+02:00"]).picked

        assert picked == [NINE_UTC, NINE_UTC]
        assert [item.tzinfo for item in picked] == [UTC, UTC]

    def test_tuple_elements_with_choices_compare_as_utc(self):
        picked = _meeting(picked=(NAIVE_NINE, ELEVEN_PLUS_TWO)).picked

        assert picked == [NINE_UTC, NINE_UTC]
        assert [item.tzinfo for item in picked] == [UTC, UTC]

    @pytest.mark.parametrize(
        "value",
        [
            pytest.param(lambda: deque([NAIVE_NINE, ELEVEN_PLUS_TWO]), id="deque"),
            pytest.param(lambda: {NAIVE_NINE}, id="set"),
            pytest.param(lambda: (d for d in [NAIVE_NINE]), id="generator"),
        ],
    )
    def test_iterable_elements_with_choices_compare_as_utc(self, value):
        picked = _meeting(picked=value()).picked

        assert set(picked) == {NINE_UTC}
        assert {item.tzinfo for item in picked} == {UTC}

    def test_nested_deque_elements_with_choices_compare_as_utc(self):
        picked_weeks = _meeting(picked_weeks=[deque([NAIVE_NINE])]).picked_weeks

        assert picked_weeks == [[NINE_UTC]]
        assert picked_weeks[0][0].tzinfo is UTC

    def test_nested_timestamps_are_held_with_stdlib_utc(self):
        weeks = _meeting(weeks=[[0]]).weeks

        assert weeks == [[datetime(1970, 1, 1, tzinfo=UTC)]]
        assert weeks[0][0].tzinfo is UTC

    def test_nested_elements_with_choices_read_an_offset_string_as_utc(self):
        picked_weeks = _meeting(
            picked_weeks=[["2026-01-01T11:00:00+02:00"], [NAIVE_NINE]]
        ).picked_weeks

        assert picked_weeks == [[NINE_UTC], [NINE_UTC]]
        assert [day.tzinfo for week in picked_weeks for day in week] == [UTC, UTC]

    def test_element_outside_the_choices_raises_on_the_field(self):
        with pytest.raises(ValidationError) as exc:
            _meeting(picked=[datetime(2026, 1, 1, 10)])

        assert "picked" in exc.value.messages


class TestBareAnnotation:
    def test_naive_and_offset_values_are_held_in_utc(self):
        bare = Bare(at=NAIVE_NINE, maybe=ELEVEN_PLUS_TWO)

        assert bare.at == NINE_UTC
        assert bare.at.tzinfo is UTC
        assert bare.maybe == NINE_UTC
        assert bare.maybe.tzinfo is UTC

    def test_optional_annotation_keeps_none(self):
        assert Bare(at=NAIVE_NINE).maybe is None


class TestDateField:
    def test_date_value_and_choices_are_unchanged(self):
        assert Date(choices=[date(2026, 1, 1)]).choices == [date(2026, 1, 1)]

        day = _meeting(day=date(2026, 1, 1)).day

        assert day == date(2026, 1, 1)
        assert type(day) is date
