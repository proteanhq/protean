"""Print whether the items of the ``PlaceOrder`` command accept an empty ``extra``.

Usage: ``python accepts_empty_text.py <tree>``, for a ``shop`` module whose entity has a
text field ``extra``. The test runs this in a fresh process.
"""

import importlib
import json
import sys
from typing import get_args

from protean.exceptions import ValidationError

sys.path.insert(0, sys.argv[1])
shop = importlib.import_module("shop")
shop.d.init(traverse=False)
(item,) = get_args(shop.PlaceOrder.model_fields["items"].annotation)
try:
    item(sku="A", extra="")
except ValidationError as exc:
    assert set(exc.messages) == {"extra"}
    print(json.dumps(False))
else:
    print(json.dumps(True))
