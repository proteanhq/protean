"""Keep the main suite from collecting these files.

Each file here builds a ``Domain`` at module level and registers elements on
it through decorators. The ``--doctest-modules`` option in ``pyproject.toml``
would otherwise import each file into the test process and run that code there.
A test in the parent folder copies each file to a path that a CLI command or
``importlib`` loads.
"""

collect_ignore_glob = ["*.py"]
