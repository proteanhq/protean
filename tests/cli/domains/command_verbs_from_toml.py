from protean import Aggregate, Command, Domain
from protean.fields import field

domain = Domain()


class Stock(Aggregate):
    title: str | None = None


class AdjustStock(Command, part_of=Stock):
    stock_id: str = field(identifier=True)
