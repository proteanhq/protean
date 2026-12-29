"""Convert an item of the ``PlaceOrder`` command to its entity, without and with a ``code``.

The script prints, for each case, ``converted`` or the names of the refused fields.

Usage: ``python convert_generated_code.py <tree>``, for a ``shop`` module whose entity has
an ``Auto()`` field ``code``. The test runs this in a fresh process.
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


def convert(**values: str) -> str | list[str]:
    written = item(sku="A", **values)
    try:
        entity = shop.OrderItem.from_value_object(written)
    except ValidationError as exc:
        return sorted(exc.messages)
    assert entity.code == values.get("code", entity.code)
    assert entity.code
    return "converted"


with shop.d.domain_context():
    print(json.dumps({"absent": convert(), "given": convert(code="c-1")}))
