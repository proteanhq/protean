"""Keep the main suite from collecting these files.

``tests/test_test_audit.py`` and ``tests/test_xdist_coverage.py`` copy them
into a temporary project and run that project's tests in a child pytest
session.
"""

collect_ignore_glob = ["*.py"]
