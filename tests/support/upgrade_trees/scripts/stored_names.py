"""Print the stored names, table name and SQL indexes of each concrete element as JSON.

Usage: ``python stored_names.py <tree> <module>:<name> [no-traverse]``. The script
opens no database connection. ``no-traverse`` skips the scan of the domain's folder.
The test runs the script in a fresh process for each tree, so the two trees never
share ``sys.modules``.
"""

import importlib
import json
import sys

tree, target, *options = sys.argv[1:]
module_name, name = target.split(":")
sys.path.insert(0, tree)
domain = getattr(importlib.import_module(module_name), name)
domain._init(traverse="no-traverse" not in options, connect=False)


def storage(cls: type) -> dict[str, object]:
    model = domain.repository_for(cls)._database_model
    return {
        "model": model.__name__,
        "names": model.stored_names(),
        "schema_name": model.meta_.schema_name,
        "sql": [index.ddl for index in model.meta_.indexes or [] if index.ddl],
    }


with domain.domain_context():
    records = [
        record
        for kind in ("AGGREGATE", "ENTITY", "PROJECTION")
        for record in domain.registry._elements[kind].values()
        if not record.internal and not record.cls.meta_.abstract
    ]
    print(json.dumps({each.cls.__name__: storage(each.cls) for each in records}))
