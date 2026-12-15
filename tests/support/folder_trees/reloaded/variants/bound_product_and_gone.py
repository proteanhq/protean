from fa_shop.domain import domain

from protean import Aggregate
from protean.fields import String


class Product(Aggregate, domain=domain):
    name = String()


class Gone(Aggregate, domain=domain):
    name = String()
