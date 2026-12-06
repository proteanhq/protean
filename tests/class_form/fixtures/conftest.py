"""Keep pytest from importing the type-checker fixtures.

mypy and pyright read these files. Their bad class keywords raise at import.
"""

collect_ignore_glob = ["*.py"]
