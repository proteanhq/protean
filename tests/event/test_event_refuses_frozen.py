"""An event takes no `frozen` field."""

import pytest

from protean import Event
from protean.exceptions import IncorrectUsageError
from protean.fields import String, field


def test_field_form_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class OrderPlaced(Event):
            channel: str = field(frozen=True)

    assert str(exc.value) == (
        "Field `channel` of `OrderPlaced` declares `frozen`. An event never "
        "changes after it is built, so `frozen` adds nothing. Remove `frozen`."
    )


def test_legacy_form_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class OrderPlaced(Event):
            channel = String(frozen=True)

    assert "Field `channel` of `OrderPlaced` declares `frozen`" in str(exc.value)


def test_frozen_false_is_accepted():
    class OrderPlaced(Event):
        channel: str = field(frozen=False)

    assert OrderPlaced.__protean_field_meta__["channel"].frozen is False
