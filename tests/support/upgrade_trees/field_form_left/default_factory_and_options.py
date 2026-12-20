from protean.fields import Integer, String


def make_count():
    return 1


class Order:
    count = Integer(
        default_factory=make_count, greater_than=0, less_than=10, frozen=True
    )
    note = String(max_length=5, pattern="[a-z]+", init=False, default="x")
    optional = Integer(default_factory=None)
    defaulted = Integer(default=0, default_factory=None)
