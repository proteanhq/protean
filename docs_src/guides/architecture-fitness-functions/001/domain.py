# --8<-- [start:full]
from protean import Aggregate, Domain, Index

domain = Domain(name="Notes")


class Note(
    Aggregate,
    indexes=[Index("body")],
    suppress_checks=["UNBOUNDED_INDEXED_STRING"],
):
    body: bytes


# --8<-- [end:full]

domain.init()
