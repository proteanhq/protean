"""Build a ``Product`` of a ``custom_*`` tree and print two results as JSON.

The results are the type of its brand, and the brand, origin and status that
``to_dict()`` gives.

Usage: ``python build_product.py <tree>``.
"""

import importlib
import json
import sys

sys.path.insert(0, sys.argv[1])
products = importlib.import_module("shop.products")
shop = importlib.import_module("shop.domain").shop
shop.init()
with shop.domain_context():
    product = products.Product(
        name="Lamp",
        brand="#ff0000",
        trim="#00ff00",
        lining="#0000ff",
        count=1,
        origin=products.Addr(city="Rome"),
    )
    values = {name: product.to_dict()[name] for name in ("brand", "origin", "status")}
print(json.dumps({"brand": type(product.brand).__name__, "values": values}))
