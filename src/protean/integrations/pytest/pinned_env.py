"""Pytest plugin that keeps the ``PROTEAN_ENV`` a run starts with.

``protean verify`` loads this module with ``-p`` in the pytest run it starts. The
Protean pytest plugin then ignores ``--protean-env``, which the project's
``addopts`` can hold.
"""
