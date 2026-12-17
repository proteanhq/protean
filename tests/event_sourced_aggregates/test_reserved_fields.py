"""Removing a field from an event-sourced aggregate is safe only when ``reserved`` names it.

A retained ``@apply`` handler for a retired event can still assign the removed
name.
"""

from uuid import uuid4

import pytest
from pydantic import ValidationError as PydanticValidationError

from protean import Aggregate, Entity, Event, ValueObject
from protean.core.aggregate import apply
from protean.exceptions import IncorrectUsageError
from protean.fields import Float, HasMany, Identifier, String
from protean.fields import ValueObject as ValueObjectField


class OrderPlaced(Event, part_of="Order"):
    order_id: Identifier(required=True)
    amount: Float(required=True)


class OrderNoted(Event, part_of="Order"):
    """A retired event whose handler is kept so history still replays.

    Its payload still carries ``note``, a field since removed from the aggregate.
    """

    order_id: Identifier(required=True)
    note: String(required=True)


class OrderTypoed(Event, part_of="Order"):
    order_id: Identifier(required=True)
    value: String(required=True)


class Address(ValueObject):
    street: String(max_length=100)
    zip_code: String(max_length=10)


class LineItem(Entity):
    name: String(max_length=50)


class Order(Aggregate, event_sourced=True, reserved=["note"]):
    order_id: Identifier(identifier=True)
    amount: Float()

    @apply
    def placed(self, event: OrderPlaced):
        self.order_id = event.order_id
        self.amount = event.amount

    @apply
    def noted(self, event: OrderNoted):
        # ``note`` is removed from the aggregate and reserved, so replay drops
        # this assignment.
        self.note = event.note

    @apply
    def typoed(self, event: OrderTypoed):
        # ``ghost`` is neither a field nor reserved. Replay must still raise on it.
        self.ghost = event.value


class FieldOverReservedName(Aggregate, event_sourced=True, reserved=["note"]):
    bad_id: Identifier(identifier=True)
    note: String()


class ValueObjectOverReservedName(Aggregate, event_sourced=True, reserved=["address"]):
    bad_id: Identifier(identifier=True)
    address = ValueObjectField(Address)


class AssociationOverReservedName(Aggregate, event_sourced=True, reserved=["items"]):
    bad_id: Identifier(identifier=True)
    items = HasMany(LineItem)


class ReservingANonString(Aggregate, event_sourced=True, reserved=["note", 123]):
    bad_id: Identifier(identifier=True)


class ReservingAScalar(Aggregate, event_sourced=True, reserved=123):
    bad_id: Identifier(identifier=True)


class ReservingAPrivateName(Aggregate, event_sourced=True, reserved=["_replaying"]):
    bad_id: Identifier(identifier=True)


class ReservingANonIdentifier(Aggregate, event_sourced=True, reserved=["", "note"]):
    bad_id: Identifier(identifier=True)


class Wrapped(Aggregate, event_sourced=True, reserved="note"):
    wrapped_id: Identifier(identifier=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderPlaced)
    test_domain.register(OrderNoted)
    test_domain.register(OrderTypoed)
    test_domain.init(traverse=False)


def _placed():
    return OrderPlaced(order_id=str(uuid4()), amount=100.0)


def test_replay_drops_assignment_to_a_reserved_name():
    placed = _placed()
    noted = OrderNoted(order_id=placed.order_id, note="a kept note")

    order = Order.from_events([placed, noted])

    assert order.order_id == placed.order_id
    assert order.amount == 100.0
    # The reserved name never lands on the rebuilt aggregate.
    assert not hasattr(order, "note")


def test_snapshot_catchup_replay_also_drops_with_invariant_checks_enabled():
    # Snapshot catch-up applies events through ``_apply`` with invariant checks
    # on. ``__setattr__`` drops the assignment when the replay flag is set and
    # the name is in ``meta_.reserved``. ``_disable_invariant_checks`` plays no
    # part.
    placed = _placed()
    order = Order.from_events([placed])
    # After ``from_events`` the aggregate is live: invariant checks are on.
    assert order._disable_invariant_checks is False

    order._apply(OrderNoted(order_id=placed.order_id, note="caught up"))

    assert not hasattr(order, "note")
    # The flag is reset after the event applies.
    assert order._replaying is False


def test_live_path_still_raises_on_a_removed_field():
    """The live path sets no replay flag, so the assignment to the removed field raises."""
    placed = _placed()
    order = Order.from_events([placed])

    with pytest.raises(PydanticValidationError, match="no_such_attribute"):
        order.raise_(OrderNoted(order_id=placed.order_id, note="live write"))


def test_replay_still_raises_on_a_name_that_is_neither_field_nor_reserved():
    placed = _placed()
    typoed = OrderTypoed(order_id=placed.order_id, value="oops")

    with pytest.raises(PydanticValidationError, match="no_such_attribute"):
        Order.from_events([placed, typoed])


def test_replaying_flag_is_reset_when_a_handler_raises_mid_apply():
    # The ``finally`` in ``_apply`` resets ``_replaying`` when the handler
    # raises. A later live write to a removed field then still raises.
    placed = _placed()
    order = Order.from_events([placed])

    with pytest.raises(PydanticValidationError):
        order._apply(OrderTypoed(order_id=placed.order_id, value="oops"))

    assert order._replaying is False
    with pytest.raises(PydanticValidationError, match="no_such_attribute"):
        order.raise_(OrderNoted(order_id=placed.order_id, note="live write"))


def test_declaring_a_field_over_a_reserved_name_raises(test_domain):
    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(FieldOverReservedName)

    assert "reserved" in str(exc.value)


def test_declaring_a_value_object_field_over_a_reserved_name_raises(test_domain):
    """A value-object field appears in ``declared_fields`` but not in ``model_fields``.

    The collision check scans ``declared_fields``, or every replay would drop
    ``address``.
    """
    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(ValueObjectOverReservedName)

    assert "reserved" in str(exc.value)


def test_declaring_an_association_field_over_a_reserved_name_raises(test_domain):
    """A ``HasMany`` field also appears only in ``declared_fields``."""
    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(AssociationOverReservedName)

    assert "reserved" in str(exc.value)


def test_reserved_rejects_a_non_string_element(test_domain):
    with pytest.raises(IncorrectUsageError, match="field names"):
        test_domain.register(ReservingANonString)


def test_reserved_rejects_a_scalar(test_domain):
    """A non-iterable value reports the same usage error as a non-string element."""
    # Building the tuple from a scalar raises `TypeError`, which must not reach
    # the caller.
    with pytest.raises(IncorrectUsageError, match="field names"):
        test_domain.register(ReservingAScalar)


def test_reserved_rejects_a_private_name(test_domain):
    # Reserving `_replaying` would make `__setattr__` drop the `finally` reset
    # in `_apply`. Every aggregate of the class would then stay in replay mode.
    with pytest.raises(IncorrectUsageError, match="not field names"):
        test_domain.register(ReservingAPrivateName)


def test_reserved_rejects_a_name_that_is_not_an_identifier(test_domain):
    with pytest.raises(IncorrectUsageError, match="not field names"):
        test_domain.register(ReservingANonIdentifier)


def test_reserved_accepts_a_bare_string(test_domain):
    test_domain.register(Wrapped)

    assert Wrapped.meta_.reserved == ("note",)
