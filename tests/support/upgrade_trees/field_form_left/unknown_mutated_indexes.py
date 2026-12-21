from protean import Index
from protean.fields import String

INDEXES = []
INDEXES.append(Index("code"))


class Order(indexes=INDEXES):
    code = String()
