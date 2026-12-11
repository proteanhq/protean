"""Keep the main suite from collecting these files.

``test_docs_src_runs.py`` copies each file into a temporary docs_src folder and
runs it there as an example.
"""

collect_ignore_glob = ["*.py"]
