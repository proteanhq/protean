"""Keep ``--doctest-modules`` from importing ``my_app.py``.

Collection would leave ``my_app`` in ``sys.modules``, where a test that copies
the file into its own folder, or builds its own ``my_app``, would find it.
"""

collect_ignore_glob = ["*.py"]
