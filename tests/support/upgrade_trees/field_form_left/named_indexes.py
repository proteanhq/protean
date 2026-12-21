from protean import Index
from protean.fields import String

INDEXES = [Index("code")]


def build_indexes():
    return [Index("dynamic")]


class NamedOrder(indexes=INDEXES):
    code = String()


class DynamicOrder(indexes=build_indexes()):
    dynamic = String()
