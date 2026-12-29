import pytest

from protean import Aggregate
from protean.exceptions import ConfigurationError


def test_orders(test_domain):
    class Order(Aggregate):
        pass

    with pytest.raises(ConfigurationError):
        test_domain.register(Order, nonsense=3)
