"""Keep the main suite from collecting the project in ``repo/``.

`tests/cli/test_affected.py` and `tests/test_test_map.py` copy the project into a
git repo of their own and run its tests there.

A test file in ``repo/`` that names the project's ``docs`` folder ends in
``_test.py``. The Docs lane in CI passes every ``test_*.py`` file that names
``docs`` to pytest by path, and pytest then loads the project's ``conftest.py``
before it applies the ignore below.
"""

collect_ignore_glob = ["*"]
