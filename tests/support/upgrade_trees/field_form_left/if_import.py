if True:
    from protean.fields import String


class Order:
    name = String(max_length=5, required=True)
