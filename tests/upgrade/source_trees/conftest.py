"""Keep pytest from collecting the source trees.

The ``protean upgrade`` tests read these files as source. The code uses names
that Protean no longer has.
"""

collect_ignore_glob = ["*.py"]
