from protean import Aggregate, Domain, Index
from protean.fields import field

domain = Domain(name="app")


# --8<-- [start:compliant]
class Article(Aggregate, indexes=[Index("slug")]):
    slug: str | None = field(max_length=120, default=None)  # bounded; indexed -> no finding
    body: str | None = None  # unbounded but not indexed -> no finding


# --8<-- [end:compliant]

domain.init()
