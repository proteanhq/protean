from protean.fields import List

VALUES = [2, 1]
VALUES.sort()


class Order:
    value = List(default=VALUES)
