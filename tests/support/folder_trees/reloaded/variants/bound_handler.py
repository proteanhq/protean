from fa_shop.domain import domain

from protean import CommandHandler


class BoundHandler(CommandHandler, domain=domain, part_of="Product"):
    pass
