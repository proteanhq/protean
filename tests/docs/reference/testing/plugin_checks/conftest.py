"""Keep the main suite from collecting these files.

``test_pytest_plugin.py`` copies each file into a temporary folder and runs it
there in a child pytest.
"""

collect_ignore_glob = ["*.py"]
