from protean.fields import String

__all__ = ["String"]


class Order:
    name = String(max_length=5, required=True)
