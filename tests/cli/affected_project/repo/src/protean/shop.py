"""The prices of a shop."""

import math

RATE = 2


class Basket:
    """The items a customer buys."""

    size: int = 3

    @property
    def total(self) -> int:
        """Return the price of the basket."""
        # The rate applies to each item.
        return self.size * RATE

    @total.setter
    def total(self, price: int) -> None:
        self.size = price // RATE

    def weight(self) -> int:
        return math.ceil(self.size / RATE)


def discount(price: int) -> int:
    return price - 1


def never_run() -> int:
    return 0
