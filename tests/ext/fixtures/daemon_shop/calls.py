"""Fixture: calls that each leave out one field of ``parent``."""

from daemon_shop.child import PricedSeat

PricedSeat(row=1)
PricedSeat(number=1)
