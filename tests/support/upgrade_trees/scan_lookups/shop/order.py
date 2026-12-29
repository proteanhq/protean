from enum import Enum

from protean.fields import List, String
from shop.domain import domain

TAGS = ["new"]


class Status(Enum):
    NEW = "NEW"


@domain.aggregate
class Order:
    name = String(max_length=50, default="")
    code = String(max_length=8, default="a")
    tags = List(default=TAGS)
    status = String(choices=Status, default="NEW")
