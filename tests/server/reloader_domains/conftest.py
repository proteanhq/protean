"""Keep the main suite from collecting these files.

``tests/server/test_reloader.py`` copies each file into a temporary folder and
passes its path to the reloader as a ``--domain`` value.
"""

collect_ignore_glob = ["*.py"]
