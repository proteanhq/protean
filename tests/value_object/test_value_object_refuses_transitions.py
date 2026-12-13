"""A value object takes no transition map."""

from enum import Enum

import pytest

from protean.core.value_object import BaseValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import Status, field


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


MESSAGE = (
    "Value Objects are immutable and cannot have status fields with "
    "transitions (field 'status')"
)


def test_field_form_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class Snapshot(BaseValueObject):
            status: OrderStatus = field(
                transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]}
            )

    assert str(exc.value) == MESSAGE


def test_field_form_with_an_empty_map_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class Snapshot(BaseValueObject):
            status: OrderStatus = field(transitions={})

    assert str(exc.value) == MESSAGE


def test_status_with_an_empty_map_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class Snapshot(BaseValueObject):
            status = Status(OrderStatus, transitions={})

    assert str(exc.value) == MESSAGE
