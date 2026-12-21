from protean.fields import String

EMPTY = None


def reset():
    global EMPTY
    EMPTY = "x"


class Order:
    value = String(default=EMPTY)
