# A submodule of the ``shop_package.py`` package. Its aggregate names a child
# entity that does not exist, so only the package domain's init() fails.
from protean import Aggregate
from protean.fields import HasMany


class Basket(Aggregate):
    items = HasMany("Missing")
