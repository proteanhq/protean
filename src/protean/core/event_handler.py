"""Event Handler module for processing domain events.

This module provides the base class for event handlers, which are responsible
for reacting to domain events. Event handlers can be configured with subscription
settings to control how they consume messages.

Example:
    Basic event handler associated with an aggregate::

        @domain.event_handler(part_of=Order)
        class OrderEventHandler(BaseEventHandler):
            @handle(OrderPlaced)
            def handle_order_placed(self, event: OrderPlaced) -> None:
                # Handle the event
                pass

    Event handler with subscription configuration::

        from protean.server.subscription.profiles import (
            SubscriptionProfile,
            SubscriptionType,
        )

        @domain.event_handler(
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
        )
        class OrderEventHandler(BaseEventHandler):
            @handle(OrderPlaced)
            def handle_order_placed(self, event: OrderPlaced) -> None:
                pass

    Projection builder with EVENT_STORE subscription::

        @domain.event_handler(
            stream_category="$all",
            subscription_type=SubscriptionType.EVENT_STORE,
            subscription_profile=SubscriptionProfile.PROJECTION,
        )
        class ProjectionBuilder(BaseEventHandler):
            @handle(OrderPlaced)
            def handle_order_placed(self, event: OrderPlaced) -> None:
                # Build projection
                pass

    Custom subscription configuration overrides::

        @domain.event_handler(
            part_of=Order,
            subscription_profile=SubscriptionProfile.PRODUCTION,
            subscription_config={
                "messages_per_tick": 50,
                "max_retries": 5,
            },
        )
        class CustomOrderHandler(BaseEventHandler):
            pass
"""

import logging
from typing import Any, ClassVar, Self, TypeVar

from typing_extensions import override

from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.utils import DomainObjects, _check_part_of_kind, _derive_element_class
from protean.utils.container import DerivedDefault, Element, OptionsMixin
from protean.utils.mixins import HandlerMixin

logger = logging.getLogger(__name__)


class BaseEventHandler(Element, HandlerMixin, OptionsMixin):
    """Base class for event handlers, which process domain events.

    Handlers run in the server engine. When ``event_processing`` is ``"sync"``,
    they run instead when the Unit of Work commits, before it returns.

    **Meta Options**

    | Option | Type | Description |
    |--------|------|-------------|
    | ``part_of`` | ``type`` | The aggregate this handler is associated with. |
    | ``source_stream`` | ``str`` | Optional filter on the category of the stream that triggered an event. A value without ``::`` gets the domain prefix. |
    | ``stream_category`` | ``str`` | The stream category to subscribe to. Defaults to aggregate's category. A value without ``::`` gets the domain prefix (``all_orders`` becomes ``<domain>::all_orders``); ``$all`` stays as written. |
    | ``sequential_by`` | ``str`` | Partition key field name for per-key sequential processing. |
    | ``subscription_type`` | ``SubscriptionType`` or ``str`` | The subscription type (STREAM or EVENT_STORE), as the enum member or its name. |
    | ``subscription_profile`` | ``SubscriptionProfile`` or ``str`` | A built-in profile (PRODUCTION, FAST, BATCH, DEBUG, PROJECTION) as the enum member or its name, or a custom profile name from ``[server.profiles]``. |
    | ``subscription_config`` | ``dict`` | Custom configuration overrides that take precedence over profile defaults. |
    | ``retries`` | ``int`` | Maximum retries when the handler fails with a transient exception. Overrides the domain's ``server.transient_retry`` setting; ``None`` uses that setting. |
    | ``backoff`` | ``str`` | Delay strategy between transient retries: ``"exponential"``, ``"linear"`` or ``"fixed"``. ``None`` uses the domain setting. |
    | ``retry_exceptions`` | ``tuple`` | Exception types treated as transient, as classes or dotted paths. ``None`` uses the domain setting. |
    | ``suppress_checks`` | ``tuple`` | Diagnostic codes ``protean check`` should not report for this handler. |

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
    """

    element_type = DomainObjects.EVENT_HANDLER

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is BaseEventHandler:
            raise NotSupportedError("BaseEventHandler cannot be instantiated")
        return super().__new__(cls)

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("part_of", None),
        ("source_stream", None),
        # ``stream_category`` is derived from ``part_of``. When ``part_of`` is a
        # string reference, the aggregate is not yet resolved, so its
        # stream_category cannot be derived here; the ElementResolver fills it
        # in once the reference is resolved. This default is only consulted when
        # ``stream_category`` is unset, by which point ``part_of`` has already
        # been resolved onto ``meta_``. A class that is not an aggregate is
        # skipped here so that the factory can reject it with a clear message.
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
        # Transient-failure retry policy. ``retries`` (int) sets the max
        # retry attempts on transient exceptions and overrides the
        # domain-level ``server.transient_retry`` config; ``None`` defers to
        # it. ``backoff`` selects the delay strategy ("exponential" |
        # "linear" | "fixed"). ``retry_exceptions`` overrides which
        # exception types are treated as transient (classes or dotted paths).
        ("retries", None),
        ("backoff", None),
        ("retry_exceptions", None),
        # Partition-per-key sequential processing (ADR-0028). When set, its
        # value is the name of a direct attribute on every event this handler
        # handles; the publisher routes each event to a per-key partition stream
        # so two different events sharing that key are never processed
        # concurrently. Validated at registration (field existence, one key per
        # category, broker capability). ``None`` disables partitioning.
        ("sequential_by", None),
        # Subscription configuration options
        ("subscription_type", None),  # SubscriptionType or its name; None = default
        ("subscription_profile", None),  # SubscriptionProfile or name; None = default
        ("subscription_config", {}),  # Dict of custom config overrides
        ("suppress_checks", ()),
    ]


_T = TypeVar("_T", bound=OptionsMixin)


def _in_domain(category: str | None, domain: Any) -> str | None:
    """Return ``category`` with the domain prefix, unless it is unset, ``$all``
    or already contains ``::``."""
    if category and category != "$all" and "::" not in category:
        return f"{domain.normalized_name}::{category}"
    return category


def event_handler_factory(element_cls: type[_T], domain: Any, **opts: Any) -> type[_T]:
    element_cls = _derive_element_class(element_cls, BaseEventHandler, **opts)

    if not (element_cls.meta_.part_of or element_cls.meta_.stream_category):
        raise IncorrectUsageError(
            f"Event Handler `{element_cls.__name__}` needs to be associated with an aggregate or a stream"
        )

    _check_part_of_kind(element_cls)

    # A category without ``::`` names a stream inside this domain. A category
    # derived from a registered aggregate already carries the prefix.
    meta = element_cls.meta_
    meta.stream_category = _in_domain(meta.stream_category, domain)
    meta.source_stream = _in_domain(meta.source_stream, domain)

    return element_cls
