"""Rebuild mode on inherited, copied and nested fields, and on each element kind."""

import copy
import datetime
import types
from collections import deque
from datetime import UTC, timedelta

import pytest
from pydantic import VERSION, ConfigDict, field_validator

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
)
from protean._deprecation import RemovedInProtean021Warning
from protean.core.value_object import _value_object_from_entity
from protean.exceptions import ValidationError
from protean.fields import FieldSpec, auto, field, timestamp
from protean.fields.association import _Reference
from protean.utils.mixins import handle
from tests.shared import FrozenClock

PYDANTIC = tuple(int(part) for part in VERSION.split(".")[:2])

T1 = datetime.datetime(2026, 3, 1, 9, 30, tzinfo=UTC)
T2 = T1 + timedelta(hours=1)


class Machine(Aggregate, fact_events=True):
    name: str
    serial: str = auto()
    made_at: datetime.datetime = timestamp(on="create")


class Badge(Aggregate):
    code: str = auto(identifier=True)
    number: str = auto(unique=True, max_length=50)
    batch: str = auto()


class Entry(Entity, part_of="Ledger"):
    amount: int
    entered_at: datetime.datetime = timestamp(on="create")


class Ledger(Aggregate, event_sourced=True, fact_events=True):
    name: str
    entries: list[Entry] = field(default_factory=list)
    opened_at: datetime.datetime = timestamp(on="create")


MachineCopy = _value_object_from_entity(Machine, name="MachineCopy")
MachineLabel = _value_object_from_entity(
    Machine, name="MachineLabel", exclude={"made_at", "serial"}
)


class ExtendedCopy(MachineCopy):
    checked_at: datetime.datetime = timestamp(on="create")


class LooserCopy(MachineCopy):
    serial: str = "none"
    made_at: datetime.datetime | None = None


class LooseKey(Aggregate):
    key = FieldSpec(str, field_kind="identifier", identifier=True, default=None)


class LooseChild(Entity, part_of="LooseParent"):
    key = FieldSpec(str, field_kind="identifier", identifier=True, default=None)


class LooseParent(Aggregate):
    child: LooseChild | None = None


class LooseSummary(Projection):
    key = FieldSpec(str, field_kind="identifier", identifier=True, default=None)


class LooseKeyNoted(Event, part_of=LooseKey):
    key = FieldSpec(str, field_kind="identifier", identifier=True, default=None)


class CopyHolder(Aggregate):
    machine: MachineCopy | None = None


class LabelSummary(Projection, cache="default"):
    summary_id: str = auto(identifier=True)
    label: MachineLabel | None = None


class Template(Aggregate, abstract=True):
    code: str = auto()
    other: str = auto()


class DefaultedAuto(Aggregate):
    constant = FieldSpec(str, field_kind="auto", required=False, default="DD")
    computed = FieldSpec(str, field_kind="auto", required=False, default=lambda: "FF")


class Stamp(ValueObject):
    text: str
    at: datetime.datetime = timestamp(on="create")


class Album(Aggregate):
    listed: list[Stamp] = field(default_factory=list)
    grouped: set[Stamp] = field(default_factory=set)
    named: dict[str, Stamp] = field(default_factory=dict)
    cover: Stamp | None = None


with pytest.warns(RemovedInProtean021Warning):

    class StrictAlbum(Aggregate):
        model_config = ConfigDict(strict=True)

        listed: list[Stamp] = field(default_factory=list)
        grouped: set[Stamp] = field(default_factory=set)
        named: dict[str, Stamp] = field(default_factory=dict)


class Letter(ValueObject):
    optional: Stamp | None = None
    named: dict[str, Stamp] = field(default_factory=dict)
    unordered: set[Stamp] = field(default_factory=set)


class Engine(Entity, part_of="Car"):
    power: int = 1


class Wheel(Entity, part_of="Car"):
    size: int = 1
    fitted_at: datetime.datetime = timestamp(on="create")


class Car(Aggregate):
    engine: Engine | None = None
    wheels: list[Wheel] = field(default_factory=list)


class Truck(Entity, part_of="Fleet"):
    size: int = 1


class Fleet(Aggregate, event_sourced=True):
    name: str = "none"
    trucks: list[Truck] = field(default_factory=list)


class Member(Entity, part_of="Crew"):
    name: str


class Crew(Aggregate, event_sourced=True):
    members: list[Member]


class Box(Entity, part_of="Shelf"):
    code: str = field(identifier=True, max_length=255)
    size: int = 1


class Shelf(Aggregate):
    boxes: list[Box] = field(default_factory=list)


class Customer(Aggregate):
    name: str


class Booking(Aggregate):
    _customer = _Reference(Customer)


with pytest.warns(RemovedInProtean021Warning):

    class Collected(Aggregate):
        """A class whose validator changes the list it gets."""

        size: int = 1
        tags: list[str] = field(default_factory=list)

        @field_validator("tags", mode="before")
        @classmethod
        def add_a_tag(cls, value: list) -> list:
            value.append("added")
            return value


with pytest.warns(RemovedInProtean021Warning):

    class Dated(Aggregate):
        """A class whose validator reads an attribute that ``None`` does not have."""

        size: int = field(default=1, max_value=5)
        made_at: datetime.datetime = timestamp(on="create")

        @field_validator("made_at", mode="before")
        @classmethod
        def drop_microseconds(cls, value: datetime.datetime) -> datetime.datetime:
            return value.replace(microsecond=0)


class OwnTag(ValueObject):
    text: str

    @classmethod
    def from_dict(cls, data: dict) -> "OwnTag":
        return cls(text=data["text"].upper())


class Tagged(Aggregate):
    tag: OwnTag | None = None
    tags: list[OwnTag] = field(default_factory=list)


class OwnItem(Entity, part_of=Tagged):
    sku: str

    @classmethod
    def from_dict(cls, data: dict) -> "OwnItem":
        raise AssertionError("a rebuild calls no from_dict of the class")


class PlainProjection(Projection):
    key: str = auto(identifier=True)


class PlainQuery(Query, part_of=PlainProjection):
    key: str


class PlainCommand(Command, part_of=Machine):
    key: str


class MachineStarted(Event, part_of=Machine):
    machine_id: str


class PlainManager(ProcessManager, stream_categories=["test::machine"]):
    key: str = auto(identifier=True)

    @handle(MachineStarted, start=True, correlate={"key": "machine_id"})
    def on_started(self, event: MachineStarted) -> None:
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Machine,
        Ledger,
        Badge,
        Fleet,
        Crew,
        ExtendedCopy,
        LooserCopy,
        LooseKey,
        LooseParent,
        LooseSummary,
        LooseKeyNoted,
        CopyHolder,
        Album,
        StrictAlbum,
        LabelSummary,
        DefaultedAuto,
        Stamp,
        Letter,
        Car,
        Customer,
        Booking,
        Shelf,
        Collected,
        Dated,
        OwnTag,
        Tagged,
        PlainProjection,
        PlainQuery,
        PlainCommand,
        MachineStarted,
        PlainManager,
    ):
        test_domain.register(element)
    test_domain.register(Entry)
    test_domain.register(LooseChild)
    test_domain.register(Engine)
    test_domain.register(Wheel)
    test_domain.register(Box)
    test_domain.register(Truck)
    test_domain.register(Member)
    test_domain.register(OwnItem)
    test_domain.init(traverse=False)
    test_domain.clock = FrozenClock(T1)


def _messages(cls, data):
    with pytest.raises(ValidationError) as exc:
        cls.from_dict(data, rebuild=True)
    return exc.value.messages


class TestValueObjectThatLeavesOutFieldsOfItsSource:
    def test_a_rebuild_requires_no_excluded_field(self):
        label = MachineLabel.from_dict({"id": "m-1", "name": "M"}, rebuild=True)

        assert label.to_dict() == {"id": "m-1", "name": "M"}

    def test_replace_keeps_the_other_values(self):
        label = MachineLabel(id="m-1", name="M").replace(name="N")

        assert label.to_dict() == {"id": "m-1", "name": "N"}

    def test_a_cache_read_returns_the_projection(self, test_domain):
        cache = test_domain.cache_for(LabelSummary)
        summary = LabelSummary(summary_id="s-1", label=MachineLabel(id="m-1", name="M"))
        cache.add(summary)

        cached = cache.get(cache.key_for(LabelSummary, "s-1"))

        assert cached.to_dict() == summary.to_dict()
        assert cached.label.name == "M"


class TestSubclassOfACopiedClass:
    def test_absent_generated_values_of_a_value_object_are_required(self):
        assert _messages(ExtendedCopy, {"name": "M"}) == {
            "serial": ["is required"],
            "made_at": ["is required"],
            "checked_at": ["is required"],
        }

    def test_the_copy_of_an_identifier_or_a_unique_field_takes_none(self):
        copy_class = _value_object_from_entity(Badge)

        built = copy_class.from_dict({"batch": "B"}, rebuild=True)

        assert (built.code, built.number, built.batch) == (None, None, "B")
        assert _messages(copy_class, {}) == {"batch": ["is required"]}

    def test_stored_values_are_kept(self):
        data = {"name": "M", "serial": "S", "made_at": T1, "checked_at": T2}

        built = ExtendedCopy.from_dict(data, rebuild=True)

        assert (built.serial, built.made_at, built.checked_at) == ("S", T1, T2)

    def test_a_field_that_the_subclass_declares_follows_its_own_rules(self):
        built = LooserCopy.from_dict({"name": "M"}, rebuild=True)

        assert (built.serial, built.made_at) == ("none", None)

    def test_absent_generated_values_of_a_fact_event_are_required(self, test_domain):
        class ExtendedFact(Machine._fact_event_cls, part_of=Machine):
            note: str = "n"

        test_domain.register(ExtendedFact)
        test_domain.init(traverse=False)

        assert _messages(ExtendedFact, {"name": "M"}) == {
            "id": ["is required"],
            "serial": ["is required"],
            "made_at": ["is required"],
        }

    def test_only_the_copied_time_field_of_an_event_sourced_aggregate_stays_unset(
        self, test_domain
    ):
        class ExtendedFact(Ledger._fact_event_cls, part_of=Ledger):
            noted_at: datetime.datetime = timestamp(on="create")

        test_domain.register(ExtendedFact)
        test_domain.init(traverse=False)
        data = {"id": "l-1", "name": "L", "opened_at": None}

        built = ExtendedFact.from_dict({**data, "noted_at": T1}, rebuild=True)

        assert (built.opened_at, built.noted_at) == (None, T1)
        assert _messages(ExtendedFact, data) == {"noted_at": ["is required"]}

    @pytest.mark.parametrize("stored", [{}, {"opened_at": None}])
    def test_a_value_object_copy_of_an_event_sourced_time_field_stays_unset(
        self, stored
    ):
        copy_class = _value_object_from_entity(Ledger)

        built = copy_class.from_dict({"id": "l-1", "name": "L", **stored}, rebuild=True)

        assert (built.id, built.opened_at) == ("l-1", None)


class TestFieldsThatNoEventHasSet:
    def test_an_empty_child_list_is_rebuilt_empty(self):
        source = Fleet._create_for_reconstitution().to_dict()
        assert (source["name"], source["trucks"]) == ("none", [])

        built = Fleet.from_dict({**source, "id": "f-1", "name": "F"}, rebuild=True)

        assert built.trucks == []

    def test_a_none_and_a_refused_empty_child_list_raise(self):
        source = Fleet._create_for_reconstitution().to_dict()

        assert _messages(Fleet, {**source, "id": "f-1", "name": None}) == {
            "name": ["Input should be a valid string"]
        }
        crew = Crew._create_for_reconstitution().to_dict()
        assert crew["members"] == []
        assert _messages(Crew, {**crew, "id": "c-1"}) == {"members": ["is required"]}


class TestDefaultOfAnAutoField:
    @pytest.fixture(
        params=[
            pytest.param(
                {"code": "plain"},
                marks=pytest.mark.skipif(
                    PYDANTIC < (2, 13),
                    reason="Pydantic 2.12 refuses a default over an inherited default factory",
                ),
                id="value",
            ),
            pytest.param(
                {"code": "plain", "__annotations__": {"code": str}},
                id="annotated-value",
            ),
        ]
    )
    def plain_code(self, request, test_domain):
        plain_code = type(
            "PlainCode", (Template,), {"__module__": __name__, **request.param}
        )
        test_domain.register(plain_code)
        test_domain.init(traverse=False)
        return plain_code

    def test_a_plain_default_over_an_inherited_auto_field_is_taken(self, plain_code):
        built = plain_code.from_dict({"id": "p-1", "other": "o"}, rebuild=True)

        assert (built.code, built.other) == ("plain", "o")

    def test_the_auto_field_that_the_subclass_keeps_is_required(self, plain_code):
        assert _messages(plain_code, {"id": "p-1"}) == {"other": ["is required"]}

    def test_a_default_and_a_callable_default_are_taken(self):
        built = DefaultedAuto.from_dict({"id": "d-1"}, rebuild=True)

        assert (built.constant, built.computed) == ("DD", "FF")


class TestReferenceLinkThatStartsWithAnUnderscore:
    def test_a_rebuild_takes_the_link(self):
        booking = Booking.from_dict({"id": "b-1", "_customer_id": "c-1"}, rebuild=True)

        assert booking._customer_id == "c-1"

    def test_other_underscore_keys_and_create_mode_are_refused(self):
        with pytest.raises(ValidationError) as exc:
            Booking.from_dict({"_customer_id": "c-1"})

        assert list(exc.value.messages) == ["_customer_id"]
        assert list(_messages(Booking, {"id": "b-1", "_other": 1})) == ["_other"]


@pytest.mark.parametrize(
    ("element", "data"),
    [
        (PlainProjection, {"key": "k"}),
        (PlainQuery, {"key": "k"}),
        (PlainCommand, {"key": "k"}),
        (PlainManager, {"key": "k"}),
        (OwnTag, {"text": "t"}),
    ],
    ids=lambda value: value.__name__ if isinstance(value, type) else "",
)
@pytest.mark.parametrize("key", ["_version", "_owner", "_expected_version"])
def test_an_element_refuses_an_underscore_key(element, data, key):
    build = super(OwnTag, OwnTag).from_dict if element is OwnTag else element.from_dict

    with pytest.raises(ValidationError) as exc:
        build({**data, key: 1}, rebuild=True)

    assert exc.value.messages == {
        key: ["is an internal key, and from_dict does not take it"]
    }


class TestNestedBuilds:
    def test_the_identifier_of_a_single_child_is_required(self):
        messages = _messages(Car, {"id": "c-1", "engine": {"power": 2}})

        assert messages == {"engine.id": ["is required"]}

    def test_a_single_child_keeps_its_identifier(self):
        car = Car.from_dict(
            {"id": "c-1", "engine": {"id": "e-1", "power": 2}}, rebuild=True
        )

        assert (car.engine.id, car.engine.power) == ("e-1", 2)

    @pytest.mark.parametrize(
        "data",
        [
            {"optional": {"text": "a"}},
            {"named": {"home": {"text": "a"}}},
            {"unordered": [{"text": "a"}]},
        ],
        ids=["optional", "dict", "set"],
    )
    def test_an_absent_time_in_a_nested_value_object_is_required(self, data):
        assert _messages(Letter, data) == {"at": ["is required"]}

    def test_create_mode_calls_the_from_dict_of_a_nested_class(self):
        data = {"id": "t-1", "tag": {"text": "a"}, "tags": [{"text": "b"}]}

        created = Tagged.from_dict(data)
        rebuilt = Tagged.from_dict(data, rebuild=True)

        assert (created.tag.text, created.tags[0].text) == ("A", "B")
        assert (rebuilt.tag.text, rebuilt.tags[0].text) == ("a", "b")


class TestStoredNone:
    @pytest.mark.parametrize(
        ("element", "data"),
        [
            (LooseKey, {"key": None}),
            (LooseSummary, {"key": None}),
            (LooseParent, {"id": "p-1", "child": {"key": None}}),
        ],
    )
    def test_a_none_identifier_is_refused(self, element, data):
        [texts] = _messages(element, data).values()

        assert texts == ["is required"]

    def test_an_event_keeps_a_none_in_an_optional_identifier(self):
        event = LooseKeyNoted()

        assert LooseKeyNoted.from_dict(event.to_dict(), rebuild=True).key is None

    def test_a_load_keeps_the_unset_time_of_a_copied_value_object(self, test_domain):
        holder = CopyHolder(machine=MachineCopy(name="M", serial="S"))
        test_domain.repository_for(CopyHolder).add(holder)

        loaded = test_domain.repository_for(CopyHolder).get(holder.id)

        assert loaded.machine.made_at is None
        assert loaded.machine == holder.machine


def _stamp_inputs(stamp):
    return [
        ("listed", (stamp,)),
        ("listed", deque([stamp])),
        ("listed", (item for item in [stamp])),
        ("listed", [types.MappingProxyType(stamp)]),
        ("grouped", (stamp,)),
        ("named", types.MappingProxyType({"a": stamp})),
        ("cover", types.MappingProxyType(stamp)),
    ]


def _stamps(value):
    if isinstance(value, Stamp):
        return [value]
    return list(value.values() if isinstance(value, dict) else value)


class TestCollectionsOtherThanListAndDict:
    def test_an_absent_time_in_an_item_is_required(self):
        for name, value in _stamp_inputs({"text": "a"}):
            assert _messages(Album, {"id": "a-1", name: value}) == {
                "at": ["is required"]
            }

    def test_stored_values_of_an_item_are_kept(self):
        for name, value in _stamp_inputs({"text": "a", "at": T2}):
            album = Album.from_dict({"id": "a-1", name: value}, rebuild=True)

            [stamp] = _stamps(getattr(album, name))
            assert stamp.at == T2

    def test_create_mode_fills_the_time_of_an_item(self):
        for name, value in _stamp_inputs({"text": "a"}):
            [stamp] = _stamps(getattr(Album.from_dict({name: value}), name))

            assert stamp.at == T1

    def test_a_set_of_value_objects_is_kept(self):
        stamp = Stamp(text="a")

        for element in (Album, StrictAlbum):
            album = element.from_dict({"id": "a-1", "grouped": {stamp}}, rebuild=True)
            assert album.grouped == {stamp}

    @pytest.mark.parametrize(
        ("name", "wrap"),
        [
            ("listed", lambda stamp: (stamp,)),
            ("grouped", lambda stamp: (stamp,)),
            ("named", lambda stamp: types.MappingProxyType({"a": stamp})),
        ],
    )
    def test_a_strict_model_still_refuses_them(self, name, wrap):
        value = wrap({"text": "a", "at": T2})

        assert list(_messages(StrictAlbum, {"id": "a-1", name: value})) == [name]


class TestCodeOfTheClass:
    @pytest.mark.parametrize("tags", [["a"], ["a", 1]], ids=["success", "failure"])
    @pytest.mark.parametrize("rebuild", [True, False], ids=["rebuild", "create"])
    def test_a_validator_that_changes_its_input_leaves_data_unchanged(
        self, rebuild, tags
    ):
        data = {"id": "c-1", "tags": tags}
        before = copy.deepcopy(data)

        if 1 in tags:
            with pytest.raises(ValidationError):
                Collected.from_dict(data, rebuild=rebuild)
        else:
            built = Collected.from_dict(data, rebuild=rebuild)
            assert built.tags == ["a", "added"]

        assert data == before

    def test_a_validator_that_raises_an_attribute_error_hides_no_missing_field(self):
        assert _messages(Dated, {"id": "d-1"}) == {"made_at": ["is required"]}


class TestFromValueObject:
    def test_a_child_without_an_identifier_and_time_gets_both(self):
        source = _value_object_from_entity(Car).from_dict({"wheels": [{"size": 3}]})
        assert source.wheels[0].id is None

        car = Car.from_value_object(source)

        assert car.wheels[0].id
        assert (car.wheels[0].size, car.wheels[0].fitted_at) == (3, T1)

    def test_a_child_of_an_event_sourced_aggregate_gets_no_time(self):
        source = _value_object_from_entity(Ledger).from_dict(
            {"name": "L", "entries": [{"amount": 3}]}
        )

        ledger = Ledger.from_value_object(source)

        assert ledger.entries[0].id
        assert ledger.entries[0].to_dict()["entered_at"] is None

    def test_a_time_held_for_a_child_of_an_event_sourced_aggregate_is_dropped(self):
        source = _value_object_from_entity(Ledger).from_dict(
            {"name": "L", "opened_at": T2, "entries": [{"amount": 3, "entered_at": T2}]}
        )
        assert source.entries[0].entered_at == T2

        data = Ledger.from_value_object(source).to_dict()

        assert data["opened_at"] is None
        assert data["entries"][0]["entered_at"] is None

    def test_a_time_held_for_a_child_is_kept_outside_event_sourcing(self):
        source = _value_object_from_entity(Car).from_dict(
            {"wheels": [{"size": 3, "fitted_at": T2}]}
        )

        car = Car.from_value_object(source)

        assert car.wheels[0].fitted_at == T2

    def test_a_child_identifier_with_no_default_is_required(self):
        source = _value_object_from_entity(Shelf).from_dict({"boxes": [{"size": 3}]})
        assert source.boxes[0].code is None

        with pytest.raises(ValidationError) as exc:
            Shelf.from_value_object(source)

        assert exc.value.messages == {"code": ["is required"]}

    def test_it_calls_no_from_dict_of_the_class(self):
        item = OwnItem.from_value_object(
            _value_object_from_entity(OwnItem)(id="i-1", sku="A")
        )

        assert (item.id, item.sku) == ("i-1", "A")
