from protean import Aggregate
from protean.domain import Domain
from protean.fields.simple import String

domain = Domain(name="TEST_DRAIN")


class Widget(Aggregate):
    name = String(max_length=50, required=True)
