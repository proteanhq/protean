"""An event takes no transition map."""

from enum import Enum

import pytest

from protean.core.event import BaseEvent
from protean.exceptions import IncorrectUsageError
from protean.fields import Status, field


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


TRANSITIONS = {OrderStatus.DRAFT: [OrderStatus.PLACED]}


def test_field_form_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class PlaceOrder(BaseEvent):
            status: OrderStatus = field(transitions=TRANSITIONS)

    assert str(exc.value) == (
        "Field `status` of `PlaceOrder` declares `transitions`. An event "
        "never changes after it is built, so it takes no transition map. "
        "Remove `transitions`."
    )


def test_status_form_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class PlaceOrder(BaseEvent):
            status = Status(OrderStatus, transitions=TRANSITIONS)

    assert "Field `status` of `PlaceOrder` declares `transitions`" in str(exc.value)


def test_empty_map_raises():
    with pytest.raises(IncorrectUsageError):

        class PlaceOrder(BaseEvent):
            status: OrderStatus = field(transitions={})


def test_status_field_with_no_map_is_accepted():
    class PlaceOrder(BaseEvent):
        status = Status(OrderStatus)
        kind: OrderStatus = field(default=OrderStatus.DRAFT)

    assert "status" in PlaceOrder.__protean_field_meta__
