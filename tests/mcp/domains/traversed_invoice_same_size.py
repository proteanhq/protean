from protean.fields import String

from .domain import domain


@domain.aggregate
class Invoice:
    name = String(max_length=50)
