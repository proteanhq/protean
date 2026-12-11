"""Run the docs_src examples that the spec file at ``argv[1]`` lists.

``test_docs_src_runs.py`` runs this script in a child interpreter. It runs each
example in its own folder under the spec's ``workdir``. Then it initializes every
domain the example defines. A package example runs as one: the script imports
the package and each of its modules, then initializes the package's domains.
The script runs all examples before reporting, so one run names every broken
file. Before each example, it rewrites the report with that example under
"running". A child that dies mid-run then still names its file. It writes the
report to the file the spec names, so the framework's own logging on stdout
and stderr cannot corrupt it.
"""

import importlib
import json
import os
import pathlib
import runpy
import signal
import sys


class ExampleTimeout(BaseException):
    pass


def run_package(folder):
    namespaces = [vars(importlib.import_module(folder.name))]
    for module_file in sorted(folder.glob("*.py")):
        if module_file.name != "__init__.py":
            module = importlib.import_module(folder.name + "." + module_file.stem)
            namespaces.append(vars(module))
    return namespaces


def run_example(root, example, index, domain_class):
    path = root / example
    if path.is_dir():
        namespaces = run_package(path)
    else:
        namespaces = [runpy.run_path(str(path), run_name=f"_docs_src_example_{index}_")]
    domains = {}
    for namespace in namespaces:
        for value in namespace.values():
            if isinstance(value, domain_class):
                domains[id(value)] = value
    for domain in domains.values():
        domain.init(traverse=False)


def class_names(exc):
    return [cls.__name__ for cls in type(exc).__mro__]


def failure(example, expected, raised):
    """Return the failure line for ``example``, or ``None`` when it passed."""
    if expected is None:
        if raised is not None:
            return f"{example}: {type(raised).__name__}: {raised}"
    elif raised is None:
        return f"{example}: expected {expected}, but it raised nothing"
    elif expected not in class_names(raised):
        return (
            f"{example}: expected {expected}, "
            f"but it raised {type(raised).__name__}: {raised}"
        )
    return None


def main(spec_path):
    spec = json.loads(pathlib.Path(spec_path).read_text())
    root = pathlib.Path(spec["root"])
    timeout = spec["timeout"]
    # A script run by path gets its own folder as sys.path[0]. The examples
    # must not import from that folder, so the current directory replaces it,
    # as under ``python -c``.
    sys.path[0] = ""
    # Examples import each other by their path under docs_src, as the test
    # suite's conftest allows, so the child puts the root on sys.path the same
    # way. A docs_src package such as bookshelf is imported by its folder name,
    # so each package's parent folder goes on sys.path too.
    sys.path.insert(0, str(root))
    for init in sorted(root.rglob("__init__.py")):
        sys.path.insert(0, str(init.parent.parent))
    # Imported before the first alarm is set, so the import time never counts
    # against an example's timeout.
    from protean.domain import Domain

    def on_alarm(signum, frame):
        raise ExampleTimeout(f"did not finish within {timeout} seconds")

    signal.signal(signal.SIGALRM, on_alarm)

    workspace = pathlib.Path(spec["workdir"]) / "examples"
    report = pathlib.Path(spec["report"])
    failures = []
    for index, example in enumerate(spec["examples"]):
        report.write_text(
            json.dumps({"count": index, "failures": failures, "running": example})
        )
        workdir = workspace / str(index)
        workdir.mkdir(parents=True)
        os.chdir(workdir)
        raised = None
        signal.alarm(timeout)
        try:
            run_example(root, example, index, Domain)
        except BaseException as exc:  # report the failure, then keep going
            raised = exc
        finally:
            signal.alarm(0)

        line = failure(example, spec["expected"].get(example), raised)
        if line is not None:
            failures.append(line)

    report.write_text(
        json.dumps({"count": len(spec["examples"]), "failures": failures})
    )
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main(sys.argv[1])
