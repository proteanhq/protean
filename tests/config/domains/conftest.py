"""Keep the main suite from collecting these files.

Each file here is a domain module a test writes into a temporary project and
points ``protean check`` or ``protean verify`` at. The ``--doctest-modules``
option in ``pyproject.toml`` would otherwise import each file into the test
process.
"""

collect_ignore_glob = ["*.py"]
