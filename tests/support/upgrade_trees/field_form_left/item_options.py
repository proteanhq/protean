from protean.fields import List, String


class Order:
    names = List(content_type=String(max_length=30))
