"""Keep the main suite from collecting these files.

``tests/test_deprecation.py`` runs each file with ``exec`` in a namespace it
builds. The ``--doctest-modules`` option in ``pyproject.toml`` would otherwise
import each file into the test process.
"""

collect_ignore_glob = ["*.py"]
