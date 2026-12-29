from protean import Aggregate
from protean.domain import Domain
from protean.fields import field

domain = Domain(name="TEST_DRAIN")


class Widget(Aggregate):
    name: str = field(max_length=50)
