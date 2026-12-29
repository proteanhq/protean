from protean import Domain

shop = Domain(name="Shop")


@shop.aggregate(abstract=None)
class Base:
    pass
