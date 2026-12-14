"""Keep the main suite from collecting these files.

Each file here is a domain or lint rule module a test copies into a temporary
project and points an MCP tool at. The ``--doctest-modules`` option in
``pyproject.toml`` would otherwise import each file into the test process.
"""

collect_ignore_glob = ["*.py"]
