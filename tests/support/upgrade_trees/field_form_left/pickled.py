from protean.fields import List


class Order:
    numbers = List(content_type=int, pickled=True, required=True)
