# A submodule of the ``shop_package.py`` package. Its aggregate names a child
# entity that does not exist, so only the package domain's init() fails.
from protean import Aggregate
from protean.fields import field


class Basket(Aggregate):
    items: list["Missing"] = field(default_factory=list)  # noqa: F821
