from contextlib import suppress

from protean import Domain

domain = Domain()


class Order:
    pass


with suppress(ImportError):
    import json  # noqa: F401

    class Order:
        pass


domain.aggregate(Order)
