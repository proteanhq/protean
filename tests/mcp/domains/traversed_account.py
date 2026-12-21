from protean.fields import String

from .domain import domain


@domain.aggregate
class Account:
    name = String(max_length=50)
