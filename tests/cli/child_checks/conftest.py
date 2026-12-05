"""Keep the main suite from collecting these files.

Each file here runs in a child pytest session that ``protean verify``,
``protean test`` or a plain pytest call starts. A test in the parent folder
copies it into a temporary folder, under the ``test_*.py`` or ``conftest.py``
name that session collects.
"""

collect_ignore_glob = ["*.py"]
