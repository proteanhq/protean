"""The event handler base class and the factory that registers an event handler."""

import logging
from typing import TYPE_CHECKING, Any, ClassVar, Self, TypeVar, cast

from typing_extensions import override

from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.utils import DomainObjects, _check_part_of_kind, _derive_element_class
from protean.utils.container import DerivedDefault, Element, OptionsMixin
from protean.utils.mixins import HandlerMixin

if TYPE_CHECKING:
    from collections.abc import Iterable

    from protean.domain import Domain
    from protean.server.subscription.profiles import (
        SubscriptionProfile,
        SubscriptionType,
    )

logger = logging.getLogger(__name__)


class BaseEventHandler(Element, HandlerMixin, OptionsMixin):
    """Base class for event handlers, which process domain events.

    The server engine runs event handlers, except when ``event_processing`` is
    ``"sync"``. The Unit of Work then runs them as it commits, before the commit
    returns.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other event handlers. A class statement does not register it in a domain. |
    | ``part_of`` | ``type`` or ``str`` | ``None`` | The aggregate whose events this handler processes, as the class or its name. Registration fails unless ``part_of`` or ``stream_category`` is set. |
    | ``source_stream`` | ``str`` | ``None`` | Only events whose origin stream is in this category reach the handler. A value without ``::`` gets the domain prefix. Only an event store subscription applies this filter. |
    | ``stream_category`` | ``str`` | From ``part_of`` | The stream category to subscribe to. A value without ``::`` gets the domain prefix (``all_orders`` becomes ``<domain>::all_orders``). ``$all`` stays as written. |
    | ``retries`` | ``int`` | ``None`` | Maximum retry attempts on a transient exception. It overrides the domain-level ``server.transient_retry`` config. ``None`` uses that config. |
    | ``backoff`` | ``str`` | ``None`` | Delay strategy between retries: ``"exponential"``, ``"linear"`` or ``"fixed"``. ``None`` uses the ``server.transient_retry`` config. |
    | ``retry_exceptions`` | ``type``, ``str`` or an iterable of them | ``None`` | Exception classes or dotted paths treated as transient. They replace the configured set. ``None`` uses the ``server.transient_retry`` config. That config's default set is ``ConnectionError``, ``TimeoutError`` and ``SendError``. |
    | ``sequential_by`` | ``str`` | ``None`` | Name of a direct attribute on every event the handler handles. The publisher routes each event to a partition stream for its value of that attribute. The handler never runs two events with the same value at the same time. ``domain.init()`` raises when a handled event lacks the attribute. It also raises when two handlers set different keys on one stream category. It raises as well when the broker cannot partition streams, except for the inline broker. Partitioning applies only to a stream subscription. An event-store subscription ignores it, and the inline broker treats it as a no-op. ``None`` declares no key. A stream subscription on a category that another handler partitions still consumes it partition by partition. |
    | ``subscription_type`` | ``SubscriptionType`` or ``str`` | ``None`` | The subscription type (STREAM or EVENT_STORE), as the enum member or its name. ``None`` uses ``server.default_subscription_type``. |
    | ``subscription_profile`` | ``SubscriptionProfile`` or ``str`` | ``None`` | A built-in profile (PRODUCTION, FAST, BATCH, DEBUG, PROJECTION) as the enum member or its name, or a custom profile name from ``[server.profiles]``. |
    | ``subscription_config`` | ``dict`` | ``{}`` | Custom configuration overrides that take precedence over profile defaults. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this handler. |

    The subscription options combine with server-level settings in a fixed
    priority order. See the server configuration reference for that order,
    and the event handlers guide for a walk-through.

    Example::

        @domain.event_handler(
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
            subscription_config={"messages_per_tick": 50},
        )
        class OrderEventHandler(BaseEventHandler):
            @handle(OrderPlaced)
            def handle_order_placed(self, event):
                pass

    A handler that reads every stream from the event store::

        @domain.event_handler(
            stream_category="$all",
            subscription_type=SubscriptionType.EVENT_STORE,
            subscription_profile=SubscriptionProfile.PROJECTION,
        )
        class ProjectionBuilder(BaseEventHandler):
            @handle(OrderPlaced)
            def handle_order_placed(self, event):
                pass
    """

    element_type = DomainObjects.EVENT_HANDLER

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            part_of: type | str | None = None,
            source_stream: str | None = None,
            stream_category: str | None = None,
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

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is BaseEventHandler:
            raise NotSupportedError("BaseEventHandler cannot be instantiated")
        return super().__new__(cls)

    # The factory sets this when ``stream_category`` comes from ``part_of``,
    # and ``Domain.init()`` then reads the category again from the aggregate.
    _stream_category_from_aggregate: ClassVar[bool] = False

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("part_of", None),
        ("source_stream", None),
        # A string ``part_of`` is not resolved at class creation.
        # ``ElementResolver`` fills in ``stream_category`` once it resolves the
        # reference. Protean reads this default only when ``stream_category``
        # is unset. By then ``part_of`` is resolved onto ``meta_``. The default
        # skips a class that is not an aggregate. The factory then raises an
        # ``IncorrectUsageError`` that names the kinds ``part_of`` accepts.
        # ``Domain.init()`` reads the category again from an aggregate the
        # domain registered, because the aggregate may register after the
        # handler.
        (
            "stream_category",
            DerivedDefault(
                lambda cls: (
                    cls.meta_.part_of.meta_.stream_category
                    if getattr(
                        getattr(cls.meta_, "part_of", None), "element_type", None
                    )
                    == DomainObjects.AGGREGATE
                    else None
                )
            ),
        ),
        ("retries", None),
        ("backoff", None),
        ("retry_exceptions", None),
        ("sequential_by", None),
        ("subscription_type", None),
        ("subscription_profile", None),
        ("subscription_config", {}),
        ("suppress_checks", ()),
    ]


_T = TypeVar("_T", bound=OptionsMixin)


def _in_domain(category: str | None, domain: Any) -> str | None:
    if category and category != "$all" and "::" not in category:
        return f"{domain.normalized_name}::{category}"
    return category


def event_handler_factory(element_cls: type[_T], domain: Any, **opts: Any) -> type[_T]:
    """Build an event handler class from ``element_cls`` and the decorator options.

    A ``stream_category`` or ``source_stream`` without ``::`` gets the domain's
    prefix.
    """
    element_cls = _derive_element_class(element_cls, BaseEventHandler, **opts)

    if not (element_cls.meta_.part_of or element_cls.meta_.stream_category):
        raise IncorrectUsageError(
            f"Event Handler `{element_cls.__name__}` needs to be associated with an aggregate or a stream"
        )

    _check_part_of_kind(element_cls)
    cast("type[BaseEventHandler]", element_cls)._stream_category_from_aggregate = (
        "stream_category" not in opts
    )

    # A category without ``::`` names a stream inside this domain. A category
    # read from a registered aggregate already carries the prefix.
    meta = element_cls.meta_
    meta.stream_category = _in_domain(meta.stream_category, domain)
    meta.source_stream = _in_domain(meta.source_stream, domain)

    return element_cls
