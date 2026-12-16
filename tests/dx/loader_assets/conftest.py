"""Keep the main suite from collecting these files.

The tests in ``tests/dx`` copy each file into a temporary skills tree as an
asset's ``domain.py`` and load it from there.
"""

collect_ignore_glob = ["*.py"]
