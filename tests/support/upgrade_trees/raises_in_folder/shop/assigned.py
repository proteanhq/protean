import pytest

from protean import value_object_from_entity
from shop.domain import shop
from shop.items import OrderItem

ItemVO = value_object_from_entity(OrderItem)

with pytest.raises(Exception):
    shop.register(ItemVO)
