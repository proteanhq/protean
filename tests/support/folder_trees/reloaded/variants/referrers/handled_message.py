from fa_shop import product

from protean import CommandHandler, handle


class Referrer(CommandHandler, part_of="Product"):
    @handle(product.AddProduct)
    def add(self, command):
        pass
