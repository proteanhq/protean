import pytest
import shop
from example import example

from tests.helpers import helper


@pytest.mark.parametrize("items", [1, 2])
def test_total(items: int) -> None:
    assert shop.Basket().total * items == 6 * items


class TestBasket:
    def test_weight(self) -> None:
        assert shop.Basket().weight() == 2


def test_discount() -> None:
    assert shop.discount(3) == 2


def test_helper() -> None:
    assert helper() == 1


def test_example() -> None:
    assert example() == 1
