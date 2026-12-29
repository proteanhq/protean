import pytest

from protean import Aggregate
from protean.exceptions import ConfigurationError


def test_orders(test_domain):
    class Base(Aggregate):
        pass

    with pytest.raises(ConfigurationError):
        test_domain.register(Base, abstract=True, nonsense=3)
