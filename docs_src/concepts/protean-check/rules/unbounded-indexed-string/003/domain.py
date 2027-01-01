from protean import Aggregate, Domain, Index

domain = Domain(name="app")


# --8<-- [start:suppressed]
class Note(
    Aggregate,
    indexes=[Index("body")],
    suppress_checks=["UNBOUNDED_INDEXED_STRING"],
):
    body: bytes


# --8<-- [end:suppressed]

domain.init()
