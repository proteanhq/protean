from protean.core.aggregate import BaseAggregate


def is_aggregate(cls):
    if issubclass(cls, BaseAggregate):
        return True
    for base in (BaseAggregate,):
        print(base)
    return False
