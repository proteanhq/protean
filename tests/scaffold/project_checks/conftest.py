"""Keep the main suite from collecting these files.

A test in the parent folder builds a project from these files. Each
``test_*.py`` file runs in a child interpreter inside that project, through
``tests.support.project_tests.run_tests_in``, and its imports only resolve
there. The other files are the project's own modules, which the test writes
into it as source.
"""

collect_ignore_glob = ["*.py"]
