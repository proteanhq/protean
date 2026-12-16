from fa_shop import product

from protean import CommandHandler, handle


class OldHandler(CommandHandler, part_of="Product"):
    @handle(product.AddProduct)
    def add(self, command):
        return command.name
