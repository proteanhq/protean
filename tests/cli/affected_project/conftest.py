"""Keep the main suite from collecting the project in ``repo/``.

`tests/cli/test_affected.py` and `tests/test_test_map.py` copy the project into a
git repo of their own and run its tests there.
"""

collect_ignore_glob = ["*"]
