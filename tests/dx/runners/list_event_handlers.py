"""Print, for each asset path in ``argv``, its event handlers as JSON.

Each handler is the pair of its class name and the name of the aggregate it is
part of. A path after ``--init`` is a domain file that calls no ``init()``,
such as a test scaffold's, and the runner initialises its domain.
"""

import importlib.util
import json
import re
import sys

from protean.domain import Domain


def _load(path, index):
    name = f"_handoff_scan_{index}_" + re.sub(r"\W", "_", path)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _parse(argv):
    """Return ``(path, needs_init)`` for each path in ``argv``."""
    paths = []
    needs_init = False
    for arg in argv:
        if arg == "--init":
            needs_init = True
            continue
        paths.append((arg, needs_init))
        needs_init = False
    return paths


def main(argv):
    found = {}
    for index, (path, needs_init) in enumerate(_parse(argv)):
        domains = [
            v for v in vars(_load(path, index)).values() if isinstance(v, Domain)
        ]
        for domain in domains:
            if needs_init:
                domain.init()
        found[path] = [
            (record.cls.__name__, getattr(part_of, "__name__", part_of))
            for domain in domains
            for record in domain.registry.event_handlers.values()
            for part_of in [record.cls.meta_.part_of]
        ]
    print(json.dumps(found))


if __name__ == "__main__":
    main(sys.argv[1:])
