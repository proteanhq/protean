from protean import Aggregate


class Invoice(Aggregate):
    number: str | None = None
