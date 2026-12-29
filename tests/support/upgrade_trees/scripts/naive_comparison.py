"""Print how many items an old lookup and its advised comparison find.

Usage: ``python naive_comparison.py <tree>``, for a ``shop`` module whose ``change``
returns both results. The stored time has no time zone. The old lookup gets that
time, and the advised comparison gets it with UTC as its time zone.
The last value is whether the stored time still equals the time with no time zone.
"""

import datetime
import importlib
import json
import sys

sys.path.insert(0, sys.argv[1])
shop = importlib.import_module("shop")
shop.d.init(traverse=False)
naive = datetime.datetime(2026, 1, 1, 12)
aware = naive.replace(tzinfo=datetime.UTC)
with shop.d.domain_context():
    order = shop.Order(items=[shop.OrderItem(times=[naive])])
    old, new = shop.change(order, [naive], [aware], None, None, None)
    print(json.dumps([len(old), len(new), order.items[0].times == [naive]]))
