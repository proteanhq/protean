from shop.domain import shop


def build():
    @shop.aggregate
    class Draft:
        pass

    return Draft
