import pkgdomain as pd
from pkgdomain import models


@pd.domain.aggregate
class Order:
    pass


@models.domain.entity(part_of=Order)
class Line:
    pass
