from protean.fields import String


class Order:
    title = String(max_length=None, required=True)
