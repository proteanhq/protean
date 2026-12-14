from pkgdomain import domain

from protean import Domain, current_domain


@domain.aggregate
class Order:
    pass


def active() -> Domain:
    return current_domain
