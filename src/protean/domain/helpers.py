"""Read the app environment and debug flag from environment variables."""

import logging
import os

logger = logging.getLogger(__name__)


# ``protean verify`` sets this variable for its pytest child. The pytest plugin
# then keeps a ``PROTEAN_ENV`` that is set and ignores ``--protean-env``, which the
# project's ``addopts`` can hold. The plugin, when loaded, removes the variable
# before any test runs.
ENV_PINNED_VAR = "_PROTEAN_ENV_PINNED"


def get_env() -> str:
    """Return the app environment from :envvar:`PROTEAN_ENV`, or ``'production'``."""
    return os.environ.get("PROTEAN_ENV") or "production"


def get_debug_flag() -> bool:
    """Return whether debug mode is on, from :envvar:`PROTEAN_DEBUG`.

    ``"0"``, ``"false"`` and ``"no"`` turn it off, in any case. When the variable
    is unset or empty, debug mode is on only if :func:`.get_env` returns
    ``'development'``.
    """
    val = os.environ.get("PROTEAN_DEBUG", "").strip()

    if not val:
        return get_env() == "development"

    return val.lower() not in ("0", "false", "no")
