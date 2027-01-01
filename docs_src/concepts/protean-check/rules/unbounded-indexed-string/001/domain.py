# --8<-- [start:flagged]
from protean import Aggregate, Domain, Index

domain = Domain(name="app")


class Note(Aggregate, indexes=[Index("body")]):
    body: bytes  # no length; indexed -> UNBOUNDED_INDEXED_STRING


# --8<-- [end:flagged]

domain.init()
