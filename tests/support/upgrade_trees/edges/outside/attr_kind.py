from outside import models
from pkgdomain import domain


@domain.aggregate
class Order(models.Aggregate):
    pass
