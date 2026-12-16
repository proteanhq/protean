"""Load every skill asset under ``argv[1]`` and check that its domains register elements.

Each asset's own ``init()`` runs as it loads, and the script calls no ``init()``
after it. The script closes each asset's domains, and its report lists the
assets whose domains stayed open. It writes the report to ``argv[2]``, because
the framework's start-up logging on stderr would corrupt a report on a stream. It loads every
example before it exits, so one run names every broken example.
"""

import importlib.util
import json
import pathlib
import re
import sys

from protean.domain import Domain

# The error cases of ``projection_field_validation`` show a field or a missing
# identifier that raises, so their domains register no projection.
NO_ELEMENT_CASES = frozenset({"reference_field", "has_one_field", "missing_identifier"})


def discover(skills_root):
    """Return every ``domain.py`` under a skill's ``assets/``, without the test scaffolds."""
    return sorted(
        path
        for path in skills_root.glob("*/assets/**/domain.py")
        if not (
            path.relative_to(skills_root).parts[0] == "generate-test-scaffold"
            and path.relative_to(skills_root).parts[2].startswith("scaffold_")
        )
    )


def load(path, skills_root):
    """Run the asset at *path* as a module entered in ``sys.modules`` first."""
    relative = path.relative_to(skills_root).as_posix().removesuffix(".py")
    name = "dx_example_" + re.sub(r"[^0-9A-Za-z_]", "_", relative)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def check_example(module, path, checked):
    """Check the domains *module* binds, close them, and add them to *checked*."""
    domains = [v for v in vars(module).values() if Domain in type(v).__mro__]
    checked.extend((path, domain) for domain in domains)
    try:
        if not domains:
            raise RuntimeError("example defines no Domain")
        if path.parent.name in NO_ELEMENT_CASES:
            return
        for domain in domains:
            if not domain.registry.elements:
                raise RuntimeError("example domain registers no elements")
    finally:
        # A closed domain frees its folder, and no later example finds it.
        for domain in domains:
            domain.close()
        sys.modules.pop(module.__name__, None)


def main(skills_root, report_path):
    assets = discover(skills_root)
    failures = []
    checked = []
    for path in assets:
        try:
            check_example(load(path, skills_root), path, checked)
        except Exception as exc:  # report the failure, then keep going
            failures.append(
                f"{path.relative_to(skills_root)}: {type(exc).__name__}: {exc}"
            )
    still_open = sorted(
        {str(path.relative_to(skills_root)) for path, d in checked if not d._closed}
    )
    report_path.write_text(
        json.dumps({"count": len(assets), "failures": failures, "open": still_open})
    )
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]))
