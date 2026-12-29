from protean import ValueObject


class Money(ValueObject):
    amount: float | None = None
