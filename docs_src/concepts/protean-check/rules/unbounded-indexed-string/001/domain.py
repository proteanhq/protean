# --8<-- [start:flagged]
from protean import Aggregate, Domain, Index
from protean.fields import Text

domain = Domain(name="app")


class Note(Aggregate, indexes=[Index("body")]):
    body = Text()  # unbounded; indexed -> UNBOUNDED_INDEXED_STRING


# --8<-- [end:flagged]

domain.init()
