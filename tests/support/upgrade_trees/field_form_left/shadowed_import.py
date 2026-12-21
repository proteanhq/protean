from protean.fields import String


class String:  # noqa: F811
    def __init__(self, **options):
        self.options = options


class Order:
    name = String(max_length=50)
