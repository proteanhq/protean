from protean import Aggregate
from tests.support.folder_trees.links import imports

imports[__file__] = imports.get(__file__, 0) + 1


class Order(Aggregate):
    name: str | None = None
