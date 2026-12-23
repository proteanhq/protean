"""Read the app environment and debug flag from environment variables."""

import logging
import os

logger = logging.getLogger(__name__)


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
