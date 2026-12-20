from protean import Index
from protean.fields import String

INDEXES = [Index("code")]


class Order(indexes=INDEXES):
    code = String()


INDEXES = []
