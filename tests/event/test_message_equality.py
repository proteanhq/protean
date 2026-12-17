import pytest

from protean import Aggregate, Command, Event
from protean.fields import Identifier, String


class Order(Aggregate):
    note: String()


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(identifier=True)
    note: String()


class OrderNoted(Event, part_of=Order):
    order_id: Identifier(identifier=True)
    note: String()


class PlaceOrder(Command, part_of=Order):
    order_id: Identifier(identifier=True)
    note: String()


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderPlaced)
    test_domain.register(OrderNoted)
    test_domain.register(PlaceOrder)
    test_domain.init(traverse=False)


def _raised_event(note: str) -> OrderPlaced:
    order = Order(note="n")
    order.raise_(OrderPlaced(order_id=order.id, note=note))
    return order._events[0]


def _copy(event: OrderPlaced, **changes) -> OrderPlaced:
    return OrderPlaced(**{**event.payload, **changes}, _metadata=event._metadata)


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


class TestEqualMessagesHashEqual:
    def test_unraised_events_with_one_payload(self):
        a = OrderPlaced(order_id="1", note="x")
        b = OrderPlaced(order_id="1", note="x")

        assert a == b
        assert hash(a) == hash(b)

    def test_raised_event_and_copy(self):
        raised = _raised_event("first")
        copy = _copy(raised)

        assert raised == copy
        assert hash(raised) == hash(copy)

    def test_commands_with_one_payload(self):
        a = PlaceOrder(order_id="1", note="x")
        b = PlaceOrder(order_id="1", note="x")

        assert a == b
        assert hash(a) == hash(b)


class TestMessagesInSets:
    def test_two_equal_messages_make_one_member(self):
        messages = {
            OrderPlaced(order_id="1", note="x"),
            OrderPlaced(order_id="1", note="x"),
        }

        assert len(messages) == 1

    def test_two_unequal_messages_make_two_members(self):
        messages = {
            OrderPlaced(order_id="1", note="x"),
            OrderPlaced(order_id="2", note="y"),
        }

        assert len(messages) == 2

    def test_two_unequal_messages_with_one_hash_make_two_members(self):
        # One payload gives one hash, so the set keeps both only when
        # ``__eq__`` tells the two ids apart.
        order = Order(note="n")
        order.raise_(OrderPlaced(order_id=order.id, note="same"))
        order.raise_(OrderPlaced(order_id=order.id, note="same"))

        assert len(set(order._events)) == 2
