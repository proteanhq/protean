import pytest

from protean.exceptions import ConfigurationError


def test_orders(test_domain):
    with pytest.raises(ConfigurationError):

        @test_domain.aggregate(abstract=True, nonsense=3)
        class Base:
            pass
