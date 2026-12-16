"""Run the ``__main__`` demo block of each asset and record what it did.

``argv[1]`` is the skills root, ``argv[2]`` the report path and ``argv[3]`` a
JSON list of asset paths relative to the root. The script replaces
``uvicorn.run`` with a function that records the app and options it gets, so
no demo starts a server.
"""

import ast
import json
import pathlib
import sys
import types

import uvicorn
from fastapi import FastAPI

served = []


def instrument(tree):
    # Mark each try statement in the demo block so the run records whether a
    # handler ran and whether the body finished without raising.
    tries = {}
    for node in tree.body:
        if not (
            isinstance(node, ast.If)
            and ast.unparse(node.test) == "__name__ == '__main__'"
        ):
            continue
        for found in ast.walk(node):
            if not (isinstance(found, ast.Try) and found.handlers):
                continue
            line = found.lineno
            handlers = "".join(ast.unparse(handler) for handler in found.handlers)
            tries[line] = "Unexpected error" not in handlers
            for handler in found.handlers:
                handler.body[:0] = ast.parse(f"__demo_raised__.add({line})").body
            found.orelse[:0] = ast.parse(f"__demo_finished__.add({line})").body
    return ast.fix_missing_locations(tree), tries


def run_demo(path):
    tree, tries = instrument(ast.parse(path.read_text(encoding="utf-8")))
    module = types.ModuleType("__main__")
    module.__file__ = str(path)
    raised, finished = set(), set()
    module.__dict__.update(__demo_raised__=raised, __demo_finished__=finished)
    before = len(served)
    # The demo runs as the __main__ module, as it does under `python <file>`.
    saved_main = sys.modules["__main__"]
    sys.modules["__main__"] = module
    try:
        exec(compile(tree, str(path), "exec"), module.__dict__)
        error = None
    except BaseException as exc:  # report the failure, then keep going
        error = f"{type(exc).__name__}: {exc}"
    finally:
        sys.modules["__main__"] = saved_main
    return {
        "error": error,
        "tries": {
            str(line): {
                "expects_error": expects_error,
                "raised": line in raised,
                "finished": line in finished,
            }
            for line, expects_error in tries.items()
        },
        "served": [
            {"is_fastapi": isinstance(app, FastAPI), "options": options}
            for app, options in served[before:]
        ],
    }


def main(skills_root, report_path, demos):
    uvicorn.run = lambda app, **options: served.append((app, options))
    results = {relative: run_demo(skills_root / relative) for relative in demos}
    report_path.write_text(json.dumps(results))


if __name__ == "__main__":
    main(
        pathlib.Path(sys.argv[1]),
        pathlib.Path(sys.argv[2]),
        json.loads(sys.argv[3]),
    )
