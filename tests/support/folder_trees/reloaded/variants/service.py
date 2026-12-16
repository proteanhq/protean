from fa_shop.product import Product

from protean import ApplicationService


class AddService(ApplicationService, part_of="Product"):
    def add(self, name):
        return Product(name=name)
