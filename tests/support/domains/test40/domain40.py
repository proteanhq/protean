"""Test domain module that raises on import.

Raising a plain ``RuntimeError`` at module scope reaches ``__import__`` as
that ``RuntimeError``, not the ``ImportError`` that ``locate_domain`` wraps in
``NoDomainException``. Tests of ``verify``, ``check`` and the shared CLI
loader use it to exercise the paths that catch any other exception from
domain discovery.
"""

raise RuntimeError("domain40 intentionally fails to import")
