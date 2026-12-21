from protean import Index
from protean.fields import String


class Order:
    code = String()

    class Meta:
        indexes = (Index("code"),)


class Invoice:
    number = String()

    class Meta:
        indexes: tuple = (Index("number"),)
