from datetime import UTC, datetime
from typing import Any

import pytest

from protean import Aggregate, Command, Event
from protean.fields import FieldSpec, field
from protean.utils.eventing import MessageHeaders, Metadata


class Order(Aggregate):
    note: str | None = None


class OrderPlaced(Event, part_of=Order):
    order_id: str = field(identifier=True)
    note: str | None = None


class OrderNoted(Event, part_of=Order):
    order_id: str = field(identifier=True)
    note: str | None = None


class OrderPriced(Event, part_of=Order):
    order_id: str = field(identifier=True)
    price: float | None = None
    tags: list[Any] = field(default_factory=list)
    extras: dict[str, Any] | list[Any] = field(default_factory=dict)


class PlaceOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)
    note: str | None = None


class Opaque:
    """A type with neither ``to_dict`` nor ``model_dump``, so JSON cannot encode it."""


class EqualsOne(Opaque):
    """An unencodable value that compares equal to ``1``."""

    def __eq__(self, other: object) -> bool:
        return other == 1

    __hash__ = None


class OrderWrapped(Event, part_of=Order):
    order_id: str = field(identifier=True)
    # A legal annotation holds no value that JSON cannot encode.
    blob: FieldSpec(Any, required=True)


class OrderCounted(Event, part_of=Order):
    order_id: str = field(identifier=True)
    count: int | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderPlaced)
    test_domain.register(OrderNoted)
    test_domain.register(OrderPriced)
    test_domain.register(PlaceOrder)
    test_domain.register(OrderWrapped)
    test_domain.register(OrderCounted)
    test_domain.init(traverse=False)


def _raised_event(note: str) -> OrderPlaced:
    order = Order(note="n")
    order.raise_(OrderPlaced(order_id=order.id, note=note))
    return order._events[0]


def _copy(event: OrderPlaced, **changes) -> OrderPlaced:
    # A separate metadata object with the same id and another time.
    metadata = Metadata(
        headers=MessageHeaders(
            id=event._metadata.headers.id,
            time=datetime(2000, 1, 1, tzinfo=UTC),
        )
    )
    return OrderPlaced(**{**event.payload, **changes}, _metadata=metadata)


def _processed_command(test_domain, note: str) -> PlaceOrder:
    return test_domain._enrich_command(PlaceOrder(order_id="1", note=note), True)


def _command_copy(command: PlaceOrder, **changes) -> PlaceOrder:
    return PlaceOrder(**{**command.payload, **changes}, _metadata=command._metadata)


class TestMessagesWithDifferentPayloads:
    def test_unraised_events_are_unequal(self):
        a = OrderPlaced(order_id="1", note="x")
        b = OrderPlaced(order_id="2", note="y")

        assert a != b

    def test_unraised_commands_are_unequal(self):
        assert PlaceOrder(order_id="1") != PlaceOrder(order_id="2")

    def test_raised_event_and_copy_with_changed_payload_are_unequal(self):
        raised = _raised_event("first")
        changed = _copy(raised, note="changed")

        assert raised._metadata.headers.id is not None
        assert changed._metadata.headers.id == raised._metadata.headers.id
        assert raised != changed

    def test_processed_command_and_copy_with_changed_payload_are_unequal(
        self, test_domain
    ):
        processed = _processed_command(test_domain, "first")
        changed = _command_copy(processed, note="changed")

        assert processed._metadata.headers.id is not None
        assert changed._metadata.headers.id == processed._metadata.headers.id
        assert processed != changed


class TestMessagesWithDifferentIds:
    def test_raised_events_with_one_payload_and_different_ids_are_unequal(self):
        order = Order(note="n")
        order.raise_(OrderPlaced(order_id=order.id, note="same"))
        order.raise_(OrderPlaced(order_id=order.id, note="same"))
        first, second = order._events

        assert first.payload == second.payload
        assert first._metadata.headers.id != second._metadata.headers.id
        assert first != second


class TestMessagesOfDifferentClasses:
    def test_messages_of_different_classes_with_one_payload_are_unequal(self):
        placed = OrderPlaced(order_id="1", note="x")
        noted = OrderNoted(order_id="1", note="x")

        assert placed.payload == noted.payload
        assert placed != noted

    @pytest.mark.parametrize("other", [1, None, {}, "x", object()])
    def test_message_and_non_message_are_unequal(self, other):
        assert OrderPlaced(order_id="1", note="x") != other


class TestEqualMessagesHashEqual:
    def test_unraised_events_with_one_payload(self):
        a = OrderPlaced(order_id="1", note="x")
        b = OrderPlaced(order_id="1", note="x")

        assert a == b
        assert hash(a) == hash(b)

    def test_raised_event_and_copy(self):
        raised = _raised_event("first")
        copy = _copy(raised)

        assert copy._metadata.headers.time != raised._metadata.headers.time
        assert raised == copy
        assert hash(raised) == hash(copy)

    def test_commands_with_one_payload(self):
        a = PlaceOrder(order_id="1", note="x")
        b = PlaceOrder(order_id="1", note="x")

        assert a == b
        assert hash(a) == hash(b)

    def test_processed_command_and_copy(self, test_domain):
        processed = _processed_command(test_domain, "first")
        copy = _command_copy(processed)

        assert processed == copy
        assert hash(processed) == hash(copy)


class TestPayloadsThatJsonWritesDifferently:
    """Python ``==`` matches these values, and JSON writes them differently."""

    @pytest.mark.parametrize(
        "first, second",
        [
            ({"price": 0.0}, {"price": -0.0}),
            ({"tags": [1]}, {"tags": [1.0]}),
            ({"tags": [1]}, {"tags": [True]}),
            ({"extras": {"a": 1}}, {"extras": {"a": 1.0}}),
            ({"extras": {"a": 1}}, {"extras": {"a": True}}),
        ],
    )
    def test_messages_are_unequal(self, first, second):
        a = OrderPriced(order_id="1", **first)
        b = OrderPriced(order_id="1", **second)

        assert hash(a) != hash(b)
        assert a != b


class TestPayloadsJsonCannotEncode:
    def test_messages_with_one_value_are_equal(self):
        blob = Opaque()
        a = OrderWrapped(order_id="1", blob=blob)
        b = OrderWrapped(order_id="1", blob=blob)

        assert a == b
        with pytest.raises(TypeError):
            hash(a)

    def test_messages_with_different_values_are_unequal(self):
        a = OrderWrapped(order_id="1", blob=Opaque())
        b = OrderWrapped(order_id="1", blob=Opaque())

        assert a != b

    def test_unencodable_value_and_encodable_value_it_equals_are_unequal(self):
        # Only the second message hashes, so equal messages would break the
        # hash contract.
        a = OrderWrapped(order_id="1", blob=EqualsOne())
        b = OrderWrapped(order_id="1", blob=1)

        assert a.payload == b.payload
        assert a != b
        assert b != a

    def test_messages_with_one_int_past_the_digit_limit_are_equal(self):
        # JSON raises ValueError on an int longer than the int-to-str digit limit.
        a = OrderCounted(order_id="1", count=10**5000)
        b = OrderCounted(order_id="1", count=10**5000)

        assert a == b
        with pytest.raises(ValueError):
            hash(a)


class TestMessagesInSets:
    def test_two_equal_messages_make_one_member(self):
        messages = {
            OrderPlaced(order_id="1", note="x"),
            OrderPlaced(order_id="1", note="x"),
        }

        assert len(messages) == 1

    def test_two_unequal_messages_with_one_hash_make_two_members(self):
        # One payload gives one hash, so the set keeps both only because
        # ``__eq__`` returns False for different ids.
        order = Order(note="n")
        order.raise_(OrderPlaced(order_id=order.id, note="same"))
        order.raise_(OrderPlaced(order_id=order.id, note="same"))

        assert len(set(order._events)) == 2
