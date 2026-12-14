from protean import Aggregate, Command, Domain
from protean.fields import Identifier, String

domain = Domain()


class Stock(Aggregate):
    title = String()


class AdjustStock(Command, part_of=Stock):
    stock_id = Identifier(identifier=True)
