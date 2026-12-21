from protean.fields import Integer


def make_count(): ...


class Order:
    make_count = 0
    value = Integer(default=make_count)
