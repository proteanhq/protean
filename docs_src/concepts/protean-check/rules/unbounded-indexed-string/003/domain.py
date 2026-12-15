from protean import Aggregate, Domain, Index
from protean.fields import Text

domain = Domain(name="app")


# --8<-- [start:suppressed]
class Note(
    Aggregate,
    indexes=[Index("body")],
    suppress_checks=["UNBOUNDED_INDEXED_STRING"],
):
    body = Text()


# --8<-- [end:suppressed]

domain.init()
