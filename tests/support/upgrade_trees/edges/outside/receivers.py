from pkgdomain import domain

registry = {"default": domain}
settings = object()


@settings.handlers.event
class Ignored:
    pass


def build():
    from outside.mylib import Plain as Order

    domain.aggregate(Order)


def get_domain():
    return domain


@get_domain().aggregate
class Report:
    pass
