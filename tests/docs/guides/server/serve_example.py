"""Load the example at ``argv[1]``, place one order, then call ``argv[2]``.

``test_index.py`` runs this file in a child process and signals it.
"""

import importlib.util
import sys


def main(path: str, function_name: str) -> None:
    spec = importlib.util.spec_from_file_location("example", path)
    assert spec is not None and spec.loader is not None
    example = importlib.util.module_from_spec(spec)
    # ``init()`` finds the file in ``sys.modules`` and does not import it again,
    # so the classes it assigns are the ones ``example`` holds.
    sys.modules["example"] = example
    spec.loader.exec_module(example)
    example.domain.init()
    with example.domain.domain_context():
        example.place_order("ord-1")
        getattr(example, function_name)()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
