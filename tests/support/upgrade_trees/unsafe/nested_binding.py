from protean.core.aggregate import BaseAggregate


def outer():
    def inner():
        BaseAggregate = 1
        return BaseAggregate

    return BaseAggregate, inner
