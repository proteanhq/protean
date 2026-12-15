from protean import Aggregate, Domain, Index
from protean.fields import String, Text

domain = Domain(name="app")


# --8<-- [start:compliant]
class Article(Aggregate, indexes=[Index("slug")]):
    slug = String(max_length=120)  # bounded; indexed -> no finding
    body = Text()  # unbounded but not indexed -> no finding


# --8<-- [end:compliant]

domain.init()
