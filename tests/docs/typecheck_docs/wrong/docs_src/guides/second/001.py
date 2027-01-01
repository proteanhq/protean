from protean import Aggregate
from protean.fields import field


# --8<-- [start:order]
class Order(Aggregate):
    quantity: int


# --8<-- [end:order]


# --8<-- [start:use]
Order(quantity=1)
Order(quantity="two")  # expect: mypy=arg-type pyright=reportArgumentType
# --8<-- [end:use]


class Customer(Aggregate):
    name: field(max_length=50)  # expect: mypy=valid-type pyright=reportInvalidTypeForm


Order(quantity=2)  # type: ignore[arg-type]  # expect: mypy=unused-ignore
Order(quantity=3)  # pyright: ignore[reportArgumentType]  # expect: pyright=reportUnnecessaryTypeIgnoreComment
