"""Keep the main suite from collecting these files.

Each file here builds a ``Domain`` at module level and registers elements on
it through decorators, so importing one for real has a side effect. A test in
the parent folder copies it to a path a CLI command or ``importlib`` loads.
"""

collect_ignore_glob = ["*.py"]
