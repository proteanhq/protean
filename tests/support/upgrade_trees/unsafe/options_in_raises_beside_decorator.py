import pytest

from protean.exceptions import ConfigurationError


def test_orders(test_domain):
    @test_domain.aggregate
    class Order:
        pass

    with pytest.raises(ConfigurationError):
        test_domain.register(Order, nonsense=3)
