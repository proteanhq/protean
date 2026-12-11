"""Keep the main suite from collecting these files.

``test_stable_surface.py`` runs each file in a fresh namespace with ``runpy``.
"""

collect_ignore_glob = ["*.py"]
