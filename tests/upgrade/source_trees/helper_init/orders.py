from protean.core.aggregate import BaseAggregate
from protean.fields import String

from . import setup
from .domain import shop
from .exports import begin


class Order(BaseAggregate):
    name = String(max_length=50)


shop.register(Order)
setup.start(shop)
__all__ = ["begin", "setup"]
