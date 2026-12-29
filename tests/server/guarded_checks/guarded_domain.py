from protean import Aggregate, Domain

domain = Domain(name="Guarded")


class Lamp(Aggregate):
    colour: str | None = None
