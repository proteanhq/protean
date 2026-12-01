"""The `protean shell` command."""

import sys
import typing
from typing import Annotated

import typer

from protean.cli._helpers import abort_for_missing_dependency, handle_cli_exceptions
from protean.exceptions import NoDomainException
from protean.utils.domain_discovery import derive_domain
from protean.utils.logging import get_logger

logger = get_logger(__name__)


@handle_cli_exceptions("shell")
def shell(
    domain: Annotated[str, typer.Option()] = ".",
    traverse: Annotated[bool, typer.Option()] = False,
) -> None:
    """Open an IPython shell with the domain and its elements in the namespace."""
    # IPython comes with the optional protean[shell] extra. The command imports it
    # before it loads the domain. The command then exits with an install hint
    # before any domain work.
    try:
        from IPython.terminal.embed import (  # noqa: PLC0415, T100  # protean shell embeds IPython on purpose
            InteractiveShellEmbed,
        )
    except ImportError as exc:
        abort_for_missing_dependency("shell", "'protean shell'", exc)

    try:
        domain_instance = derive_domain(domain)
    except NoDomainException as exc:
        logger.error(f"Error loading Protean domain: {exc.args[0]}")
        raise typer.Abort() from exc

    if domain_instance is None:
        logger.error("Could not derive a Protean domain")
        raise typer.Abort()

    if traverse:
        print("Traversing directory to load all modules...")
    domain_instance.init(traverse=traverse)

    with domain_instance.domain_context():
        ctx: dict[str, typing.Any] = {}
        ctx.update(domain_instance.make_shell_context())

        banner = (
            f"Python {sys.version} on {sys.platform}\n"
            f"    location: {sys.executable}\n"
            f"Domain: {domain_instance.name}\n"
        )
        # The shell embeds IPython on purpose, so the debugger-call rule (T100) is
        # silenced.
        ipshell = InteractiveShellEmbed(  # type: ignore[no-untyped-call]  # noqa: T100  # IPython ships no py.typed
            banner1=banner, user_ns=ctx
        )

        ipshell()
