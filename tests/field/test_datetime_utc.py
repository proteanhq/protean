"""The UTC rule for ``datetime`` fields and for collections of ``datetime`` items, and the fields that skip it."""

from collections import deque
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from enum import Enum, StrEnum
from typing import Annotated, Literal

import pytest
from pydantic import BaseModel, ConfigDict, TypeAdapter

from protean import Aggregate, Entity, Event, ValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Date, DateTime, List, field
from protean.fields import ValueObject as ValueObjectField
from protean.ir.builder import IRBuilder
from protean.utils.query import Q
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
    at: datetime | None = None
    moment: datetime | None = field(choices=[datetime(2026, 1, 1, 9)], default=None)
    slot: datetime = field(choices=[datetime(2026, 1, 1, 9)])
    named = DateTime(choices=_Moments)
    booked = DateTime(choices={datetime(2026, 1, 1, 9)})
    keyed = DateTime(choices={datetime(2026, 1, 1, 9): "morning"}.keys())
    default_at: datetime = datetime(2026, 1, 1, 9)
    slots: list[datetime] = field(default_factory=list)
    weeks = List(content_type=List(content_type=DateTime()))
    picked = List(content_type=DateTime(choices=[datetime(2026, 1, 1, 9)]))
    picked_weeks = List(
        content_type=List(content_type=DateTime(choices=[datetime(2026, 1, 1, 9)]))
    )
    day: date | None = field(choices=[date(2026, 1, 1)], default=None)


class Bare(Aggregate):
    at: datetime
    maybe: datetime | None = None
    moments: list[datetime] | None = None


class PlainMixin:
    ats: list[datetime] | None = None
    aset: set[datetime] | None = None
    by_key: dict[str, datetime] | None = None


class PydanticMixin(BaseModel):
    ats: list[datetime] | None = None
    aset: set[datetime] | None = None
    by_key: dict[str, datetime] | None = None


class PlainMixed(PlainMixin, Aggregate):
    pass


class PydanticMixed(PydanticMixin, Aggregate):
    pass


class Rota(Aggregate):
    starts = List(content_type=Literal[datetime(2026, 1, 1, 9)] | None)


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


FIVE_THIRTY = timezone(timedelta(hours=5, minutes=30))

SHAPES = [
    pytest.param("ats", lambda v: [v], list, id="list"),
    pytest.param("aset", lambda v: {v}, list, id="set"),
    pytest.param("by_key", lambda v: {"k": v}, dict.values, id="dict"),
    pytest.param("maybe_ats", lambda v: [v], list, id="list-of-optional"),
    pytest.param("maybe_set", lambda v: {v}, list, id="set-of-optional"),
    pytest.param(
        "maybe_by_key", lambda v: {"k": v}, dict.values, id="dict-of-optional"
    ),
]


# A value, and the same instants at another offset.
NESTED = [
    pytest.param("sets", [{NAIVE_NINE}], [{ELEVEN_PLUS_TWO}], id="sets"),
    pytest.param("dicts", [{"k": NAIVE_NINE}], [{"k": ELEVEN_PLUS_TWO}], id="dicts"),
    pytest.param(
        "maybe_lists", [[NAIVE_NINE, None]], [[ELEVEN_PLUS_TWO, None]], id="lists"
    ),
]


class Hours(ValueObject):
    aset: set[datetime] | None = None
    by_key: dict[str, datetime] | None = None


type NineOClock = Annotated[datetime, field(choices=[NAIVE_NINE])]


class Account(Aggregate):
    ats: list[datetime] = field(default_factory=list)
    aset: set[datetime] = field(default_factory=set)
    by_key: dict[str, datetime] = field(default_factory=dict)
    maybe_ats: list[datetime | None] = field(default_factory=list)
    maybe_set: set[datetime | None] = field(default_factory=set)
    maybe_by_key: dict[str, datetime | None] = field(default_factory=dict)
    defaulted: set[datetime] = field(default_factory=lambda: {NAIVE_NINE})
    one: set[datetime] | None = field(default=None, max_length=1)
    two: set[datetime] | None = field(default=None, min_length=2)
    hours = ValueObjectField(Hours)
    free = List()
    sets = List(content_type=set[datetime])
    dicts = List(content_type=dict[str, datetime])
    maybe_lists = List(content_type=list[datetime | None])
    shared: set[NineOClock] = field(default_factory=set)


class Opened(Event, part_of=Account):
    at: datetime
    ats: list[datetime]
    aset: set[datetime]
    by_key: dict[str, datetime]


@pytest.fixture
def account_domain(test_domain):
    test_domain.register(Hours)
    test_domain.register(Account)
    test_domain.register(Opened)
    test_domain.init(traverse=False)
    return test_domain


@pytest.mark.usefixtures("account_domain")
class TestCollectionShapes:
    @pytest.mark.parametrize(("name", "wrap", "items"), SHAPES)
    @pytest.mark.parametrize(
        ("value", "instant"),
        [
            (NAIVE_NINE, NINE_UTC),
            (datetime(2026, 1, 1, 14, 30, tzinfo=FIVE_THIRTY), NINE_UTC),
            ("2024-01-02T03:04:05", datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)),
            (0, datetime(1970, 1, 1, tzinfo=UTC)),
        ],
        ids=["naive", "offset", "text", "timestamp"],
    )
    def test_each_item_is_held_in_utc(self, name, wrap, items, value, instant):
        [item] = items(getattr(Account(**{name: wrap(value)}), name))

        assert item == instant
        assert item.tzinfo is UTC

    @pytest.mark.parametrize(("name", "value", "same"), NESTED)
    def test_a_datetime_in_a_nested_collection_is_held_in_utc(self, name, value, same):
        for given in (value, same):
            [inner] = getattr(Account(**{name: given}), name)
            item = next(iter(inner.values() if isinstance(inner, dict) else inner))

            assert item == NINE_UTC
            assert item.tzinfo is UTC

    def test_a_none_item_stays_none(self):
        account = Account(
            maybe_ats=[NAIVE_NINE, None],
            maybe_set={NAIVE_NINE, None},
            maybe_by_key={"a": NAIVE_NINE, "b": None},
        )

        assert account.maybe_ats == [NINE_UTC, None]
        assert account.maybe_set == {NINE_UTC, None}
        assert account.maybe_by_key == {"a": NINE_UTC, "b": None}

    def test_an_event_writes_every_datetime_with_the_utc_offset(self):
        event = Opened(
            at=NAIVE_NINE, ats=[NAIVE_NINE], aset={NAIVE_NINE}, by_key={"k": NAIVE_NINE}
        )

        data = event.to_dict()

        text = "2026-01-01T09:00:00+00:00"
        assert data["at"] == text
        assert data["ats"] == [text]
        assert data["aset"] == [text]
        assert data["by_key"] == {"k": text}

    def test_a_default_and_an_assigned_value_are_held_in_utc(self):
        account = Account()
        assert account.defaulted == {NINE_UTC}

        account.aset = {ELEVEN_PLUS_TWO}
        account.by_key = {"k": NAIVE_NINE}

        [item] = account.aset
        assert item.tzinfo is UTC
        assert account.by_key["k"] == NINE_UTC

    def test_an_item_added_in_place_is_held_in_utc(self):
        account = Account()

        account.aset.add(NAIVE_NINE)
        account.maybe_ats.append(NAIVE_NINE)
        account.by_key["k"] = NAIVE_NINE

        assert account.aset == {NINE_UTC}
        assert account.maybe_ats == [NINE_UTC]
        assert account.by_key == {"k": NINE_UTC}

    def test_two_spellings_of_one_instant_make_one_set_item(self):
        assert Account(aset={NAIVE_NINE, ELEVEN_PLUS_TWO}).aset == {NINE_UTC}

        with pytest.raises(ValidationError) as exc:
            Account(two={NAIVE_NINE, ELEVEN_PLUS_TWO})

        assert list(exc.value.messages) == ["two"]

    def test_min_length_counts_the_items_after_the_conversion(self):
        midnight = datetime(2026, 1, 1, tzinfo=UTC)

        with pytest.raises(ValidationError) as exc:
            Account(two={date(2026, 1, 1), midnight})

        assert exc.value.messages == {
            "two": ["Set should have at least 2 items after validation, not 1"]
        }
        assert Account(two={date(2026, 1, 2), midnight}).two == {
            midnight,
            datetime(2026, 1, 2, tzinfo=UTC),
        }

    @pytest.mark.parametrize(
        "same", [date(2026, 1, 1), b"2026-01-01", "2026-01-01", datetime(2026, 1, 1)]
    )
    def test_max_length_counts_the_items_after_the_conversion(self, same):
        midnight = datetime(2026, 1, 1, tzinfo=UTC)

        assert Account(one={same, midnight}).one == {midnight}

        with pytest.raises(ValidationError) as exc:
            Account(one={same, NINE_UTC})

        assert exc.value.messages == {
            "one": ["Set should have at most 1 item after validation, not more"]
        }

    def test_a_strict_model_refuses_a_date_in_a_datetime_set(self, test_domain):
        class Shift(ValueObject):
            model_config = ConfigDict(strict=True)

            times: set[datetime]

        test_domain.register(Shift)
        test_domain.init(traverse=False)

        assert Shift(times={NAIVE_NINE}).times == {NINE_UTC}
        with pytest.raises(ValidationError) as exc:
            Shift(times={date(2026, 1, 1)})

        assert list(exc.value.messages) == ["times"]

    @pytest.mark.parametrize(("name", "wrap", "items"), SHAPES)
    @pytest.mark.parametrize(
        "value",
        ["hello", datetime.max.replace(tzinfo=timezone(timedelta(hours=-2)))],
        ids=["text", "out-of-range"],
    )
    def test_a_value_that_is_no_instant_raises_on_the_field(
        self, name, wrap, items, value
    ):
        with pytest.raises(ValidationError) as exc:
            Account(**{name: wrap(value)})

        assert list(exc.value.messages) == [name]

    def test_the_fields_of_an_embedded_value_object_hold_utc(self):
        hours = Account(hours=Hours(aset={NAIVE_NINE}, by_key={"k": NAIVE_NINE})).hours

        assert hours.aset == {NINE_UTC}
        assert hours.by_key == {"k": NINE_UTC}

    def test_an_untyped_list_keeps_a_naive_datetime(self):
        assert Account(free=[NAIVE_NINE]).free == [NAIVE_NINE]


class TestFiltersAndUpdatesInMemory:
    @pytest.fixture
    def repo(self, account_domain):
        return account_domain.repository_for(Account)

    def _ids(self, repo, *args, **criteria):
        return [
            item.id for item in repo._dao.query.filter(*args, **criteria).all().items
        ]

    @pytest.mark.parametrize(("name", "wrap", "items"), SHAPES)
    @pytest.mark.parametrize("value", [NAIVE_NINE, ELEVEN_PLUS_TWO])
    def test_an_exact_filter_finds_the_saved_instant(
        self, repo, name, wrap, items, value
    ):
        account = Account(**{name: wrap(NAIVE_NINE)})
        repo.add(account)

        assert self._ids(repo, **{name: wrap(value)}) == [account.id]
        assert self._ids(repo, ~Q(**{name: wrap(value)})) == []
        assert self._ids(repo, **{name: wrap(datetime(2026, 1, 1, 10))}) == []

    def test_a_filter_on_a_value_object_field_reads_a_naive_datetime_as_utc(self, repo):
        account = Account(hours=Hours(aset={NAIVE_NINE}))
        repo.add(account)

        assert self._ids(repo, hours__aset={NAIVE_NINE}) == [account.id]

    def test_a_mixed_set_filter_matches_one_instant(self, repo):
        account = Account(aset={NAIVE_NINE})
        repo.add(account)

        # ``count`` converts the value once. ``all`` converts it twice, and the
        # second pass would hide a set converted after it is sorted.
        assert repo._dao.count(Q(aset={NAIVE_NINE, ELEVEN_PLUS_TWO})) == 1
        assert repo._dao.count(Q(aset={datetime(2026, 1, 1, 10)})) == 0

    @pytest.mark.parametrize("collection", [frozenset, tuple])
    def test_an_in_filter_takes_a_set_of_collections(self, repo, collection):
        account = Account(aset={NAIVE_NINE})
        repo.add(account)

        assert repo._dao.count(Q(aset__in={collection([NAIVE_NINE])})) == 1
        assert repo._dao.count(Q(aset__in={collection([ELEVEN_PLUS_TWO])})) == 1

    @pytest.mark.parametrize(("name", "wrap", "items"), SHAPES)
    def test_a_filter_finds_a_row_that_update_all_wrote(self, repo, name, wrap, items):
        account = Account()
        repo.add(account)

        repo._dao.update_all(Q(id=account.id), {name: wrap(NAIVE_NINE)})

        for value in (NAIVE_NINE, ELEVEN_PLUS_TWO):
            assert self._ids(repo, **{name: wrap(value)}) == [account.id]

    def test_a_filter_on_a_shared_item_type_reads_a_naive_datetime_as_utc(self, repo):
        account = Account(shared={NAIVE_NINE})
        repo.add(account)

        assert self._ids(repo, shared={NAIVE_NINE}) == [account.id]

    def test_a_filter_on_optional_literal_items_keeps_a_naive_datetime(
        self, test_domain
    ):
        test_domain.register(Rota)
        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Rota)
        rota, updated = Rota(starts=[NAIVE_NINE]), Rota()
        repo.add(rota)
        repo.add(updated)
        assert rota.starts == [NAIVE_NINE]
        assert self._ids(repo, starts=[NAIVE_NINE]) == [rota.id]

        repo._dao.update_all(Q(id=updated.id), {"starts": [NAIVE_NINE]})

        assert repo.get(updated.id).starts == [NAIVE_NINE]

    @pytest.mark.parametrize("aggregate_cls", [PlainMixed, PydanticMixed])
    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("ats", [NAIVE_NINE]),
            ("aset", {NAIVE_NINE}),
            ("by_key", {"k": NAIVE_NINE}),
        ],
    )
    def test_a_filter_on_a_field_that_keeps_a_naive_datetime_keeps_it_too(
        self, test_domain, aggregate_cls, name, value
    ):
        test_domain.register(aggregate_cls)
        test_domain.init(traverse=False)
        repo = test_domain.repository_for(aggregate_cls)
        saved, updated = aggregate_cls(**{name: value}), aggregate_cls()
        repo.add(saved)
        repo.add(updated)
        assert getattr(saved, name) == value
        assert self._ids(repo, **{name: value}) == [saved.id]

        repo._dao.update_all(Q(id=updated.id), {name: value})

        assert getattr(repo.get(updated.id), name) == value

    def test_an_enum_member_filters_by_its_datetime(self, repo):
        account = Account(ats=[NAIVE_NINE])
        repo.add(account)

        assert repo._dao.count(Q(ats=[_Moments.MORNING])) == 1

    @pytest.mark.parametrize(("name", "wrap", "items"), SHAPES)
    def test_text_in_a_filter_or_an_update_is_read_as_the_field_reads_it(
        self, repo, name, wrap, items
    ):
        text = wrap("2026-01-01T11:00:00+02:00")
        saved, updated = Account(**{name: text}), Account()
        repo.add(saved)
        repo.add(updated)
        assert repo._dao.count(Q(**{name: text})) == 1

        repo._dao.update_all(Q(id=updated.id), {name: text})

        assert repo._dao.count(Q(**{name: wrap(NAIVE_NINE)})) == 2
        assert repo._dao.count(Q(**{name: wrap("no date")})) == 0

    @pytest.mark.parametrize(("name", "value", "same"), NESTED)
    def test_a_filter_on_a_nested_collection_reads_a_naive_datetime_as_utc(
        self, repo, name, value, same
    ):
        repo.add(Account(**{name: value}))

        assert repo._dao.count(Q(**{name: value})) == 1
        assert repo._dao.count(Q(**{name: same})) == 1

    def test_a_datetime_out_of_range_in_utc_raises_on_the_field(self, repo):
        latest = datetime.max.replace(tzinfo=timezone(timedelta(hours=-2)))

        with pytest.raises(ValidationError) as filtered:
            repo._dao.query.filter(aset={latest}).all()
        with pytest.raises(ValidationError) as updated:
            repo._dao.update_all(Q(), {"by_key": {"k": latest}})

        assert list(filtered.value.messages) == ["aset"]
        assert list(updated.value.messages) == ["by_key"]

    def test_update_all_keeps_a_naive_datetime_in_an_untyped_list(self, repo):
        account = Account()
        repo.add(account)

        repo._dao.update_all(Q(id=account.id), {"free": [NAIVE_NINE]})

        assert repo.get(account.id).free == [NAIVE_NINE]

    def test_a_filter_on_items_with_choices_reads_a_naive_datetime_as_utc(
        self, test_domain
    ):
        repo = test_domain.repository_for(Meeting)
        meeting = _meeting(picked=[NAIVE_NINE], weeks=[[NAIVE_NINE]])
        repo.add(meeting)

        assert self._ids(repo, picked=[NAIVE_NINE]) == [meeting.id]
        assert self._ids(repo, weeks=[[NAIVE_NINE]]) == [meeting.id]


class Desk(Aggregate):
    shifts: list["Shift"] = field(default_factory=list)


class Shift(Entity):
    ats: list[datetime] | None = None
    aset: set[datetime] | None = None
    by_key: dict[str, datetime] | None = None
    free = List()


class TestChildFilter:
    @pytest.fixture
    def desk(self, test_domain):
        test_domain.register(Desk)
        test_domain.register(Shift, part_of=Desk)
        test_domain.init(traverse=False)
        return Desk(
            shifts=[
                Shift(
                    ats=[NAIVE_NINE],
                    aset={NAIVE_NINE},
                    by_key={"k": NAIVE_NINE},
                    free=[NAIVE_NINE],
                ),
                Shift(),
            ]
        )

    @pytest.mark.parametrize("value", [NAIVE_NINE, ELEVEN_PLUS_TWO])
    @pytest.mark.parametrize(
        ("name", "wrap"),
        [
            ("ats", lambda v: [v]),
            ("aset", lambda v: {v}),
            ("by_key", lambda v: {"k": v}),
        ],
    )
    def test_a_child_filter_finds_the_instant(self, desk, name, wrap, value):
        criteria = {name: wrap(value)}

        assert desk.filter_shifts(**criteria) == [desk.shifts[0]]
        assert desk.get_one_from_shifts(**criteria) == desk.shifts[0]
        assert desk.filter_shifts(**{name: wrap(datetime(2026, 1, 1, 10))}) == []

    def test_a_child_filter_keeps_a_naive_datetime_in_an_untyped_list(self, desk):
        assert desk.filter_shifts(free=[NAIVE_NINE]) == [desk.shifts[0]]
        assert desk.filter_shifts(free=[NINE_UTC]) == []
