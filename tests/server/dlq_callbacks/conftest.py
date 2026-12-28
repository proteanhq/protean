"""Keep the main suite from collecting these files.

``tests/server/test_engine_initialization.py`` names each module in
``[server.dlq] alert_callback``, and the import of each one raises. The
``--doctest-modules`` option in ``pyproject.toml`` would otherwise import them
during collection.
"""

collect_ignore_glob = ["*.py"]
