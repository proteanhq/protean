"""Keep the main suite from collecting these files.

``tests/test_deprecation.py`` runs each file with ``exec`` in a namespace whose
``__name__`` it sets, so the functions it defines report that module name.
Imported as they are, they would report the wrong one.
"""

collect_ignore_glob = ["*.py"]
