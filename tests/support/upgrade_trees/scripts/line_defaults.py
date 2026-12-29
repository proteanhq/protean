"""Print each field whose default differs between ``Line`` and its written class.

The script prints the number of fields it compared, then the names that differ, as JSON.

Usage: ``python line_defaults.py <tree>``, with the ``moved`` or
``moved_spellings`` case of ``value_object_from_entity``. The test runs this in a
fresh process.
"""

import importlib
import json
import sys

sys.path.insert(0, sys.argv[1])
names = importlib.import_module("names")
use = importlib.import_module("use")

names.d.init(traverse=False)
written = use.LineValueObject()
with names.d.domain_context():
    entity = names.Line(number="n-1")
    copied = [name for name in use.LineValueObject.model_fields if name != "number"]
    differ = [n for n in copied if getattr(entity, n) != getattr(written, n)]
    print(json.dumps([len(copied), differ]))
