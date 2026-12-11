"""Keep the main suite from collecting these files.

``tests/server/test_reloader.py`` copies each file into a temporary folder and
passes its path to ``Reloader`` as ``domain_path``. The ``--doctest-modules``
option in ``pyproject.toml`` would otherwise import each file into the test
process.
"""

collect_ignore_glob = ["*.py"]
