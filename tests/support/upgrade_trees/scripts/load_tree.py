"""Load the domain of a tree and print its registry and IR checksum as JSON.

Usage: ``python load_tree.py <tree> <module>:<name>``. The test runs this in a
fresh process for each tree, so the two trees never share ``sys.modules``.
"""

import importlib
import json
import sys

tree, target = sys.argv[1], sys.argv[2]
module_name, name = target.split(":")
sys.path.insert(0, tree)
domain = getattr(importlib.import_module(module_name), name)
domain.init()
elements = sorted(
    [element_type, fqn]
    for element_type, records in domain.registry._elements.items()
    for fqn in records
)
print(json.dumps({"elements": elements, "checksum": domain.to_ir()["checksum"]}))
