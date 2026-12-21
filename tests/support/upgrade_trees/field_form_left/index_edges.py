from shop.indexes import SHARED

from protean import Index
from protean.fields import String

INDEXES: tuple = (Index("annotated"),)


class Annotated(indexes=INDEXES):
    annotated = String()


class Imported(indexes=SHARED):
    imported = String()


class Order:
    code = String()

    class Meta:
        abstract = False

        def label(self):
            return "order"

        indexes = (Index("code"),)
