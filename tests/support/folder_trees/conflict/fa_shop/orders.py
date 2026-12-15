from protean import Aggregate
from protean.fields import String
from tests.support.folder_trees.links import domains


class Order(Aggregate, domain=domains["other"]):
    name = String()
