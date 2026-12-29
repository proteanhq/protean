import sys
from types import ModuleType

from protean import Aggregate


class Product(Aggregate):
    name: str | None = None


wrapper = ModuleType(__name__)
wrapper.__file__ = __file__
wrapper.Product = Product
sys.modules[__name__] = wrapper
