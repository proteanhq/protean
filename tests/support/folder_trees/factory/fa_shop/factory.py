from protean import Aggregate
from protean.fields import String


def make_aggregate() -> type:
    class Late(Aggregate):
        name = String()

    return Late
