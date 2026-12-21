from protean.fields import Integer


def make_count():
    return 1


class Order:
    count = Integer(default=1, default_factory=make_count)
