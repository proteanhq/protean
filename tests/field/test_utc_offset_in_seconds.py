"""The constructor reads ``isoformat()`` text whose UTC offset has seconds or is under one second."""

import json
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ConfigDict

from protean import Aggregate, ValueObject, value_object_from_entity
from protean._deprecation import RemovedInProtean021Warning
from protean.exceptions import ValidationError
from protean.fields import DateTime, field, timestamp
from protean.fields import ValueObject as ValueObjectField

OFFSET = timedelta(hours=5, minutes=53, seconds=28)
D = datetime(1900, 1, 1, 10, tzinfo=timezone(OFFSET))
TEXT = "1900-01-01T10:00:00+05:53:28"
SPACED_TEXT = "1900-01-01 10:00:00+05:53:28"
COMPACT_TEXT = "19000101T100000+055328"
IN_UTC = datetime(1900, 1, 1, 4, 6, 32, tzinfo=UTC)
UTC_TEXT = "1900-01-01T04:06:32+00:00"

SPACED_SUB_SECOND_TEXT = "1900-01-01 10:00:00+00:00:00.500000"

sub_second_texts = pytest.mark.parametrize(
    ("text", "in_utc"),
    [
        pytest.param(
            "1900-01-01T10:00:00+00:00:00.500000",
            datetime(1900, 1, 1, 9, 59, 59, 500000, tzinfo=UTC),
            id="+500000",
        ),
        pytest.param(
            "1900-01-01T10:00:00-00:00:00.500000",
            datetime(1900, 1, 1, 10, 0, 0, 500000, tzinfo=UTC),
            id="-500000",
        ),
        pytest.param(
            "1900-01-01T10:00:00+00:00:00.000001",
            datetime(1900, 1, 1, 9, 59, 59, 999999, tzinfo=UTC),
            id="+1",
        ),
        pytest.param(
            "1900-01-01T10:00:00-00:00:00.000001",
            datetime(1900, 1, 1, 10, 0, 0, 1, tzinfo=UTC),
            id="-1",
        ),
        pytest.param(
            "1900-01-01T10:00:00+00:00:00.999999",
            datetime(1900, 1, 1, 9, 59, 59, 1, tzinfo=UTC),
            id="+999999",
        ),
        pytest.param(
            "1900-01-01T10:00:00-00:00:00.999999",
            datetime(1900, 1, 1, 10, 0, 0, 999999, tzinfo=UTC),
            id="-999999",
        ),
    ],
)
sub_second_offsets = pytest.mark.parametrize(
    "offset",
    [
        pytest.param(timedelta(microseconds=500000), id="+500000"),
        pytest.param(timedelta(microseconds=-500000), id="-500000"),
        pytest.param(timedelta(microseconds=1), id="+1"),
        pytest.param(timedelta(microseconds=-1), id="-1"),
        pytest.param(timedelta(microseconds=999999), id="+999999"),
        pytest.param(timedelta(microseconds=-999999), id="-999999"),
    ],
)


class Sightings(ValueObject):
    seen: set[datetime] | None = None


class Venue(Aggregate):
    at: datetime | None = None
    moments: list[datetime] = field(default_factory=list)
    maybe_moments: list[datetime | None] = field(default_factory=list)
    seen: set[datetime] = field(default_factory=set)
    maybe_seen: set[datetime | None] = field(default_factory=set)
    named: dict[str, datetime] = field(default_factory=dict)
    maybe_named: dict[str, datetime | None] = field(default_factory=dict)
    sightings = ValueObjectField(Sightings)


class BareVenue(Aggregate):
    """The container shapes as bare annotations with ``| None`` on the field."""

    maybe_moments: list[datetime | None] | None = None
    seen: set[datetime] | None = None
    maybe_seen: set[datetime | None] | None = None
    named: dict[str, datetime] | None = None
    maybe_named: dict[str, datetime | None] | None = None


class FactVenue(Aggregate, fact_events=True):
    at: datetime | None = None
    moments: list[datetime] = field(default_factory=list)
    maybe_moments: list[datetime | None] = field(default_factory=list)
    seen: set[datetime] = field(default_factory=set)
    maybe_seen: set[datetime | None] = field(default_factory=set)
    named: dict[str, datetime] = field(default_factory=dict)
    maybe_named: dict[str, datetime | None] = field(default_factory=dict)
    checked_at = DateTime(unique=True)
    opened_at: datetime = timestamp(on="create")


class SeenMixin:
    """Bare annotations on a plain class, whose datetimes keep their offset."""

    seen: set[datetime]
    maybe_seen: set[datetime | None]
    named: dict[str, datetime]
    maybe_named: dict[str, datetime | None]


class MixinVenue(SeenMixin, Aggregate, fact_events=True):
    pass


with pytest.warns(RemovedInProtean021Warning):

    class StrictVenue(Aggregate):
        model_config = ConfigDict(strict=True)

        seen: set[datetime] = field(default_factory=set)
        maybe_seen: set[datetime | None] | None = None


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(Sightings)
    test_domain.register(Venue)
    test_domain.register(BareVenue)
    test_domain.register(FactVenue)
    test_domain.register(MixinVenue)
    test_domain.register(StrictVenue)
    test_domain.init(traverse=False)


def _through_json(element):
    return json.loads(json.dumps(element.to_dict()))


def _projected_class(kind, aggregate_cls=FactVenue):
    if kind == "fact_event":
        return aggregate_cls._fact_event_cls
    return value_object_from_entity(aggregate_cls)


def _in_every_shape(value):
    return {
        "at": value,
        "moments": [value],
        "maybe_moments": [value, None],
        "seen": [value],
        "maybe_seen": [value, None],
        "named": {"a": value},
        "maybe_named": {"a": value, "b": None},
    }


def _assert_every_shape_holds(element, expected):
    """Check the value and the UTC offset of the datetime in each field."""
    assert element.maybe_moments[1] is None
    assert None in element.maybe_seen
    assert element.maybe_named["b"] is None
    [seen] = element.seen
    [maybe_seen] = element.maybe_seen - {None}
    values = [
        element.at,
        *element.moments,
        element.maybe_moments[0],
        seen,
        maybe_seen,
        element.named["a"],
        element.maybe_named["a"],
    ]
    assert values == [expected] * 7
    assert [value.utcoffset() for value in values] == [expected.utcoffset()] * 7


def _mixin_values(offset):
    d = datetime(1900, 1, 1, 10, tzinfo=timezone(offset))
    return d, {
        "seen": {d},
        "maybe_seen": {d, None},
        "named": {"a": d},
        "maybe_named": {"a": d, "b": None},
    }


def _assert_mixin_fields_keep_the_offset(element, original):
    [seen] = element.seen
    [maybe_seen] = element.maybe_seen - {None}
    values = [seen, maybe_seen, element.named["a"], element.maybe_named["a"]]
    assert values == [original] * 4
    assert [value.utcoffset() for value in values] == [original.utcoffset()] * 4
    assert None in element.maybe_seen
    assert element.maybe_named["b"] is None


class TestRebuildFromToDict:
    def test_every_field_shape_equals_the_original(self):
        venue = Venue(
            at=D,
            moments=[D],
            maybe_moments=[D, None],
            seen={D},
            maybe_seen={D, None},
            named={"a": D},
            maybe_named={"a": D, "b": None},
            sightings=Sightings(seen={D}),
        )

        rebuilt = Venue.from_dict(_through_json(venue), rebuild=True)

        assert rebuilt.at == D
        assert rebuilt.moments == [D]
        assert rebuilt.maybe_moments == [D, None]
        assert rebuilt.seen == {D}
        assert rebuilt.maybe_seen == {D, None}
        assert rebuilt.named == {"a": D}
        assert rebuilt.maybe_named == {"a": D, "b": None}
        assert rebuilt.sightings == Sightings(seen={D})

    def test_optional_bare_annotations_equal_the_original(self):
        venue = BareVenue(
            maybe_moments=[D, None],
            seen={D},
            maybe_seen={D, None},
            named={"a": D},
            maybe_named={"a": D, "b": None},
        )

        rebuilt = BareVenue(**_through_json(venue))

        assert rebuilt.maybe_moments == [D, None]
        assert rebuilt.seen == {D}
        assert rebuilt.maybe_seen == {D, None}
        assert rebuilt.named == {"a": D}
        assert rebuilt.maybe_named == {"a": D, "b": None}

    def test_unset_optional_fields_stay_none(self):
        rebuilt = BareVenue(**_through_json(BareVenue()))

        assert rebuilt.maybe_moments is None
        assert rebuilt.seen is None
        assert rebuilt.maybe_named is None


class TestOffset:
    def test_datetime_and_datetime_list_fields_convert_to_utc(self):
        venue = Venue(at=TEXT, moments=[TEXT])

        assert venue.at == IN_UTC
        assert venue.at.tzinfo is UTC
        assert venue.moments == [IN_UTC]
        assert venue.moments[0].tzinfo is UTC

    def test_other_containers_convert_each_item_to_utc(self):
        venue = Venue(maybe_moments=[TEXT], seen=[TEXT], named={"a": TEXT})
        [seen] = venue.seen
        items = [venue.maybe_moments[0], seen, venue.named["a"]]

        assert items == [IN_UTC, IN_UTC, IN_UTC]
        assert [item.tzinfo for item in items] == [UTC, UTC, UTC]

    def test_text_outside_the_range_in_utc_raises_on_a_datetime_field(self):
        with pytest.raises(ValidationError) as exc:
            Venue(at="0001-01-01T00:00:00+05:53:28")

        assert list(exc.value.messages) == ["at"]
        assert "outside the supported datetime range" in exc.value.messages["at"][0]


class TestSubSecondOffset:
    @sub_second_texts
    def test_every_field_shape_reads_the_text(self, text, in_utc):
        _assert_every_shape_holds(Venue(**_in_every_shape(text)), in_utc)

    @sub_second_texts
    @pytest.mark.parametrize("kind", ["fact_event", "value_object"])
    def test_projected_fields_read_the_text(self, kind, text, in_utc):
        projected = _projected_class(kind)(
            id="venue-1", opened_at=IN_UTC, **_in_every_shape(text)
        )

        _assert_every_shape_holds(projected, in_utc)

    def test_the_microseconds_of_the_time_are_kept(self):
        venue = Venue(at="1900-01-01T10:00:00.250000-00:00:00.500000")

        assert venue.at == datetime(1900, 1, 1, 10, 0, 0, 750000, tzinfo=UTC)

    @sub_second_offsets
    def test_an_aggregate_rebuilt_from_to_dict_equals_the_original(self, offset):
        d = datetime(1900, 1, 1, 10, tzinfo=timezone(offset))
        venue = Venue(**_in_every_shape(d))

        rebuilt = Venue(**_through_json(venue))

        assert rebuilt == venue
        _assert_every_shape_holds(rebuilt, d.astimezone(UTC))

    @sub_second_offsets
    @pytest.mark.parametrize("kind", ["fact_event", "value_object"])
    def test_projected_mixin_fields_keep_the_offset(self, kind, offset):
        d, values = _mixin_values(offset)
        data = _through_json(MixinVenue(**values))
        assert data["named"] == {"a": d.isoformat()}

        projected = _projected_class(kind, MixinVenue)(
            id=data["id"], **{name: data[name] for name in values}
        )

        _assert_mixin_fields_keep_the_offset(projected, d)

    @sub_second_offsets
    def test_stored_fact_event_keeps_the_offset_of_mixin_fields(
        self, test_domain, offset
    ):
        d, values = _mixin_values(offset)
        venue = MixinVenue(**values)
        test_domain.repository_for(MixinVenue).add(venue)

        [message] = test_domain.event_store.read(f"test::mixin_venue-fact-{venue.id}")

        _assert_mixin_fields_keep_the_offset(message.to_domain_object(), d)


class TestOtherText:
    @pytest.mark.parametrize(
        "text",
        [
            SPACED_TEXT,
            COMPACT_TEXT,
            "hello",
            pytest.param(SPACED_SUB_SECOND_TEXT, id="sub-second-spaced"),
            pytest.param("1900-01-01T10:00:00+00:00:00.5", id="sub-second-short"),
            pytest.param("1900-01-01T10:00:00+00:00:00.000000", id="sub-second-zero"),
            pytest.param("19000101T100000+000000.500000", id="sub-second-compact"),
        ],
    )
    @pytest.mark.parametrize(
        ("name", "wrap"),
        [
            ("at", lambda text: text),
            ("moments", lambda text: [text]),
            ("maybe_moments", lambda text: [text]),
            ("seen", lambda text: [text]),
            ("maybe_seen", lambda text: [text]),
            ("named", lambda text: {"a": text}),
            ("maybe_named", lambda text: {"a": text}),
        ],
    )
    def test_text_isoformat_does_not_write_raises_on_the_field(self, name, wrap, text):
        with pytest.raises(ValidationError) as exc:
            Venue(**{name: wrap(text)})

        [key] = exc.value.messages
        assert key.split(".")[0] == name

    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("at", "hello"),
            ("maybe_moments", ["hello"]),
            ("seen", ["hello"]),
            ("named", {"a": "hello"}),
            ("at", SPACED_SUB_SECOND_TEXT),
            ("seen", [SPACED_SUB_SECOND_TEXT]),
            ("named", {"a": SPACED_SUB_SECOND_TEXT}),
        ],
    )
    def test_refused_text_raises_with_the_pydantic_message(self, name, value):
        with pytest.raises(ValidationError) as exc:
            Venue(**{name: value})

        [[message]] = exc.value.messages.values()
        assert "Input should be a valid datetime or date" in message

    def test_a_string_given_to_a_set_field_raises(self):
        with pytest.raises(ValidationError) as exc:
            Venue(seen=TEXT)

        assert list(exc.value.messages) == ["seen"]

    def test_a_string_given_to_a_dict_field_raises(self):
        with pytest.raises(ValidationError) as exc:
            Venue(named=TEXT)

        assert list(exc.value.messages) == ["named"]


class TestValuesPydanticReads:
    @pytest.mark.parametrize(
        "value",
        [
            pytest.param(lambda: ["1970-01-01T00:00:00Z"], id="z-text"),
            pytest.param(lambda: ["1970-01-01 00:00:00+00:00"], id="space-text"),
            pytest.param(lambda: ["1970-01-01t00:00:00z"], id="lowercase-text"),
            pytest.param(lambda: ["0"], id="number-text"),
            pytest.param(lambda: [0], id="number"),
            pytest.param(lambda: ("1970-01-01T00:00:00Z",), id="tuple"),
            pytest.param(lambda: (item for item in [0]), id="generator"),
            pytest.param(lambda: {datetime(1970, 1, 1, tzinfo=UTC)}, id="instance"),
        ],
    )
    def test_a_set_field_still_reads_the_value(self, value):
        assert Venue(seen=value()).seen == {datetime(1970, 1, 1, tzinfo=UTC)}

    @pytest.mark.parametrize("value", ["1970-01-01t00:00:00z", "0", 0])
    def test_a_datetime_field_still_reads_the_value(self, value):
        assert Venue(at=value).at == datetime(1970, 1, 1, tzinfo=UTC)

    def test_a_strict_model_takes_a_set_and_a_set_default(self):
        assert StrictVenue().seen == set()

        venue = StrictVenue(seen={D}, maybe_seen={D, None})

        assert venue.seen == {D}
        assert venue.maybe_seen == {D, None}

    def test_a_strict_model_refuses_a_list_for_a_set(self):
        with pytest.raises(ValidationError) as exc:
            StrictVenue(seen=[D])

        assert "Input should be a valid set" in exc.value.messages["seen"][0]


class TestProjectedFields:
    def test_stored_fact_event_reads_the_text_back(self, test_domain):
        venue = FactVenue(seen={D})
        test_domain.repository_for(FactVenue).add(venue)

        [message] = test_domain.event_store.read(f"test::fact_venue-fact-{venue.id}")
        [seen] = message.to_domain_object().seen

        assert seen == IN_UTC
        assert seen.utcoffset() == timedelta(0)

    def test_value_object_from_entity_reads_the_text(self):
        [seen] = value_object_from_entity(FactVenue)(seen=[TEXT]).seen

        assert seen == IN_UTC
        assert seen.utcoffset() == timedelta(0)

    @pytest.mark.parametrize("kind", ["fact_event", "value_object"])
    def test_projected_datetime_fields_rebuild_in_utc(self, kind):
        projected_cls = _projected_class(kind)
        names = ("at", "moments", "checked_at", "opened_at")
        projected = projected_cls(
            id="venue-1", at=D, moments=[D], checked_at=D, opened_at=D
        )
        data = _through_json(projected)

        rebuilt = projected_cls(id="venue-1", **{name: data[name] for name in names})

        assert [data[name] for name in names] == [
            UTC_TEXT,
            [UTC_TEXT],
            UTC_TEXT,
            UTC_TEXT,
        ]
        assert rebuilt.at == D
        assert rebuilt.moments == [D]
        assert rebuilt.checked_at == D
        assert rebuilt.opened_at == D
        for value in (rebuilt.at, *rebuilt.moments, rebuilt.checked_at):
            assert value.utcoffset() == timedelta(0)
        assert rebuilt.opened_at.utcoffset() == timedelta(0)

    @pytest.mark.parametrize("kind", ["fact_event", "value_object"])
    def test_projected_containers_rebuild_in_utc(self, kind):
        projected_cls = _projected_class(kind)
        values = {
            "maybe_moments": [D, None],
            "maybe_seen": {D, None},
            "named": {"a": D},
            "maybe_named": {"a": D, "b": None},
        }
        required = {"id": "venue-1", "opened_at": IN_UTC}
        data = _through_json(projected_cls(**required, **values))

        rebuilt = projected_cls(**required, **{name: data[name] for name in values})

        assert {name: getattr(rebuilt, name) for name in values} == values
        [seen] = rebuilt.maybe_seen - {None}
        for value in (
            rebuilt.maybe_moments[0],
            seen,
            rebuilt.named["a"],
            rebuilt.maybe_named["a"],
        ):
            assert value.utcoffset() == timedelta(0)
