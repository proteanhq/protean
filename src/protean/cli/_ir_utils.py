"""IR loaders for the ``ir`` and ``docs`` commands, from a domain or a JSON file."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn, cast

import typer
from rich import print
from rich.markup import escape

from protean.cli.result import (
    describe_exception,
    emit_usage_error,
    stdout_to_stderr,
)
from protean.exceptions import NoDomainException
from protean.utils.domain_discovery import derive_domain
from protean.utils.logging import get_logger

if TYPE_CHECKING:
    from protean.domain import Domain

logger = get_logger(__name__)


def _abort_load(
    message: str,
    *,
    as_json: bool,
    usage_exit: bool = False,
    exc: BaseException | None = None,
) -> NoReturn:
    """Report an IR-load failure and exit.

    Under ``as_json``, write the shared ``status="error"`` envelope to stdout
    and exit 2, so stdout holds one JSON object. Under ``usage_exit`` alone,
    write a red line to stderr, write nothing to stdout, and exit 2. Otherwise,
    write a red line to stdout and raise ``typer.Abort``, which exits 1.
    """
    if usage_exit and not as_json:
        # No log call here: unconfigured logging writes to stdout, and this
        # path promises a clean stdout with the error on stderr alone.
        emit_usage_error(as_json=False, message=f"Error: {message}")
    logger.error(message)
    if as_json:
        emit_usage_error(as_json=True, message=message)
    # Escape the message so a literal ``[lint]`` is not read as a markup tag.
    print(f"[red]Error:[/red] {escape(message)}")
    raise typer.Abort() from exc


def load_domain(
    domain_path: str, *, as_json: bool = False, usage_exit: bool = False
) -> Domain:
    """Import and initialise the domain at ``domain_path`` and return it.

    On failure, report the error and exit. Under ``as_json``, the error
    envelope goes to stdout and the exit code is 2. Under ``usage_exit``, the
    message goes to stderr and the exit code is 2. Otherwise, raise
    ``typer.Abort``.
    """
    try:
        with stdout_to_stderr():
            derived_domain = derive_domain(domain_path)
    except NoDomainException as exc:
        _abort_load(
            f"Error loading Protean domain: {exc.args[0]}",
            as_json=as_json,
            usage_exit=usage_exit,
            exc=exc,
        )
    except Exception as exc:  # noqa: BLE001 - CLI boundary: importing user code can raise anything
        # At import, discovery converts only ImportError to NoDomainException.
        # Any other error at import, such as a SyntaxError or a RuntimeError,
        # also means the domain did not load.
        _abort_load(
            f"Error loading Protean domain: {describe_exception(exc)}",
            as_json=as_json,
            usage_exit=usage_exit,
            exc=exc,
        )

    assert derived_domain is not None

    try:
        with stdout_to_stderr():
            derived_domain.init()
    except Exception as exc:  # noqa: BLE001 - CLI boundary: user domain code can raise anything
        _abort_load(
            f"Error initialising Protean domain: {exc}",
            as_json=as_json,
            usage_exit=usage_exit,
            exc=exc,
        )

    return derived_domain


def load_domain_ir(
    domain_path: str, *, as_json: bool = False, usage_exit: bool = False
) -> dict[str, Any]:
    """Load the domain at ``domain_path`` and return its IR.

    On failure, report the error and exit as :func:`load_domain` does.
    """
    derived_domain = load_domain(domain_path, as_json=as_json, usage_exit=usage_exit)

    try:
        # Building the IR imports and runs any ``[lint].rules`` callables.
        with stdout_to_stderr():
            return derived_domain.to_ir()
    except Exception as exc:  # noqa: BLE001 - CLI boundary: report any IR build failure
        _abort_load(
            f"Error generating IR from Protean domain: {exc}",
            as_json=as_json,
            usage_exit=usage_exit,
            exc=exc,
        )


def load_ir_file(
    path: str, *, as_json: bool = False, usage_exit: bool = False
) -> dict[str, Any]:
    """Load an IR dict from the JSON file at ``path``.

    These failures report the error and exit as :func:`load_domain` does:

    - The file is missing or unreadable.
    - The bytes are not UTF-8.
    - The text is not valid JSON.
    - The JSON is not an object.
    """
    file_path = Path(path)
    # Before Python 3.14, is_file() raises PermissionError when a parent
    # directory is not searchable, so the check sits inside the handler.
    try:
        is_regular_file = file_path.is_file()
    except OSError as exc:
        _abort_load(
            f"could not read {path}: {exc}",
            as_json=as_json,
            usage_exit=usage_exit,
            exc=exc,
        )
    if not is_regular_file:
        _abort_load(
            f"file not found or not a regular file: {path}",
            as_json=as_json,
            usage_exit=usage_exit,
        )
    try:
        file_contents = file_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _abort_load(
            f"could not read {path}: {exc}",
            as_json=as_json,
            usage_exit=usage_exit,
            exc=exc,
        )
    try:
        data = json.loads(file_contents)
    except json.JSONDecodeError as exc:
        _abort_load(
            f"invalid JSON in {path}: {exc}",
            as_json=as_json,
            usage_exit=usage_exit,
            exc=exc,
        )
    # An IR is a JSON object. A file that parses to a list or scalar would blow
    # up later in the catalog builder, so reject it here where the message can
    # still name the file.
    if not isinstance(data, dict):
        _abort_load(
            f"IR file is not a JSON object: {path}",
            as_json=as_json,
            usage_exit=usage_exit,
        )
    # json.loads returns Any, and the check above proves the value is a dict.
    return cast("dict[str, Any]", data)
