from protean import ValueObject


class Named(ValueObject):
    name: str
    size: int = 1
