"""Print how many items a comparison finds by a naive time and by the same time in UTC.

Usage: ``python naive_comparison.py <tree>``, for a ``shop`` module whose ``change``
returns the items with the times ``a``. The items are stored with a naive time.
"""

import datetime
import importlib
import json
import sys

sys.path.insert(0, sys.argv[1])
shop = importlib.import_module("shop")
shop.d.init(traverse=False)
naive = datetime.datetime(2026, 1, 1, 12)
utc = naive.replace(tzinfo=datetime.UTC)
with shop.d.domain_context():
    order = shop.Order(items=[shop.OrderItem(times=[naive])])
    found = {
        name: len(shop.change(order, [time], None, None, None, None))
        for name, time in (("naive", naive), ("utc", utc))
    }
    print(json.dumps(found))
