try:  # noqa: SIM105
    from protean.fields import String
except ImportError:
    pass


class Order:
    name = String(max_length=5, required=True)
