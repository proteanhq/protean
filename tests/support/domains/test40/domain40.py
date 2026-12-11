"""A domain module that raises ``RuntimeError`` on import.

The ``RuntimeError`` reaches ``__import__`` unchanged. ``locate_domain`` wraps
only an ``ImportError`` in ``NoDomainException``. The ``verify``, ``check``
and shared CLI loader tests use it for the branch that catches any other
exception from domain discovery.
"""

raise RuntimeError("domain40 intentionally fails to import")
