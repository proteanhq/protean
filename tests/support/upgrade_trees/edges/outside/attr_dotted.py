from pkgdomain import domain

import protean.core.aggregate


@domain.aggregate
class Order(protean.core.aggregate.BaseAggregate):
    pass
