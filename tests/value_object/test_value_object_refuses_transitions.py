"""A value object takes no transition map."""

from enum import Enum

import pytest

from protean import ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import FieldSpec, field


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


MESSAGE = (
    "Value Objects are immutable and cannot have status fields with "
    "transitions. Remove `transitions` (field 'status')"
)


def test_field_form_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class Snapshot(ValueObject):
            status: OrderStatus = field(
                transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]}
            )

    assert str(exc.value) == MESSAGE


def test_field_form_with_an_empty_map_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class Snapshot(ValueObject):
            status: OrderStatus = field(transitions={})

    assert str(exc.value) == MESSAGE


def test_a_status_field_spec_with_an_empty_map_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class Snapshot(ValueObject):
            status = FieldSpec(
                str, field_kind="status", choices=OrderStatus, transitions={}
            )

    assert str(exc.value) == MESSAGE
