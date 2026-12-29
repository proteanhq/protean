from fa_shop.domain import domain

from protean import Aggregate


class Product(Aggregate, domain=domain):
    name: str | None = None


class Gone(Aggregate, domain=domain):
    name: str | None = None
