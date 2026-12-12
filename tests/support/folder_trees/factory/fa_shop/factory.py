from protean.core.aggregate import BaseAggregate
from protean.fields import String


def make_aggregate() -> type:
    class Late(BaseAggregate):
        name = String()

    return Late
