from datetime import UTC, datetime

import pytest

from protean import Aggregate, Event, Upcaster
from protean.core.aggregate import apply
from protean.exceptions import DeserializationError
from protean.fields import auto
from protean.utils.eventing import Message


class OrderPlaced(Event, part_of="Order"):
    __version__ = 3
    order_id: str
    total_amount: float
    currency: str


class Order(Aggregate, event_sourced=True):
    order_id: str = auto(identifier=True)
    total_amount: float | None = None
    currency: str | None = None
    status: str = "draft"

    @apply
    def on_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.total_amount = event.total_amount
        self.currency = event.currency
        self.status = "placed"


class UpcastV1ToV2(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2):
    """Version 1 had no currency, so the upcast sets USD."""

    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data


class UpcastV2ToV3(Upcaster, event_type=OrderPlaced, from_version=2, to_version=3):
    """Version 3 renamed the field 'amount' to 'total_amount'."""

    def upcast(self, data: dict) -> dict:
        data["total_amount"] = data.pop("amount")
        return data


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderPlaced)
    test_domain.register(UpcastV1ToV2)
    test_domain.register(UpcastV2ToV3)
    test_domain.init(traverse=False)


def _raw_message(
    type_string: str, version: int, data: dict, stream: str = "test::order-1"
) -> dict:
    """Build a message dict in the shape the event store holds."""
    return {
        "data": data,
        "metadata": {
            "headers": {
                "id": "msg-001",
                "type": type_string,
                "time": "2025-01-01T00:00:00+00:00",
                "stream": stream,
            },
            "envelope": {"specversion": "1.0"},
            "domain": {
                "fqn": "tests.upcaster.test_upcaster_deserialization.OrderPlaced",
                "kind": "EVENT",
                "origin_stream": None,
                "stream_category": "test::order",
                "version": version,
                "sequence_id": "0",
                "asynchronous": True,
            },
        },
    }


class TestV1EventUpcast:
    def test_v1_event_is_upcast_to_v3(self, test_domain):
        raw = _raw_message(
            "Test.OrderPlaced.v1",
            1,
            {"order_id": "order-1", "amount": 42.0},
        )
        msg = Message.deserialize(raw, validate=False)
        event = msg.to_domain_object()

        assert isinstance(event, OrderPlaced)
        assert event.order_id == "order-1"
        assert event.total_amount == 42.0
        assert event.currency == "USD"

    def test_v1_event_upcast_preserves_message_id(self, test_domain):
        raw = _raw_message(
            "Test.OrderPlaced.v1",
            1,
            {"order_id": "order-1", "amount": 42.0},
        )
        msg = Message.deserialize(raw, validate=False)
        event = msg.to_domain_object()

        assert event._metadata.headers.id == "msg-001"


class TestPayloadGivenToUpcast:
    def test_a_datetime_arrives_as_text(self, test_domain):
        received = []

        class Shipped(Event, part_of=Order):
            __version__ = 2
            order_id: str
            shipped_at: datetime
            carrier: str

        class AddCarrier(Upcaster, event_type=Shipped, from_version=1, to_version=2):
            def upcast(self, data: dict) -> dict:
                received.append(data["shipped_at"])
                return {**data, "carrier": "unknown"}

        test_domain.register(Shipped)
        test_domain.register(AddCarrier)
        test_domain.init(traverse=False)
        stored = Shipped(
            order_id="order-1",
            shipped_at=datetime(2025, 1, 1, tzinfo=UTC),
            carrier="DHL",
        ).payload
        del stored["carrier"]
        raw = _raw_message("Test.Shipped.v1", 1, stored)

        event = Message.deserialize(raw, validate=False).to_domain_object()

        [shipped_at] = received
        assert isinstance(shipped_at, str)
        assert datetime.fromisoformat(shipped_at) == datetime(2025, 1, 1, tzinfo=UTC)
        assert event.shipped_at == datetime(2025, 1, 1, tzinfo=UTC)

    def test_a_change_in_place_changes_the_data_of_the_message(self, test_domain):
        raw = _raw_message(
            "Test.OrderPlaced.v1",
            1,
            {"order_id": "order-1", "amount": 42.0},
        )
        msg = Message.deserialize(raw, validate=False)

        msg.to_domain_object()

        assert msg.data == {
            "order_id": "order-1",
            "total_amount": 42.0,
            "currency": "USD",
        }


class TestV2EventUpcast:
    def test_v2_event_is_upcast_to_v3(self, test_domain):
        raw = _raw_message(
            "Test.OrderPlaced.v2",
            2,
            {"order_id": "order-2", "amount": 99.99, "currency": "EUR"},
        )
        msg = Message.deserialize(raw, validate=False)
        event = msg.to_domain_object()

        assert isinstance(event, OrderPlaced)
        assert event.order_id == "order-2"
        assert event.total_amount == 99.99
        assert event.currency == "EUR"  # The v1 upcaster's default does not run.


class TestCurrentVersionNoUpcast:
    def test_v3_event_passes_through_unchanged(self, test_domain):
        raw = _raw_message(
            "Test.OrderPlaced.v3",
            3,
            {"order_id": "order-3", "total_amount": 50.0, "currency": "GBP"},
        )
        msg = Message.deserialize(raw, validate=False)
        event = msg.to_domain_object()

        assert isinstance(event, OrderPlaced)
        assert event.order_id == "order-3"
        assert event.total_amount == 50.0
        assert event.currency == "GBP"


class TestUnknownTypeStringRaisesError:
    def test_completely_unknown_type(self, test_domain):
        raw = _raw_message(
            "Test.NonExistent.v1",
            1,
            {"foo": "bar"},
        )
        msg = Message.deserialize(raw, validate=False)

        with pytest.raises(DeserializationError, match="is not registered"):
            msg.to_domain_object()


class TestUpcastWorksWithEventStore:
    def test_round_trip_through_event_store(self, test_domain):
        store = test_domain.event_store._adapter

        store.write_message(
            "test::order-order-rt",
            "Test.OrderPlaced.v1",
            {"order_id": "order-rt", "amount": 77.77},
            {
                "headers": {
                    "id": "evt-rt-001",
                    "type": "Test.OrderPlaced.v1",
                    "time": "2025-01-01T00:00:00+00:00",
                    "stream": "test::order-order-rt",
                },
                "envelope": {"specversion": "1.0"},
                "domain": {
                    "fqn": "tests.upcaster.test_upcaster_deserialization.OrderPlaced",
                    "kind": "EVENT",
                    "origin_stream": None,
                    "stream_category": "test::order",
                    "version": 1,
                    "sequence_id": "0",
                    "asynchronous": True,
                },
            },
        )

        messages = test_domain.event_store.read("test::order-order-rt")
        assert len(messages) == 1

        event = messages[0].to_domain_object()
        assert isinstance(event, OrderPlaced)
        assert event.order_id == "order-rt"
        assert event.total_amount == 77.77
        assert event.currency == "USD"
