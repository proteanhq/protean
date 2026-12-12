"""Keep the main suite from collecting these files.

Each file is a whole domain module. A test in the parent folder copies it into
a package in a temporary folder and imports it there, so a scan reads its source.
"""

collect_ignore_glob = ["*.py"]
