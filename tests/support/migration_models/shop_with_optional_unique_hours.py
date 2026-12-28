from protean import Domain
from protean.fields import field

domain = Domain(name="Shop")


@domain.value_object
class Hours:
    mon: int
    tue: int


@domain.aggregate
class Shop:
    opens: Hours | None = field(default=None, unique=True)
