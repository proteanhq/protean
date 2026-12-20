from datetime import date  # noqa: F401

from protean.fields import Date


class Order:
    date = object()
    born = Date(required=True)
