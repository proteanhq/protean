"""Keep the main suite from collecting these files.

``tests/logging/test_default_level.py`` copies each script into a temporary
folder and runs it in a fresh interpreter. Importing one would build and
initialize its domain.
"""

collect_ignore_glob = ["*.py"]
