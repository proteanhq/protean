"""The files here import and run only inside a project's ``domain.py``.

A test in the parent folder appends each model to that file, after the header
that binds ``domain``.
"""

collect_ignore_glob = ["*.py"]
