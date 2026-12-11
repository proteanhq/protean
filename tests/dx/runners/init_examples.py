"""Run every skill asset under ``argv[1]`` and initialize its domains.

The script writes its report to ``argv[2]``, because the framework's start-up
logging on stderr would corrupt a report on a stream. It runs every example
before it exits, so one run names every broken example.
"""

import json
import pathlib
import runpy
import sys

from protean.domain import Domain


def init_example(path, index):
    namespace = runpy.run_path(str(path), run_name=f"_dx_example_{index}_")
    domains = [v for v in namespace.values() if isinstance(v, Domain)]
    if not domains:
        raise RuntimeError("example defines no Domain")
    for domain in domains:
        domain.init(traverse=False)
        if not domain.registry.elements:
            raise RuntimeError("example domain registers no elements")


def main(skills_root, report_path):
    assets = sorted(
        p
        for p in skills_root.glob("*/assets/*.py")
        if p.name not in ("__init__.py", "conftest.py")
    )
    failures = []
    for index, path in enumerate(assets):
        try:
            init_example(path, index)
        except Exception as exc:  # report the failure, then keep going
            failures.append(
                f"{path.relative_to(skills_root)}: {type(exc).__name__}: {exc}"
            )
    report_path.write_text(json.dumps({"count": len(assets), "failures": failures}))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]))
