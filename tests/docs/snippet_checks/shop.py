from protean import Aggregate


# --8<-- [start:model]
class Order(Aggregate):
    name: str | None = None
    # --8<-- [end:model]


# --8<-- [start:other]
VALUE = 2
# --8<-- [end:other]
