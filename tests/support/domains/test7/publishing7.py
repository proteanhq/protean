from protean import Aggregate
from protean.domain import Domain
from protean.fields.simple import String

domain = Domain(name="TEST7")


class Article(Aggregate):
    title = String(max_length=100, required=True)
