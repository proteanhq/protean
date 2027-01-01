from protean import Domain

domain = Domain(name="Shop")
stream = "module"


class Order:
    named = True


def rename():
    global stream
    stream = "renamed"


rename()
domain.aggregate(Order, stream_category=stream)
