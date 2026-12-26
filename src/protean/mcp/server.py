"""The MCP SDK server over the framework operations in :mod:`protean.mcp.tools`."""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any, cast

# Importing this module needs the ``mcp`` extra. ``import protean`` never
# reaches it. ``protean mcp`` imports it lazily and turns a missing extra into
# an install hint.
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from protean import __version__
from protean.mcp import tools

_INSTRUCTIONS = (
    "Protean framework tools answered from the installed version. Use `validate` "
    "for a go/no-go check that a domain loads and has no error-level finding, "
    "`check` for the full diagnostic report, `introspect` for the domain's Intermediate "
    "Representation, `explain` to understand a diagnostic code, and `scaffold` to "
    "preview (and, on consent, write) a new element slice. The read tools "
    "auto-discover the domain from the working directory; pass `domain` to point "
    "at another. `validate`, `check` and `introspect` load the domain in a new "
    "process on each call, so they reflect edits made since the last call."
)


def _as_tool[F: Callable[..., object]](
    fn: F, call: Callable[..., object] | None = None
) -> F:
    """Wrap a :mod:`protean.mcp.tools` function so that its ``McpToolError`` becomes a ``ToolError``.

    The SDK shows a ``ToolError`` to the model as an error result. It treats
    any other exception as a server crash and hides the message.

    ``functools.wraps`` sets ``__wrapped__``. ``inspect.signature`` follows
    ``__wrapped__`` when the SDK builds the input schema. The SDK therefore
    gets the wrapped function's signature and docstring, though ``wrapper``
    takes ``*args`` and ``**kwargs``.

    When ``call`` is given, the wrapper runs it in place of ``fn``. The client
    still sees the name, signature and docstring of ``fn``.
    """
    target = fn if call is None else call

    @functools.wraps(fn)
    def wrapper(*args: object, **kwargs: object) -> object:
        try:
            return target(*args, **kwargs)
        except tools.McpToolError as exc:
            raise ToolError(str(exc)) from exc

    # The cast gives callers the wrapped function's signature in place of
    # ``(*args, **kwargs) -> object``.
    return cast(F, wrapper)


def build_server(log_kwargs: dict[str, Any] | None = None) -> MCPServer:
    """Return the Protean MCP server with the tools of :mod:`protean.mcp.tools` registered.

    The server carries the installed framework version. A client therefore
    sees which Protean answers it.

    ``log_kwargs`` holds the
    [`configure_logging`][protean.utils.logging.configure_logging] arguments
    that ``validate``, ``check`` and ``introspect`` apply in the process each
    call starts. ``None`` applies ``configure_logging()`` with no arguments.
    Each value must be picklable. With a local function, a lambda or an open
    stream in it, those three tools return an error result.
    """
    server: MCPServer = MCPServer(
        name="protean",
        version=__version__,
        instructions=_INSTRUCTIONS,
    )

    # The SDK derives each tool's input schema from the function's type hints and
    # its description from the docstring, both preserved through the wrapper.
    child_logging = log_kwargs or {}
    for fn, call in (
        (tools.validate, tools._validate),
        (tools.check, tools._check),
        (tools.introspect, tools._introspect),
    ):
        bound = functools.partial(call, log_kwargs=child_logging)
        server.tool()(_as_tool(fn, bound))
    server.tool()(_as_tool(tools.explain))
    server.tool()(_as_tool(tools.scaffold))

    return server
