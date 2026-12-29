from protean import Aggregate
from tests.support.folder_trees.links import domains


class Order(Aggregate, domain=domains["other"]):
    name: str | None = None
