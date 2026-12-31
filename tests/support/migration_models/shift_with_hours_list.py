from protean import Aggregate, Domain

domain = Domain(name="Rota")


class Shift(Aggregate):
    hours: list[int] | None = None
