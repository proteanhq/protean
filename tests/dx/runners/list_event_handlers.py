"""Print, for each asset path in ``argv``, its event handlers as JSON.

Each handler is the pair of its class name and the name of the aggregate it is
part of.
"""

import json
import runpy
import sys

from protean.domain import Domain


def main(paths):
    found = {}
    for index, path in enumerate(paths):
        ns = runpy.run_path(path, run_name=f"_handoff_scan_{index}_")
        found[path] = [
            (record.cls.__name__, getattr(part_of, "__name__", part_of))
            for value in ns.values()
            if isinstance(value, Domain)
            for record in value.registry.event_handlers.values()
            for part_of in [record.cls.meta_.part_of]
        ]
    print(json.dumps(found))


if __name__ == "__main__":
    main(sys.argv[1:])
