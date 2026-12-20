from protean import Aggregate


class Invoice(Aggregate):
    total: float | None = None
