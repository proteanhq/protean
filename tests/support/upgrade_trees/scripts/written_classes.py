"""Initialize the ``shop`` module of a tree and print its value objects as JSON.

The result holds the name of each registered value object, the ``VALUE_OBJECT`` codes
of the domain's findings, and the class of the items that each event carries.

Usage: ``python written_classes.py <tree>``. The test runs this in a fresh process.
"""

import importlib
import json
import sys
from typing import get_args

sys.path.insert(0, sys.argv[1])
domain = importlib.import_module("shop").d
domain.init(traverse=False)
codes = [finding["code"] for finding in domain.to_ir()["diagnostics"]]
events = [record.cls for record in domain.registry.events.values()]
print(
    json.dumps(
        {
            "names": sorted(r.name for r in domain.registry.value_objects.values()),
            "codes": [code for code in codes if "VALUE_OBJECT" in code],
            "items": [
                get_args(event.model_fields["items"].annotation)[0].__name__
                for event in events
            ],
        }
    )
)
