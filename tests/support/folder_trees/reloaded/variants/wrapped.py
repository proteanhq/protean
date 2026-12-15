import sys
from types import ModuleType

from protean import Aggregate
from protean.fields import String


class Product(Aggregate):
    name = String()


wrapper = ModuleType(__name__)
wrapper.__file__ = __file__
wrapper.Product = Product
sys.modules[__name__] = wrapper
