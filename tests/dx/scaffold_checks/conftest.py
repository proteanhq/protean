"""Keep the main suite from collecting these files.

``test_scaffold_tests_pass.py`` copies each file into a scaffold as its test
module and runs the scaffold in a temporary folder in a child pytest.
"""

collect_ignore_glob = ["*.py"]
