from protean import Aggregate
from protean.domain import Domain
from protean.fields import field

domain = Domain(name="TEST7")


class Article(Aggregate):
    title: str = field(max_length=100)
