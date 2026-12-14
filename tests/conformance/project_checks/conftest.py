"""Keep the main suite from collecting these files.

Each file here is a small test module that
``tests/conformance/test_plugin.py`` copies into a scratch project and runs
in a child pytest process, to exercise the conformance plugin from outside.
"""

collect_ignore_glob = ["*.py"]
