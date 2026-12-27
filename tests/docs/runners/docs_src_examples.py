"""Run the docs_src examples that the spec file at ``argv[1]`` lists.

``test_docs_src_runs.py`` runs this script in a child interpreter. It runs each
example with its own folder under the spec's ``workdir`` as the working folder.
It loads a file example as a module under the name the spec gives, and enters
the module in ``sys.modules`` before it runs, so the folder traversal of the
example's ``init()`` does not run the file again. A package example runs as
one: the script imports the package and each of its modules, then initializes
each domain the package binds with ``init()``. A file example initializes its
own domain, and the script calls no ``init()`` after it. A released migration
example keeps its release's code, so the script initializes its domains with
``init(traverse=False)``. After each example the script closes the domains the
example's modules bind and removes those modules, so the next example starts
clean. The
script runs all examples before reporting, so one run names every broken
file. Before each example, it rewrites the report with that example under
"running". A child that dies mid-run then still names its file. It writes the
report to the file the spec names, so the framework's own logging on stdout
and stderr cannot corrupt it. An example that declares an element with a Pydantic
validator or setting fails, because the script turns that deprecation warning into
an error.
"""

import importlib
import importlib.util
import json
import os
import pathlib
import signal
import sys
import warnings


class ExampleTimeout(BaseException):
    pass


def run_package(folder):
    importlib.import_module(folder.name)
    for module_file in sorted(folder.glob("*.py")):
        if module_file.name != "__init__.py":
            importlib.import_module(folder.name + "." + module_file.stem)


def run_file(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)


def example_modules(root, before):
    """Return the modules added after ``before`` whose file lies under ``root``."""
    modules = {}
    for name, module in list(sys.modules.items()):
        file = getattr(module, "__file__", None)
        if (
            name not in before
            and isinstance(file, str)
            and pathlib.Path(file).resolve().is_relative_to(root)
        ):
            modules[name] = module
    return modules


def bound_domains(modules, domain_class):
    domains = {}
    for module in modules:
        for value in list(vars(module).values()):
            # ``type()`` and not ``isinstance()``: a proxy such as
            # ``current_domain`` reports the class of the domain it stands for.
            if domain_class in type(value).__mro__:
                domains[id(value)] = value
    return list(domains.values())


def run_example(root, example, name):
    path = root / example
    if path.is_dir():
        run_package(path)
    else:
        run_file(path, name)


def initialize(root, before, domain_class, *, traverse=True):
    """Initialize the domains of a package or released migration example.

    An example the spec lists under ``untraversed`` shares its folder with
    sibling examples, and its domains are initialized with ``traverse=False``.
    """
    domains = bound_domains(example_modules(root, before).values(), domain_class)
    for domain in domains:
        if not domain._validated:
            domain.init(traverse=traverse)


def clean_up(root, before, domain_class):
    """Close the example's domains and remove its modules from ``sys.modules``."""
    modules = example_modules(root, before)
    for domain in bound_domains(modules.values(), domain_class):
        domain.close()
    for name in modules:
        sys.modules.pop(name, None)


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
    root = pathlib.Path(spec["root"]).resolve()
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

    warnings.filterwarnings(
        "error", message=r"Use of the (Pydantic validator|`model_config` setting) "
    )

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
        before = set(sys.modules)
        signal.alarm(timeout)
        try:
            run_example(root, example, spec["names"][example])
            untraversed = example in spec["untraversed"]
            if untraversed or (root / example).is_dir():
                initialize(root, before, Domain, traverse=not untraversed)
        except BaseException as exc:  # report the failure, then keep going
            raised = exc
        finally:
            signal.alarm(0)
        try:
            clean_up(root, before, Domain)
        except Exception as exc:
            raised = raised or exc

        line = failure(example, spec["expected"].get(example), raised)
        if line is not None:
            failures.append(line)

    report.write_text(
        json.dumps({"count": len(spec["examples"]), "failures": failures})
    )
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main(sys.argv[1])
