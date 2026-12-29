from fa_shop.domain import domain


@domain.aggregate
class Product:
    name: str | None = None
