"""Keep the main suite from collecting these files.

A test copies each file here to another folder, where the process that an MCP
tool starts imports it. The ``--doctest-modules`` option in
``pyproject.toml`` would otherwise import each file into the test process.
"""

collect_ignore_glob = ["*.py"]
