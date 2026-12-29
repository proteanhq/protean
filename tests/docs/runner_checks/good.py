from protean import Aggregate, Domain

domain = Domain(name="Good")


class Thing(Aggregate):
    name: str | None = None


domain.init()
