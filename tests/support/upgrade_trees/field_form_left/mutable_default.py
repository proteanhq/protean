from protean.fields import List

TAGS = ["a"]
TAGS.append("b")


class Order:
    tags = List(content_type=str, default=TAGS)
