import pytest

from protean import Aggregate, Domain
from protean.exceptions import ConfigurationError

shop = Domain(name="Shop")


class Base(Aggregate):
    pass


def test_orders():
    with pytest.raises(ConfigurationError):
        shop.register(Base, abstract=True, nonsense=3)
