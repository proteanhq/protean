"""A value object takes no `frozen` field."""

import pytest

from protean import ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import FieldSpec, field

MESSAGE = (
    "Value Objects are immutable, so `frozen` adds nothing. "
    "Remove `frozen` (field 'channel')"
)


def test_field_form_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class Address(ValueObject):
            channel: str = field(frozen=True)

    assert str(exc.value) == MESSAGE


def test_an_assigned_field_spec_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class Address(ValueObject):
            channel = FieldSpec(str, frozen=True)

    assert str(exc.value) == MESSAGE


def test_a_field_spec_in_the_annotation_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class Address(ValueObject):
            channel: FieldSpec(str, frozen=True)

    assert str(exc.value) == MESSAGE


def test_a_field_spec_in_a_deferred_annotation_raises():
    # A string annotation is what ``from __future__ import annotations`` yields.
    with pytest.raises(IncorrectUsageError) as exc:

        class Address(ValueObject):
            channel: "FieldSpec(str, frozen=True)"

    assert str(exc.value) == MESSAGE


def test_frozen_false_is_accepted():
    class Address(ValueObject):
        channel: str = field(frozen=False)

    assert Address.__protean_field_meta__["channel"].frozen is False
