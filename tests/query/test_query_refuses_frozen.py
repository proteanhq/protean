"""A query takes no `frozen` field."""

import pytest

from protean import Query
from protean.exceptions import IncorrectUsageError
from protean.fields import field


def test_field_form_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class FindOrder(Query):
            channel: str = field(frozen=True)

    assert str(exc.value) == (
        "Field `channel` of `FindOrder` declares `frozen`. A query never "
        "changes after it is built, so `frozen` adds nothing. Remove `frozen`."
    )


def test_legacy_form_raises():
    with pytest.raises(IncorrectUsageError) as exc:

        class FindOrder(Query):
            channel: str | None = field(frozen=True, default=None)

    assert "Field `channel` of `FindOrder` declares `frozen`" in str(exc.value)


def test_frozen_false_is_accepted():
    class FindOrder(Query):
        channel: str = field(frozen=False)

    assert FindOrder.__protean_field_meta__["channel"].frozen is False
