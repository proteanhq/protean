from protean.fields import String


class Order:
    name = String(max_length=5, description=String.__name__, required=True)
