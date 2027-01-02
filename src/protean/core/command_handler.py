"""The command handler base class and the factory that registers a command handler."""

from typing import TYPE_CHECKING, Any, ClassVar, Self, override

from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.utils import DomainObjects, _check_part_of_kind, _derive_element_class
from protean.utils.container import Element, OptionsMixin
from protean.utils.mixins import HandlerMixin

if TYPE_CHECKING:
    from collections.abc import Iterable
    from datetime import timedelta

    from protean.domain import Domain
    from protean.server.subscription.profiles import (
        SubscriptionProfile,
        SubscriptionType,
    )


class CommandHandler(Element, HandlerMixin, OptionsMixin):
    """Base class for command handlers, which process the commands for one aggregate.

    Each method marked ``@handle(SomeCommand)`` processes one command class and
    changes the aggregate's state. Subscription options control how the server
    reads the handler's commands.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other command handlers. A class statement does not register it in a domain. |
    | ``part_of`` | ``type`` or ``str`` | Required | The aggregate whose commands this handler processes, as the class or its name. |
    | ``stream_category`` | ``str`` | ``None`` | Read-only. Derived from the associated aggregate's stream category. |
    | ``timeout`` | seconds or ``timedelta`` | ``None`` | Default validity window for commands routed to this handler. Overrides the domain-level ``command_default_timeout``. A deadline or timeout passed to ``domain.process()`` overrides it. ``None`` uses ``command_default_timeout``, and when that is unset too, commands get no window. |
    | ``retries`` | ``int`` | ``None`` | Maximum retry attempts on a transient exception. Overrides the domain-level ``server.transient_retry`` config. ``None`` uses that config. |
    | ``backoff`` | ``str`` | ``None`` | Delay strategy between retries: ``"exponential"``, ``"linear"`` or ``"fixed"``. ``None`` uses the ``server.transient_retry`` config. |
    | ``retry_exceptions`` | ``type``, ``str`` or an iterable of them | ``None`` | Exception classes or dotted paths treated as transient. They replace the configured set. ``None`` uses the ``server.transient_retry`` config. Its default set is ``ConnectionError``, ``TimeoutError`` and ``SendError``. |
    | ``sequential_by`` | ``str`` | ``None`` | Name of a direct attribute on every command the handler handles. Registration checks that each command has the attribute, that the stream category has one key, and that the broker supports it. The server handles the commands with one value in order when it reads them from the broker. |
    | ``subscription_type`` | ``SubscriptionType`` or ``str`` | ``None`` | The subscription type (STREAM or EVENT_STORE), as the enum member or its name. ``None`` uses ``server.default_subscription_type``. |
    | ``subscription_profile`` | ``SubscriptionProfile`` or ``str`` | ``None`` | A built-in profile (PRODUCTION, FAST, BATCH, DEBUG, PROJECTION) as the enum member or its name, or a custom profile name from ``[server.profiles]``. |
    | ``subscription_config`` | ``dict`` | ``{}`` | Custom configuration overrides that take precedence over profile defaults. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this handler. |

    Configuration Priority (highest to lowest):

        1. Handler class keyword ``subscription_config``
        2. Handler class keyword ``subscription_type``
        3. Handler class keyword ``subscription_profile``
        4. Server-level defaults
        5. The profile that ``server.default_subscription_profile`` names, used only
           when no higher level names a profile
        6. Hardcoded defaults

    A ``profile`` in ``subscription_config`` replaces ``subscription_profile`` and
    applies at level 3, below ``subscription_type``.

    The command handlers of one stream category share a subscription. It takes its
    settings from the first handler registered. A
    ``[server.subscriptions.<HandlerName>]`` block has no effect for a command handler.

    Example::

        class OrderCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
            subscription_config={"messages_per_tick": 50},
        ):
            @handle(PlaceOrder)
            def handle_place_order(self, command):
                pass
    """

    element_type = DomainObjects.COMMAND_HANDLER

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            part_of: type | str | None = None,
            timeout: "float | timedelta | None" = None,
            retries: int | None = None,
            backoff: str | None = None,
            retry_exceptions: "type | str | Iterable[type | str] | None" = None,
            sequential_by: str | None = None,
            subscription_type: "SubscriptionType | str | None" = None,
            subscription_profile: "SubscriptionProfile | str | None" = None,
            subscription_config: dict[str, Any] | None = None,
            suppress_checks: tuple[str, ...] = (),
            deprecated: "str | dict[str, str] | None" = None,
        ) -> None: ...

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("part_of", None),
        ("stream_category", None),
        ("timeout", None),
        ("retries", None),
        ("backoff", None),
        ("retry_exceptions", None),
        ("sequential_by", None),
        ("subscription_type", None),
        ("subscription_profile", None),
        ("subscription_config", {}),
        ("suppress_checks", ()),
    ]

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is CommandHandler:
            raise NotSupportedError("CommandHandler cannot be instantiated")
        return super().__new__(cls)


def derive_command_stream_category(aggregate_cls: Any) -> str:
    """Return the command stream category of ``aggregate_cls``, ``<stream category>:command``.

    ``command_handler_factory`` applies it to a class ``part_of`` at
    registration, and ``ElementResolver`` applies it once it resolves a string
    ``part_of``. ``Domain.init()`` applies it again for an aggregate the domain
    registered, because the aggregate's category can change after the handler
    registers.
    """
    return f"{aggregate_cls.meta_.stream_category}:command"


def command_handler_factory[T: OptionsMixin](
    element_cls: type[T], domain: Any, **opts: Any
) -> type[T]:
    """Build a command handler class from ``element_cls`` and its options."""
    element_cls = _derive_element_class(element_cls, CommandHandler, **opts)

    if not (element_cls.meta_.part_of):
        raise IncorrectUsageError(
            f"Command Handler `{element_cls.__name__}` needs to be associated with an Aggregate"
        )

    _check_part_of_kind(element_cls)

    # ``stream_category`` always comes from the aggregate, over any value
    # passed. For a string ``part_of``, ``ElementResolver`` sets it once it
    # resolves the aggregate.
    if not isinstance(element_cls.meta_.part_of, str):
        element_cls.meta_.stream_category = derive_command_stream_category(
            element_cls.meta_.part_of
        )

    return element_cls
