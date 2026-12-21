from protean.fields import Boolean, String


class Order:
    field = String(max_length=5, required=True)
    name = String(max_length=6, required=True)
    active = Boolean(required=True)
