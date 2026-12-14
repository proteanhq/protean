from pkgdomain import Domain, domain

KINDS = (Domain,)


@domain.aggregate
class Order:
    pass
