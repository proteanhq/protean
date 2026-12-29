import pytest

from protean import Aggregate, Domain
from protean.exceptions import ConfigurationError

shop = Domain(name="Shop")


class Order(Aggregate):
    pass


def test_orders(test_domain):
    with pytest.raises(ConfigurationError):
        shop.register(Order, nonsense=3)
