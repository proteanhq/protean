def make(BaseAggregate):
    before = BaseAggregate
    from protean.core.aggregate import BaseAggregate

    return before, BaseAggregate
