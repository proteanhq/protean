"""The files here import and run only inside a project's ``domain.py``.

``tests.support.migrations`` reads each model, and ``MigrationsProject.write``
appends it to that file, after the header that binds ``domain``.
"""

collect_ignore_glob = ["*.py"]
