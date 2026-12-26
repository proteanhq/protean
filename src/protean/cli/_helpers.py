"""Helpers shared by the ``protean`` CLI subcommands."""

# ``cli/__init__.py`` imports every subcommand module. If a subcommand imported
# these helpers from ``cli/__init__.py``, the imports would be circular.

import functools
import os
import sys
import warnings
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from importlib.util import find_spec
from typing import TYPE_CHECKING, Any, NoReturn

import typer
from rich import print

from protean._deprecation import ProteanDeprecationWarning
from protean.cli.result import (
    describe_exception,
    emit_usage_error,
    stdout_to_stderr,
)
from protean.exceptions import NoDomainException
from protean.utils.dependencies import (
    FEATURE_EXTRA_MODULES,
    FeatureExtra,
    missing_dependency_message,
)
from protean.utils.domain_discovery import derive_domain
from protean.utils.logging import get_logger

if TYPE_CHECKING:
    from protean.domain import Domain

logger = get_logger(__name__)

# Typer context key for the CLI logging state. The root callback sets it when a
# logging flag was given. When a subcommand finds the key, it does not set up
# logging at bootstrap.
CTX_LOG_CONFIGURED = "_protean_log_configured"

# Typer context keys for the root callback's logging flags. ``server`` and
# ``observatory`` pass them to ``Domain.configure_logging()`` as overrides.
# ``CTX_LOG_DICT_CONFIG`` holds the parsed ``--log-config`` dict. ``server``
# also hands this dict to its worker processes. ``mcp`` reads all three keys and
# passes the settings to the process that each read tool starts.
CTX_LOG_LEVEL = "_protean_log_level"
CTX_LOG_FORMAT = "_protean_log_format"
CTX_LOG_DICT_CONFIG = "_protean_log_dict_config"


@contextmanager
def visible_deprecations() -> Iterator[None]:
    """Print the Protean deprecation warnings raised in the block to stderr.

    The user's own filters from ``-W`` or ``PYTHONWARNINGS`` take precedence.
    """
    # Python's default filters hide a deprecation warning raised outside
    # ``__main__``, so a command would print nothing without this filter.
    with warnings.catch_warnings():
        if not sys.warnoptions:
            warnings.simplefilter("default", ProteanDeprecationWarning)
        yield


def log_flag_overrides(parent_obj: dict[str, Any]) -> dict[str, Any]:
    """Return the ``level`` and ``format`` given by ``--log-level`` and ``--log-format``.

    The dict leaves out each flag that was not given.
    """
    overrides: dict[str, Any] = {}
    if parent_obj.get(CTX_LOG_LEVEL) is not None:
        overrides["level"] = parent_obj[CTX_LOG_LEVEL]
    if parent_obj.get(CTX_LOG_FORMAT) is not None:
        overrides["format"] = parent_obj[CTX_LOG_FORMAT]
    return overrides


def apply_domain_logging(domain: "Domain", parent_obj: dict[str, Any]) -> None:
    """Apply the domain's ``[logging]`` configuration for a long-running command.

    The root callback's ``--log-level`` and ``--log-format`` override the level
    and format. The rest of ``[logging]`` still applies. The function applies
    nothing when a ``--log-config`` file was given or ``PROTEAN_NO_AUTO_LOGGING``
    is ``1`` or ``true``. The function then leaves the user's own logging
    configuration unchanged.
    """
    if parent_obj.get(CTX_LOG_DICT_CONFIG) is not None:
        return
    if os.environ.get("PROTEAN_NO_AUTO_LOGGING", "").lower() in ("1", "true"):
        return

    domain.configure_logging(**log_flag_overrides(parent_obj))


@contextmanager
def cli_exception_handler(command: str) -> Iterator[None]:
    """Log an unhandled exception from a CLI command, then re-raise it.

    ``logger.exception`` writes the failure as structured output. Typer exits
    with a non-zero code when the handler re-raises. ``typer.Exit``,
    ``typer.Abort``, ``SystemExit`` and ``KeyboardInterrupt`` pass through
    without a log entry.
    """
    try:
        yield
    except (typer.Exit, typer.Abort, SystemExit, KeyboardInterrupt):
        raise
    except Exception:  # logs any command failure, then re-raises for a non-zero exit
        logger.exception("cli.command_failed", command=command, argv=sys.argv)
        raise


def abort_for_missing_dependency(
    extra: FeatureExtra,
    feature: str,
    exc: ImportError,
) -> NoReturn:
    """Turn an absent optional dependency into an install hint and abort.

    Call this from a subcommand's ``except ImportError`` block after a lazy
    import of a feature's optional packages.

    Args:
        extra: The ``protean[<extra>]`` that provides the packages.
        feature: The feature name shown in the message.
        exc: The caught ``ImportError``.

    Raises:
        typer.Abort: When a package the extra provides is not installed. A
            one-line message naming the extra to install is printed first.
        ImportError: ``exc`` unchanged, when every package the extra provides
            is importable.
    """
    # A package can be installed and still fail to import. Python then raises
    # an ImportError with the package's name. An install hint built from
    # ``exc.name`` would name a package the user already has. ``find_spec``
    # reports only the packages that are absent.
    missing = [pkg for pkg in FEATURE_EXTRA_MODULES[extra] if find_spec(pkg) is None]
    if not missing:
        raise exc
    msg = f"Error: {missing_dependency_message(missing[0], extra, feature)}"
    # Rich's print would read "[<extra>]" in "protean[<extra>]" as a markup tag
    # and strip it. The printed install command would then not work.
    typer.echo(msg)
    logger.error(msg)
    raise typer.Abort() from exc


def load_domain(
    domain_path: str, *, as_json: bool = False, connect: bool = True
) -> "Domain":
    """Load and initialize the domain at ``domain_path``, or abort.

    When the domain is missing or cannot be discovered, print a message and
    raise ``typer.Abort``. Typer then exits non-zero. Any other error that the
    domain module raises at import propagates unchanged, unless ``as_json``
    reports it.

    Args:
        domain_path: Where to find the domain, in any form ``derive_domain``
            accepts.
        as_json: Report a load or init failure as the shared
            ``status="error"`` envelope on stdout and exit ``2``. With the
            envelope, the command's machine output stays exactly one JSON
            object. Pass it from a command that emits the result envelope.
        connect: When ``False``, initialize the domain without connecting to
            its databases. A command that only renders SQL passes ``False``.
    """
    try:
        with stdout_to_stderr():
            derived_domain = derive_domain(domain_path)
    except NoDomainException as exc:
        msg = f"Error loading Protean domain: {exc.args[0]}"
        logger.error(msg)
        if as_json:
            emit_usage_error(as_json=True, message=msg)
        print(msg)
        raise typer.Abort() from exc
    except Exception as exc:
        # At import, discovery converts only ImportError to NoDomainException.
        # Any other error at import, such as a SyntaxError or a RuntimeError,
        # also means the domain did not load.
        if as_json:
            msg = f"Error loading Protean domain: {describe_exception(exc)}"
            logger.error(msg)
            emit_usage_error(as_json=True, message=msg)
        raise

    assert derived_domain is not None

    try:
        with stdout_to_stderr():
            if connect:
                derived_domain.init()
            else:
                derived_domain._init(connect=False)
    except Exception as exc:
        if as_json:
            msg = f"Error initialising Protean domain: {exc}"
            logger.error(msg)
            emit_usage_error(as_json=True, message=msg)
        raise
    return derived_domain


def handle_cli_exceptions(
    command_name: str,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Wrap a CLI command so that ``cli_exception_handler`` logs its exceptions.

    Usage::

        @app.command()
        @handle_cli_exceptions("db setup")
        def setup(...):
            ...
    """

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            with cli_exception_handler(command_name):
                return func(*args, **kwargs)

        return wrapper

    return decorator
