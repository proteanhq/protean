from protean.fields import String, field


def field():  # noqa: F811
    pass


class Order:
    name = String(max_length=5, required=True)
