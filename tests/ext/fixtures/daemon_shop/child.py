"""Fixture: a subclass that takes its required keywords from ``parent``."""

from daemon_shop.parent import Seat


class PricedSeat(Seat):
    price: int = 0
