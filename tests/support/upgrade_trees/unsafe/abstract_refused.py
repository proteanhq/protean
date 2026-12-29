import pytest

from protean import Aggregate
from protean.exceptions import IncorrectUsageError


def test_orders(test_domain):
    class Base(Aggregate):
        pass

    test_domain.register(Base, abstract=True)
    with pytest.raises(IncorrectUsageError):
        test_domain.register(Base)
