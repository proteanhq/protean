from protean.core.aggregate import BaseAggregate


def first(BaseAggregate):
    return BaseAggregate


class Legacy(BaseAggregate):
    pass
