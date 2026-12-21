from protean.fields import Date


class Order:
    datetime = object()
    born_on = Date(required=True)
