"""Keep the main suite from collecting these files.

``tests/test_test_audit.py`` copies them into a temporary project and runs
that project's tests under coverage in a child pytest session.
"""

collect_ignore_glob = ["*.py"]
