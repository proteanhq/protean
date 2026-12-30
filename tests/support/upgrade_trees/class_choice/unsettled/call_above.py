from protean import Domain

domain = Domain()


def register():
    domain.aggregate(Order)


try:
    import json  # noqa: F401
except ImportError:

    class Order:
        pass

else:

    class Order:
        pass
