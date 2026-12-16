from fa_shop.domain import domain

from protean.fields import String


@domain.aggregate
class Product:
    name = String()


@domain.aggregate
class Gone:
    name = String()
