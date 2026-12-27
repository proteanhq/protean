"""Events, commands, snapshots and process managers keep embedded value objects through each rebuild."""

import json
import logging
from datetime import UTC, datetime
from decimal import Decimal
from enum import Enum
from types import MappingProxyType
from typing import Any

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Entity,
    Event,
    ProcessManager,
    Projection,
    ValueObject,
)
from protean.core.aggregate import apply
from protean.core.value_object import value_object_from_entity
from protean.exceptions import DeserializationError
from protean.fields import HasMany, Identifier, List, String, auto, field, timestamp
from protean.fields import ValueObject as ValueObjectField
from protean.testing import given
from protean.utils.eventing import Message
from protean.utils.from_dict import build_stored_value
from protean.utils.mixins import handle


class Speed(Enum):
    FAST = "fast"
    SLOW = "slow"


class Address(ValueObject):
    city: String(required=True)
    ref: str | None = field(default=None, init=False)


class ParcelSent(Event, part_of="Parcel"):
    parcel_id: Identifier()
    home = ValueObjectField(Address)
    stops: list[Address] | None = None
    by_name: dict[str, Address] | None = None
    price: Decimal | None = None
    speed: Speed | None = None
    tags: set[str] | None = None
    extra: dict[str, Any] | None = None
    code: str | None = field(default=None, init=False)


class Parcel(Aggregate, event_sourced=True):
    parcel_id: Identifier(identifier=True)
    home = ValueObjectField(Address)
    stops: list[Address] | None = None
    by_name: dict[str, Address] | None = None

    @classmethod
    def send(cls, **values: Any) -> "Parcel":
        parcel = cls(parcel_id=values["parcel_id"])
        parcel.raise_(ParcelSent(**values))
        return parcel

    @apply
    def sent(self, event: ParcelSent) -> None:
        self.parcel_id = event.parcel_id
        self.home = event.home
        self.stops = event.stops
        self.by_name = event.by_name


class SendParcel(Command, part_of=Parcel):
    parcel_id: Identifier(identifier=True)
    home = ValueObjectField(Address)
    stops: list[Address] | None = None
    price: Decimal | None = None
    speed: Speed | None = None
    tags: set[str] | None = None


class SendParcelHandler(CommandHandler, part_of=Parcel):
    received: list[SendParcel] = []

    @handle(SendParcel)
    def send(self, command: SendParcel) -> None:
        self.received.append(command)


class ParcelWeighed(Event, part_of=Parcel):
    parcel_id: Identifier()
    weighed_at: datetime = timestamp(on="create")


class ParcelLabelled(Event, part_of=Parcel):
    parcel_id: Identifier()
    label_id: str = auto()


class LenientParcelSent(Event, part_of=Parcel, lenient=True):
    parcel_id: Identifier()
    destination: Address | None = field(default=None, renamed_from="home")


class ParcelTracker(ProcessManager, stream_categories=["test::parcel"]):
    parcel_id: Identifier()
    home: Address | None = None
    stops: list[Address] | None = None
    by_name: dict[str, Address] | None = None

    @handle(ParcelSent, start=True, correlate="parcel_id")
    def on_sent(self, event: ParcelSent) -> None:
        self.parcel_id = event.parcel_id
        self.home = event.home
        self.stops = event.stops
        self.by_name = event.by_name


class ParcelCard(Projection, cache="default"):
    parcel_id: Identifier(identifier=True)
    home = ValueObjectField(Address)
    stops: list[Address] | None = None


class BoxLine(Entity):
    sku: String()
    ship_to = ValueObjectField(Address)


class Box(Aggregate, fact_events=True):
    name: String()
    ship_to = ValueObjectField(Address)
    lines = HasMany(BoxLine)
    history: List(content_type=ValueObjectField(Address))


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    SendParcelHandler.received.clear()
    test_domain.register(Address)
    test_domain.register(Parcel)
    test_domain.register(ParcelSent)
    test_domain.register(ParcelWeighed)
    test_domain.register(ParcelLabelled)
    test_domain.register(LenientParcelSent)
    test_domain.register(SendParcel)
    test_domain.register(SendParcelHandler)
    test_domain.register(ParcelTracker)
    test_domain.register(ParcelCard)
    test_domain.register(Box)
    test_domain.register(BoxLine, part_of=Box)
    test_domain.init(traverse=False)


def an_address(city: str, ref: str | None = None) -> Address:
    return Address.from_dict({"city": city, "ref": ref}, rebuild=True)


def parcel_values() -> dict[str, Any]:
    return {
        "parcel_id": "p1",
        "home": an_address("Oslo", ref="r1"),
        "stops": [an_address("Rome"), an_address("Bern", ref="r2")],
        "by_name": {"depot": an_address("Kyiv", ref="r3")},
        "price": Decimal("12.50"),
        "speed": Speed.FAST,
        "tags": {"a", "b"},
        "extra": {"city": "a plain dict", "sizes": [1, {"w": 2}]},
    }


def assert_holds(message: Any, values: dict[str, Any]) -> None:
    assert values
    for name, value in values.items():
        assert getattr(message, name) == value, name


def through_json(message: Message) -> Message:
    return Message.deserialize(json.loads(json.dumps(message.to_dict())))


class TestRaise:
    def test_raise_keeps_each_value(self):
        parcel = Parcel.send(**parcel_values())

        assert_holds(parcel._events[0], parcel_values())
        assert parcel.home.ref == "r1"

    def test_raise_keeps_a_value_that_only_a_rebuild_sets(self):
        event = ParcelSent.from_dict({"parcel_id": "p1", "code": "c1"}, rebuild=True)
        parcel = Parcel(parcel_id="p1")

        parcel.raise_(event)

        assert parcel._events[0].code == "c1"

    def test_given_seeds_each_value(self, test_domain):
        event = ParcelSent.from_dict({**parcel_values(), "code": "c1"}, rebuild=True)

        given(Parcel, event).process(SendParcel(parcel_id="p1"))

        [seeded] = test_domain.event_store.read("test::parcel-p1")
        assert_holds(seeded.to_domain_object(), {**parcel_values(), "code": "c1"})


class TestStoredMessage:
    def test_a_stored_event_equals_the_raised_event(self):
        raised = Parcel.send(**parcel_values())._events[0]

        rebuilt = through_json(Message.from_domain_object(raised)).to_domain_object()

        assert rebuilt == raised
        assert_holds(rebuilt, parcel_values())

    def test_the_rebuilt_event_keeps_the_stored_metadata(self):
        raised = Parcel.send(**parcel_values())._events[0]
        domain_meta = raised._metadata.domain.replace(
            correlation_id="corr-1", causation_id="cause-1"
        )
        raised = ParcelSent._rebuild_from_values(
            **raised._live_values(),
            _metadata=raised._metadata.replace(domain=domain_meta),
        )
        message = through_json(Message.from_domain_object(raised))

        rebuilt = message.to_domain_object()

        # The expected version belongs to one write, so a rebuilt event has none.
        stored_domain = message.metadata.domain.replace(expected_version=None)
        assert rebuilt._metadata == message.metadata.replace(domain=stored_domain)
        assert rebuilt._metadata.domain.correlation_id == "corr-1"
        assert rebuilt._metadata.domain.causation_id == "cause-1"

    def test_a_lenient_event_drops_a_field_and_builds_a_renamed_one(self):
        stored = _stored("Test.LenientParcelSent.v1", home={"city": "Oslo"}, gone=1)

        event = Message.deserialize(stored, validate=False).to_domain_object()

        assert event.destination == Address(city="Oslo")
        assert event._metadata.extensions == {"_dropped_fields": ["gone"]}

    @pytest.mark.parametrize("key", ["_version", "_expected_version"])
    def test_a_stored_version_key_never_reaches_the_event(self, key):
        stored = _stored("Test.ParcelSent.v1", **{key: 3})

        event = Message.deserialize(stored, validate=False).to_domain_object()

        assert key not in event.payload
        assert event._expected_version == -1

    def test_a_stored_version_key_is_dropped_from_a_command(self):
        stored = _stored("Test.SendParcel.v1", home={"city": "Oslo"}, _version=3)
        stored["metadata"]["domain"]["kind"] = "COMMAND"

        command = Message.deserialize(stored, validate=False).to_domain_object()

        assert command.home == Address(city="Oslo")
        assert "_version" not in command.payload

    def test_a_stored_expected_version_is_refused_for_a_command(self):
        stored = _stored("Test.SendParcel.v1", _expected_version=3)
        stored["metadata"]["domain"]["kind"] = "COMMAND"
        message = Message.deserialize(stored, validate=False)

        with pytest.raises(DeserializationError, match="_expected_version"):
            message.to_domain_object()

    def test_read_only_metadata_loads_and_stays_as_it_is(self):
        stored = _stored("Test.ParcelSent.v1", home={"city": "Oslo"})
        metadata = stored["metadata"]
        metadata["domain"] = MappingProxyType({**metadata["domain"], "version": "v1"})
        del metadata["envelope"]
        stored["metadata"] = MappingProxyType(metadata)

        message = Message.deserialize(stored, validate=False)

        assert message.metadata.domain.version == 1
        assert message.metadata.envelope.specversion == "1.0"
        assert message.to_domain_object().home == Address(city="Oslo")
        assert "envelope" not in stored["metadata"]
        assert stored["metadata"]["domain"]["version"] == "v1"

    def test_a_metadata_key_in_the_stored_payload_is_refused(self):
        stored = _stored("Test.ParcelSent.v1", _metadata={"headers": {}})

        with pytest.raises(DeserializationError) as exc:
            Message.deserialize(stored, validate=False).to_domain_object()

        assert "A stored payload cannot hold the message metadata" in str(exc.value)

    @pytest.mark.parametrize(
        "type_string, name",
        [
            ("Test.ParcelWeighed.v1", "weighed_at"),
            ("Test.ParcelLabelled.v1", "label_id"),
        ],
    )
    def test_a_stored_message_with_no_value_for_a_generated_field_is_refused(
        self, type_string, name
    ):
        stored = _stored(type_string)

        with pytest.raises(DeserializationError) as exc:
            Message.deserialize(stored, validate=False).to_domain_object()

        assert f"{{'{name}': ['is required']}}" in str(exc.value)

    def test_the_legacy_flat_metadata_format_loads(self):
        stored = _stored("Test.ParcelSent.v1", home={"city": "Oslo"})
        stored["metadata"] = {
            "id": "m1",
            "timestamp": "2025-01-01T00:00:00+00:00",
            "type": "Test.ParcelSent.v1",
            "stream": "test::parcel-p1",
            "fqn": "app.ParcelSent",
            "kind": "EVENT",
            "version": "v1",
            "sequence_id": "0",
            "payload_hash": 12,
        }

        message = Message.deserialize(stored, validate=False)

        assert message.metadata.headers.id == "m1"
        assert message.metadata.headers.time == datetime(2025, 1, 1, tzinfo=UTC)
        assert message.metadata.domain.version == 1
        assert message.metadata.domain.sequence_id == "0"
        assert message.to_domain_object().home == Address(city="Oslo")


def _stored(type_string: str, **data: Any) -> dict[str, Any]:
    return {
        "data": {"parcel_id": "p1", **data},
        "metadata": {
            "headers": {
                "id": "m1",
                "type": type_string,
                "time": "2025-01-01T00:00:00+00:00",
                "stream": "test::parcel-p1",
            },
            "envelope": {"specversion": "1.0"},
            "domain": {
                "fqn": "app.Parcel",
                "kind": "EVENT",
                "version": 1,
                "sequence_id": "0",
            },
        },
    }


class TestCommand:
    @pytest.fixture
    def command(self) -> SendParcel:
        values = parcel_values()
        return SendParcel(
            **{
                name: values[name]
                for name in ("parcel_id", "home", "stops", "price", "speed", "tags")
            }
        )

    def test_the_handler_receives_each_value(self, test_domain, command):
        test_domain.process(command, asynchronous=False)

        [received] = SendParcelHandler.received
        assert received.payload == command.payload
        assert received.home == an_address("Oslo", ref="r1")
        assert received.speed is Speed.FAST

    def test_a_command_enricher_leaves_each_value_as_it_is(self, test_domain, command):
        test_domain.register_command_enricher(lambda command: {"tenant": "t1"})

        enriched = test_domain._enrich_command(command, asynchronous=True)

        assert enriched._metadata.extensions == {"tenant": "t1"}
        assert_holds(enriched, command._live_values())

    def test_a_stored_command_rebuilds_with_each_value(self, test_domain, command):
        test_domain.process(command, asynchronous=True)
        [stored] = test_domain.event_store.read("test::parcel:command-p1")

        rebuilt = through_json(stored).to_domain_object()

        assert isinstance(rebuilt, SendParcel)
        assert_holds(rebuilt, command._live_values())

    def test_a_command_builds_from_the_payload_of_another(self, test_domain, command):
        enriched = test_domain._enrich_command(command, asynchronous=True)

        copy = SendParcel.from_dict(
            {**enriched.payload, "_metadata": enriched._metadata}, rebuild=True
        )

        assert_holds(copy, command._live_values())
        assert copy._metadata == enriched._metadata


class TestSnapshot:
    @pytest.mark.eventstore
    def test_a_snapshot_loads_with_each_value_object(self, test_domain, caplog):
        values = parcel_values()
        test_domain.repository_for(Parcel).add(Parcel.send(**values))
        test_domain.event_store.create_snapshot(Parcel, "p1")

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            loaded = test_domain.event_store.load_aggregate(Parcel, "p1")

        assert_holds(loaded, {k: values[k] for k in ("home", "stops", "by_name")})
        assert [r for r in caplog.records if r.name == "protean.snapshot"] == []


class TestFactEvent:
    def test_the_payload_equals_the_dict_of_the_aggregate(self, test_domain):
        box = Box(
            name="a",
            ship_to=Address(city="Oslo"),
            lines=[BoxLine(sku="x", ship_to=Address(city="Rome"))],
            history=[Address(city="Bern")],
        )
        test_domain.repository_for(Box).add(box)

        [stored] = test_domain.event_store.read(f"test::box-fact-{box.id}")
        fact = stored.to_domain_object()

        expected = box.to_dict()
        expected.pop("_version", None)
        expected.pop("state_", None)
        assert fact.payload == expected
        assert fact.ship_to == Address(city="Oslo")
        assert fact.lines[0].ship_to == Address(city="Rome")
        assert list(fact.history) == [Address(city="Bern")]

    def test_an_entity_is_built_from_the_payload_value_object(self):
        payload_cls = value_object_from_entity(BoxLine)
        payload = payload_cls(id="l1", sku="x", ship_to=an_address("Oslo", ref="r1"))

        line = BoxLine.from_value_object(payload)

        assert (line.id, line.sku) == ("l1", "x")
        assert line.ship_to == an_address("Oslo", ref="r1")


class TestProcessManager:
    @staticmethod
    def _load_after(test_domain, change=None) -> ParcelTracker:
        ParcelTracker._handle(ParcelSent(**parcel_values()))
        stream = f"{ParcelTracker.meta_.stream_category}-p1"
        messages = test_domain.event_store.read(stream)
        assert len(messages) == 1
        if change is not None:
            change(messages[0].data["state"])
        return ParcelTracker._from_transitions(messages, "p1")

    def test_a_load_builds_each_value_object(self, test_domain):
        values = parcel_values()

        loaded = self._load_after(test_domain)

        assert_holds(loaded, {k: values[k] for k in ("home", "stops", "by_name")})

    def test_a_stored_value_that_no_longer_builds_stays_as_stored(self, test_domain):
        def lose_the_city(state):
            state["home"] = {"town": "Oslo"}
            state["stops"] = [{"town": "Rome"}]

        loaded = self._load_after(test_domain, lose_the_city)

        assert loaded.home == {"town": "Oslo"}
        assert loaded.stops == [{"town": "Rome"}]
        assert loaded.by_name == parcel_values()["by_name"]

    def test_a_list_with_one_item_that_no_longer_builds_stays_as_stored(
        self, test_domain
    ):
        stops = [{"city": "Rome"}, {"town": "Bern"}]

        loaded = self._load_after(
            test_domain, lambda state: state.update(stops=list(stops))
        )

        assert loaded.stops == stops
        assert build_stored_value(ParcelTracker, "stops", stops) is stops


def test_a_cached_projection_loads_with_each_value_object(test_domain):
    values = parcel_values()
    card = ParcelCard(parcel_id="p1", home=values["home"], stops=values["stops"])
    test_domain.cache_for(ParcelCard).add(card)

    loaded = test_domain.view_for(ParcelCard).get("p1")

    assert_holds(loaded, {k: values[k] for k in ("home", "stops")})
