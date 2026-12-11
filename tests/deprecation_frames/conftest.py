"""Keep the main suite from collecting these files.

``tests/test_deprecation.py`` runs each file with ``exec`` in a namespace it
builds. Most tests set ``__name__`` in that namespace, so the functions report
that module name. Imported as they are, they would report the wrong one.
"""

collect_ignore_glob = ["*.py"]
