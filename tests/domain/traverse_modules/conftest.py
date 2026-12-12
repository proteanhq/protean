"""Keep the main suite from collecting these files.

A test in the parent folder copies each module into a domain folder under
``tmp_path``, where ``Domain._traverse`` loads it.
"""

collect_ignore_glob = ["*.py"]
