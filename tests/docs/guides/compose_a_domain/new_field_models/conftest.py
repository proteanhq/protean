"""Keep the main suite from collecting these files.

Each file here is a model that a test in the parent folder appends to a
project's ``domain.py``, after the header that binds ``domain``. It imports and
runs only there.
"""

collect_ignore_glob = ["*.py"]
