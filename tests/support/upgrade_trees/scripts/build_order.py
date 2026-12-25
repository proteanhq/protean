"""Build one order in a tree and print the type name of each field value as JSON.

Usage: ``python build_order.py <tree>``. The test runs this in a fresh process.
"""

import importlib
import json
import sys

sys.path.insert(0, sys.argv[1])
domain = importlib.import_module("order_domain").domain
order_module = importlib.import_module("order")
domain.init()
with domain.domain_context():
    order = order_module.Order()
    names = ("order_id", "ref", "customer_id", "placed_at", "updated_at")
    print(json.dumps({name: type(getattr(order, name)).__name__ for name in names}))
