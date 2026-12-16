from fa_shop.domain import domain


@domain.command_handler(part_of="Product")
class DecoratedHandler:
    pass
