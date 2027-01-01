"""A command takes no transition map."""

from enum import Enum

import pytest

from protean import Command
from protean.exceptions import IncorrectUsageError
from protean.fields import FieldSpec, field


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


TRANSITIONS = {OrderStatus.DRAFT: [OrderStatus.PLACED]}


def test_field_form_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class PlaceOrder(Command):
            status: OrderStatus = field(transitions=TRANSITIONS)

    assert str(exc.value) == (
        "Field `status` of `PlaceOrder` declares `transitions`. A command "
        "never changes after it is built, so it takes no transition map. "
        "Remove `transitions`."
    )


def test_status_field_spec_form_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class PlaceOrder(Command):
            status = FieldSpec(
                str,
                field_kind="status",
                choices=OrderStatus,
                transitions=TRANSITIONS,
            )

    assert "Field `status` of `PlaceOrder` declares `transitions`" in str(exc.value)


def test_empty_map_raises():
    with pytest.raises(IncorrectUsageError):

        class PlaceOrder(Command):
            status: OrderStatus = field(transitions={})


def test_status_field_spec_with_no_map_is_accepted():
    class PlaceOrder(Command):
        status = FieldSpec(str, field_kind="status", choices=OrderStatus)
        kind: OrderStatus = field(default=OrderStatus.DRAFT)

    assert "status" in PlaceOrder.__protean_field_meta__
