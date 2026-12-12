from protean.core.aggregate import BaseAggregate
from protean.fields import String
from tests.support.folder_trees.links import domains


class Order(BaseAggregate, domain=domains["other"]):
    name = String()
