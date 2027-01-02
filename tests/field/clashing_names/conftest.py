"""Keep pytest from collecting these files, because ``trips.py`` raises on import.

``tests/field/test_shared_type_name_clash.py`` imports them.
"""

collect_ignore_glob = ["*.py"]
