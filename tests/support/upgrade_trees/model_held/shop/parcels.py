# isort: skip_file
from protean.fields import ValueObject
from shop.domain import shop
from shop.kinds import *


@shop.aggregate
class Parcel:
    load = ValueObject(Load)
    unknown = ValueObject(Unknown)
