"""Keep the main suite from collecting these files.

``test_support.py`` copies most files into a temporary folder and runs them
there with ``run_example_tests``. It runs ``reload_pair.py`` in place, in a
child pytest that names the file by path.
"""

collect_ignore_glob = ["*.py"]
