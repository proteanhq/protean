from protean.fields import String

if True:
    from protean.fields import field  # noqa: F401


class Order:
    name = String(max_length=5, required=True)
