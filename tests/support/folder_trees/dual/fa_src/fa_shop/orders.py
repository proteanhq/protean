from protean.core.aggregate import BaseAggregate
from protean.fields import String
from tests.support.folder_trees.links import imports

imports[__file__] = imports.get(__file__, 0) + 1


class Order(BaseAggregate):
    name = String()
