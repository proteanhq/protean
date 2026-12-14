from pkgdomain import domain

__all__ = ["Order", "domain"]


@domain.aggregate
class Order:
    pass
