def build():
    from protean.core.aggregate import BaseAggregate

    def echo(BaseAggregate):
        return BaseAggregate

    return BaseAggregate, echo
