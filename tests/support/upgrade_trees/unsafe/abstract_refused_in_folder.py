import pytest

from protean import Domain
from protean.exceptions import IncorrectUsageError

shop = Domain(name="Shop")


@shop.aggregate(abstract=True)
class Base:
    pass


def test_orders(test_domain):
    with pytest.raises(IncorrectUsageError):
        shop.register(Base)
