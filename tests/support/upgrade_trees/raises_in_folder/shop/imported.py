import pytest

from shop.domain import shop
from shop.items import Order

with pytest.raises(Exception):
    shop.register(Order)
