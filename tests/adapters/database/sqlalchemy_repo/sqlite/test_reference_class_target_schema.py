"""``setup_database`` creates the table of an aggregate that holds another's identity (#2296).

The link is a plain field of the target's identifier type, and the row round-trips.
"""

import pytest

from protean import Aggregate
from protean.fields import field

# The class names are unique in this directory. Other tests leave their
# tables in the shared SQLite file, and ``setup_database`` skips a table that
# exists. A stale ``order`` table from another test has no ``buyer_id``
# column, so an ``Order`` class here would fail on save.


class Shopper(Aggregate):
    name: str | None = field(max_length=50, default=None)


class ShopperBasket(Aggregate):
    shopper_id: str | None = None


@pytest.mark.sqlite
def test_setup_database_and_round_trip_with_class_target(test_domain):
    test_domain.register(Shopper)
    test_domain.register(ShopperBasket)
    test_domain.init(traverse=False)

    test_domain.setup_database()
    try:
        shopper = Shopper(name="John")
        test_domain.repository_for(Shopper).add(shopper)
        basket = ShopperBasket(shopper_id=shopper.id)
        test_domain.repository_for(ShopperBasket).add(basket)

        reloaded = test_domain.repository_for(ShopperBasket).get(basket.id)
        assert reloaded.shopper_id == shopper.id
    finally:
        test_domain.drop_database()
