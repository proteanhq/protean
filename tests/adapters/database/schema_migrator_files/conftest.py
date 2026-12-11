"""Keep the main suite from collecting these files.

A test in the parent folder copies each file into a project: ``shop_domain.py``
is the start of the ``shop.py`` domain module, and ``seed_revision.py`` is a
migration script that Alembic loads from the project's ``versions`` folder.
"""

collect_ignore_glob = ["*.py"]
