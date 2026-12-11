"""A domain module whose own top-level import fails.

The ``ImportError`` comes from inside the domain module, a different case from "module not found".
``locate_domain`` wraps this case in ``NoDomainException`` with a "While
importing ..." message, the same exception class it uses for "module not
found". Tests use it for the ``verify`` branch that tells the two apart. This
case is a load failure (exit 2), and a missing domain is a usage error (exit 1).
"""

import this_module_does_not_exist_anywhere  # noqa: F401
