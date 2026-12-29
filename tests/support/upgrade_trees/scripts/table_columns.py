"""Create the tables of a domain and print the columns of one aggregate as JSON.

Usage: ``python table_columns.py <tree> <module>:<name> <aggregate>``.
"""

import importlib
import json
import sys

from sqlalchemy import inspect

tree, target, element = sys.argv[1:]
module_name, name = target.split(":")
sys.path.insert(0, tree)
domain = getattr(importlib.import_module(module_name), name)
domain.init()

with domain.domain_context():
    domain.setup_database()
    cls = next(
        record.cls
        for record in domain.registry._elements["AGGREGATE"].values()
        if record.cls.__name__ == element
    )
    model = domain.repository_for(cls)._database_model
    engine = domain.databases["default"].get_connection().get_bind()
    columns = inspect(engine).get_columns(model.__table__.name)
    print(json.dumps([column["name"] for column in columns]))
