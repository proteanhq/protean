from protean.fields import List

TAGS = ["a"]
ALIAS = TAGS
ALIAS.append("b")


class Order:
    value = List(default=TAGS)
