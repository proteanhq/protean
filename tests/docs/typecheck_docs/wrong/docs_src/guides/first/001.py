import missing_package  # expect: mypy=import-not-found pyright=reportMissingImports
from shop import LIMIT

from protean import Aggregate


class Order(Aggregate):
    quantity: int


def place():
    Order(quantity=LIMIT)
    Order(quantity="two")  # expect: mypy=arg-type pyright=reportArgumentType


print(missing_package)
