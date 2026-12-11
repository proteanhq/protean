"""Each diagnostic rule gets its own ``test_<rule>.py`` file, so two rule changes do not edit one file.

Shared domain builders are in ``_helpers.py``. Shared fixtures are in
``tests/ir/elements.py`` and ``tests/ir/support.py``.
``conftest.py`` marks every test here ``no_test_domain``, so a new file needs no
marker.
"""
