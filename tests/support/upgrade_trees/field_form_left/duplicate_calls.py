from protean.fields import String


class Order:
    name: String(max_length=5) = String(max_length=6)
