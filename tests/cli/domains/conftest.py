"""Keep the main suite from collecting these files.

Each file here is a module that a CLI command loads: a domain, a lint rule, or a
sibling the domain's traversal imports. A test in the parent folder copies it
into a temporary folder and points the command at the copy. The
``--doctest-modules`` option in ``pyproject.toml`` would otherwise import each
file into the test process.
"""

collect_ignore_glob = ["*.py"]
