from protean.fields import String  # noqa: F401


def build(String):  # noqa: F811
    class Order:
        name = String(max_length=50)

    return Order
