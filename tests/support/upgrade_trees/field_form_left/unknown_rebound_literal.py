from protean.fields import String


def make_name(): ...


EMPTY = None
EMPTY = make_name


class Order:
    value = String(default=EMPTY)
