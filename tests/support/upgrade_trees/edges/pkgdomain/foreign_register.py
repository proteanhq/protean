from aliased.domain import d

from pkgdomain.models import Order
from protean import Aggregate


class Local(Aggregate):
    pass


d.register(Local)
d.register(Order)
