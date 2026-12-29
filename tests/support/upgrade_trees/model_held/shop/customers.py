# isort: skip_file
from protean.fields import ValueObject
from shop import kinds
from shop.domain import shop
from shop.kinds import Home as Residence


@shop.aggregate
class Customer:
    home = ValueObject(Residence)
    cost = ValueObject(kinds.Cost)
