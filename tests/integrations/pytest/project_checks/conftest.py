"""Keep the main suite from collecting these files.

``test_protean_env.py`` copies them into a temporary project and runs pytest
there. The files in ``conftests/`` become that project's ``conftest.py``.
"""

collect_ignore_glob = ["*"]
