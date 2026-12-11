"""Keep the main suite from collecting these files.

``test_scaffold_tests_pass.py`` copies each file into a temporary folder as a
scaffold and runs it there in a child pytest.
"""

collect_ignore_glob = ["*.py"]
