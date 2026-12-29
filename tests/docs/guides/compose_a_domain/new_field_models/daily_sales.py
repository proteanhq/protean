from protean import Aggregate


class DailySales(Aggregate, database="reporting"):
    total: int | None = None
