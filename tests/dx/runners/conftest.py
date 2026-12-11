"""Keep the main suite from collecting these files.

Each file here is a script that a test in the parent folder runs in a child
interpreter, so the modules it imports and the import hooks it installs stay
out of the test process.
"""

collect_ignore_glob = ["*.py"]
