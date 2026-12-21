"""A value object applies the ``field()`` rules of a list that names its item by a string."""

import pytest

from protean import ValueObject
from protean.exceptions import ValidationError
from protean.fields import field


class Purse(ValueObject):
    # ``Coin`` is declared below, so the item name stays a string when the
    # class is created.
    coins: list["Coin"] = field(default_factory=list, max_length=1)


class Coin(ValueObject):
    value: int


def test_a_quoted_list_applies_max_length_before_domain_init():
    with pytest.raises(ValidationError) as exc:
        Purse(coins=[Coin(value=1), Coin(value=2)])

    assert "coins" in exc.value.messages
