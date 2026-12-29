"""Convert a written ``LineItemValueObject`` to its entity and compare each value.

The script prints the values of the child entities as JSON.

Usage: ``python line_item_values.py <tree>``, with the ``catalog`` case of
``value_object_from_entity``. The test runs this in a fresh process.
"""

import datetime
import decimal
import importlib
import json
import sys

sys.path.insert(0, sys.argv[1])
catalog = importlib.import_module("catalog")
commands = importlib.import_module("commands")
kinds = importlib.import_module("kinds")

catalog.d.init(traverse=False)
moment = datetime.datetime(2026, 1, 2, tzinfo=datetime.UTC)
screw = commands.ScrewValueObject(id="w", code="z", length=5)
plain = {
    "number": "n-1",
    "code": "c",
    "supplier": "s",
    "sku": "A",
    "name": "N",
    "note": "x",
    "size": kinds.Size.LARGE,
    "grade": "b",
    "quantity": 3,
    "weight": 1.5,
    "cost": decimal.Decimal("2.50"),
    "ready": True,
    "due": datetime.date(2026, 1, 1),
    "made": moment,
    "seen": moment,
    "tags": ["t"],
    "extra": {"k": 1},
    "price": catalog.Price(amount=4.0),
}
children = {
    "parts": [commands.PartValueObject(id="p", count=2, screws=[screw])],
    "label": commands.LabelValueObject(id="l", text="T"),
}
written = commands.LineItemValueObject(**plain, **children)
assert {*plain, *children} == set(commands.LineItemValueObject.model_fields)
with catalog.d.domain_context():
    entity = catalog.LineItem.from_value_object(written)
    for name, value in plain.items():
        assert getattr(entity, name) == value, name
    (part,) = entity.parts
    (held,) = part.screws
    found = [part.id, part.count, held.id, held.code, held.length]
    print(json.dumps([*found, entity.label.id, entity.label.text]))
