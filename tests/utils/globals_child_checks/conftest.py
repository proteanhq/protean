"""Keep the main suite from collecting these files.

``tests/utils/test_globals.py`` copies each file into a temporary folder under
a ``test_*.py`` name and collects it in a child pytest session.
"""

collect_ignore_glob = ["*.py"]
