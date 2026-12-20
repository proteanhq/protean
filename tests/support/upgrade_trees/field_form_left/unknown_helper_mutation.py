from protean.fields import List


def helper(values): ...


VALUES = [1]
helper(VALUES)


class Order:
    value = List(default=VALUES)
