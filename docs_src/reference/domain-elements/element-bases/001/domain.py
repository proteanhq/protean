from protean import Aggregate, Domain

domain = Domain(name="Identity")


# --8<-- [start:options]
class User(Aggregate, limit=50, fact_events=True):
    name: str


# --8<-- [end:options]

domain.init()
