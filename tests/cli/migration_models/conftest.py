"""Keep the main suite from collecting these files.

Each domain module here is a whole ``domain.py`` that a test in the parent
folder copies into a project. Importing one registers its elements on a new
domain, so only the ``protean db`` command under test loads it.
``start_revision.py`` is a migration script that changes nothing.
"""

collect_ignore_glob = ["*.py"]
