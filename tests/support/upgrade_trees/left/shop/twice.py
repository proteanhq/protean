from shop.domain import shop


@shop.aggregate(stream_category="carts")
class Cart:
    pass


shop.register(Cart, stream_category="baskets")
