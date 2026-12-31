"""A command takes no `frozen` field."""

import pytest

from protean import Command
from protean.exceptions import IncorrectUsageError
from protean.fields import FieldSpec, field


def test_field_form_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class PlaceOrder(Command):
            channel: str = field(frozen=True)

    assert str(exc.value) == (
        "Field `channel` of `PlaceOrder` declares `frozen`. A command never "
        "changes after it is built, so `frozen` adds nothing. Remove `frozen`."
    )


def test_field_spec_form_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class PlaceOrder(Command):
            channel = FieldSpec(str, frozen=True)

    assert "Field `channel` of `PlaceOrder` declares `frozen`" in str(exc.value)


def test_frozen_false_is_accepted():
    class PlaceOrder(Command):
        channel: str = field(frozen=False)

    assert PlaceOrder.__protean_field_meta__["channel"].frozen is False
