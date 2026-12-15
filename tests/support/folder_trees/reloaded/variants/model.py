from fa_shop.product import Product

from protean import DatabaseModel


class ProductModel(DatabaseModel, part_of=Product):
    pass
