from pkgdomain import domain

with open(__file__) as handle:
    SOURCE = handle.read()

try:
    import json
except ImportError:
    json = None

match SOURCE:
    case "":
        EMPTY = True
    case _:
        EMPTY = False


@domain.aggregate
class Order:
    pass
