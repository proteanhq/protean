from fa_base import Named
from fa_money import Money


class Invoice(Named):
    total: Money | None = None
