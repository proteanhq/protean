"""Run one module of a tree and print each class that raises, with its error, as JSON.

Usage: ``python build_classes.py <tree> <module>``. The statements run one at a time,
so a class that raises does not stop the classes after it. The test runs this in a
fresh process.
"""

import ast
import json
import sys
from pathlib import Path

tree, name = sys.argv[1], sys.argv[2]
sys.path.insert(0, tree)
path = Path(tree) / f"{name}.py"
namespace = {"__name__": name}
errors = {}
for statement in ast.parse(path.read_text()).body:
    code = compile(ast.Module([statement], type_ignores=[]), str(path), "exec")
    try:
        exec(code, namespace)
    except Exception as error:
        if not isinstance(statement, ast.ClassDef):
            raise
        errors[statement.name] = str(error)
print(json.dumps(errors))
