"""Keep the main suite from collecting these files.

``test_support.py`` copies each file into a temporary folder and runs it there
with ``run_example_tests``.
"""

collect_ignore_glob = ["*.py"]
