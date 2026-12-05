from protean import Domain
from protean.fields import Identifier, String

domain = Domain()


@domain.aggregate
class Stock:
    title = String()


@domain.command(part_of=Stock)
class AdjustStock:
    stock_id = Identifier(identifier=True)
