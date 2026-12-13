"""The CLI result envelope, its JSON Schema and the exit-code convention.

Three commands print JSON outside the envelope. ``ir diff`` and
``upgrade --check`` follow the exit-code convention and print their own
``--format json`` shapes.
``ir check`` follows neither the envelope nor the exit-code convention.
"""

from __future__ import annotations

import contextlib
import json
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal, NoReturn

import typer
from rich.console import Console
from rich.markup import escape

ENVELOPE_VERSION = "0.1.0"

_CLI_DIR = Path(__file__).parent
SCHEMA_PATH = _CLI_DIR / "schema" / f"v{ENVELOPE_VERSION}" / "envelope.schema.json"

# The CLI exit-code convention. ``EXIT_FAILURE`` means the command ran and
# found a failure it is designed to detect. The envelope carries the detail.
# ``EXIT_USAGE`` means a usage or environment error the command could not run
# past: a bad option, a missing or unloadable domain, malformed config or IO.
# Click also exits with 2 for a bad command line. A command that never sets
# the code still follows the convention. Codes 3 and up are command-specific.
# Each command documents its own, such as ``verify``'s 3, 4 and 5.
EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2

# The envelope's coarse verdict, which maps to an exit-code class. A
# command's fine-grained severity goes under ``data``.
EnvelopeStatus = Literal["pass", "fail", "error"]

# Usage/environment errors write to stderr so ``--json`` keeps stdout to the
# envelope alone.
_ERR_CONSOLE = Console(stderr=True)


def describe_exception(exc: BaseException) -> str:
    """Return ``"<Type>: <message>"`` for ``exc``, or its bare type name.

    The bare type name comes back when the message is empty or its ``__str__``
    raises.
    """
    try:
        text = str(exc)
    except Exception:  # noqa: BLE001 - a user exception's __str__ can raise anything
        text = ""
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


def print_error(message: str) -> None:
    """Write ``Error:`` in red, then ``message`` as plain text, to stderr."""
    # ``escape`` keeps a bracketed token such as ``[lint]`` in the message.
    _ERR_CONSOLE.print(f"[red]Error:[/red] {escape(message)}", soft_wrap=True)


def emit_usage_error(*, as_json: bool, message: str) -> NoReturn:
    """Report a usage or environment error and exit with :data:`EXIT_USAGE`.

    With ``as_json``, stdout gets only the envelope, with ``status="error"`` and
    the message under ``data.error``, so a pipe into ``jq`` still parses.
    Otherwise a red line goes to stderr.
    """
    if as_json:
        typer.echo(
            json.dumps(
                build_envelope(status="error", data={"error": message}, diagnostics=[]),
                indent=2,
                sort_keys=True,
            )
        )
    else:
        # ``escape`` keeps a bracketed token such as ``[lint]`` from being read
        # as rich markup and dropped. ``soft_wrap`` leaves wrapping to the
        # terminal, so the error stays one line for a script reading stderr.
        _ERR_CONSOLE.print(f"[red]{escape(message)}[/red]", soft_wrap=True)
    raise typer.Exit(code=EXIT_USAGE)


def route_logs_to_stderr(log_already_configured: bool = False) -> None:
    """Send all Protean logging to stderr.

    A command that writes a machine payload to stdout calls this before it
    loads the domain. Every later log line goes to stderr, including a line a
    domain module logs at import time.

    Args:
        log_already_configured: ``True`` when the CLI's ``--log-config``,
            ``--log-level`` or ``--log-format`` callback has configured
            logging. The ``CTX_LOG_CONFIGURED`` flag on ``ctx.obj`` records
            this. The call then leaves that configuration in place.
    """
    if log_already_configured:
        # configure_logging() rebuilds the root logger's handlers, so calling it
        # again would discard the configuration the CLI callback set up.
        return
    # The import is local, so ``protean --help`` and commands without a
    # machine payload do not load the logging subsystem.
    from protean.utils.logging import configure_logging  # noqa: PLC0415

    # Unconfigured structlog prints to stdout, so an import-time log line would
    # corrupt the payload. Domain.init configures logging only after the import,
    # and then sees the root handler installed here and leaves it alone.
    configure_logging()


# ``redirect_stdout`` swaps a process-global. The MCP server runs sync tools in
# worker threads, and two overlapping blocks would each restore the stream the
# other saved, leaving ``sys.stdout`` on stderr. The lock is re-entrant, so a
# block nested in the same thread still works.
_STDOUT_REDIRECT_LOCK = threading.RLock()


@contextlib.contextmanager
def stdout_to_stderr() -> Iterator[None]:
    """Send writes to ``sys.stdout`` to ``sys.stderr`` while the block runs.

    Wrap each call that imports or runs domain code, such as
    ``derive_domain``, ``Domain.init``, ``Domain.check``, ``Domain.to_ir`` and
    ``check_staleness``. A ``print()`` or an unconfigured log line in a domain
    module then stays out of the command's stdout payload. A write that
    bypasses ``sys.stdout``, such as ``os.write(1, ...)`` or a write to
    ``sys.__stdout__``, still reaches stdout. ``sys.stdout`` is restored when
    the block exits, including when the body raises. Blocks in different
    threads run one at a time.
    """
    # ``sys.stderr`` is read at entry because Click's ``CliRunner`` replaces it
    # for each invocation.
    with _STDOUT_REDIRECT_LOCK, contextlib.redirect_stdout(sys.stderr):
        yield


def load_envelope_schema() -> dict[str, Any]:
    """Return the JSON Schema of the result envelope."""
    # ``json.loads`` returns ``Any``, and the annotation narrows it to the
    # declared return type.
    schema: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return schema


def build_envelope(
    *,
    status: EnvelopeStatus,
    data: dict[str, Any],
    diagnostics: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build the result envelope a command prints under ``--json``.

    The envelope has exactly four keys: ``version``, ``status``, ``data`` and
    ``diagnostics``. It validates against :data:`SCHEMA_PATH`. The
    conformance tests validate the ``--json`` output of each command that
    prints the envelope. The function copies the ``diagnostics`` list, so a later
    change to the caller's list does not reach the envelope. It stores
    ``data`` and the diagnostic dicts by reference. That is safe because every
    caller serializes the envelope at once.

    Args:
        status: ``"pass"`` for exit 0, ``"fail"`` for a failure the command is
            designed to detect, or ``"error"`` for a usage or environment
            error it could not run past.
        data: The command's own detail, such as its status, counts or stage
            tree.
        diagnostics: Diagnostic records in the :mod:`protean.ir.diagnostics`
            shape, as plain dicts. Empty when the command has none.
    """
    return {
        "version": ENVELOPE_VERSION,
        "status": status,
        "data": data,
        "diagnostics": list(diagnostics),
    }
