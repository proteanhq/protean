"""The projector base class, the factory that registers a projector, and ``on``."""

from typing import TYPE_CHECKING, Any, ClassVar, Self, TypeVar, cast

from typing_extensions import override

from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.utils import DomainObjects, _derive_element_class
from protean.utils.container import DerivedDefault, Element, OptionsMixin
from protean.utils.mixins import HandlerMixin, handle

if TYPE_CHECKING:
    from collections.abc import Iterable

    from protean.domain import Domain
    from protean.server.subscription.profiles import (
        SubscriptionProfile,
        SubscriptionType,
    )


class BaseProjector(Element, HandlerMixin, OptionsMixin):
    """Base class for projectors, which keep a projection up to date from domain events.

    A projector names its projection with ``projector_for`` and can listen to
    events from several aggregates. The ``@handle`` decorator, or its alias
    ``@on``, maps an event type to a handler method. A handler method receives
    the event as its only argument and creates, updates or deletes the
    projection record. See the Projectors guide for a walk-through.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other projectors. A class statement does not register it in a domain. |
    | ``projector_for`` | ``type`` or ``str`` | Required | The projection this projector maintains, as the class or its name. |
    | ``aggregates`` | ``list`` | ``[]`` | Aggregate classes whose events the projector handles. Protean derives ``stream_categories`` from them. |
    | ``stream_categories`` | ``list`` | From ``aggregates`` | Stream categories to subscribe to. A value given here replaces the ones derived from ``aggregates``. A value without ``::`` gets the domain prefix, and ``$all`` stays as written. The projector needs ``aggregates`` or ``stream_categories``. |
    | ``retries`` | ``int`` | ``None`` | Maximum retry attempts on a transient exception. Overrides the domain-level ``server.transient_retry`` config. ``None`` uses that config. |
    | ``backoff`` | ``str`` | ``None`` | Delay strategy between retries: ``"exponential"``, ``"linear"`` or ``"fixed"``. ``None`` uses the ``server.transient_retry`` config. |
    | ``retry_exceptions`` | ``type``, ``str`` or an iterable of them | ``None`` | Exception classes or dotted paths treated as transient. They replace the configured set. ``None`` uses the ``server.transient_retry`` config. |
    | ``sequential_by`` | ``str`` | ``None`` | Name of a direct attribute on every handled event. Protean partitions each handled stream category by its value. Events with the same value in one category and priority lane are then processed one at a time, in order. Events from different categories can run at the same time. Partitioning applies only to a stream subscription on a broker that can partition streams. ``None`` declares no key. A stream subscription on a category that another handler partitions still consumes it partition by partition. |
    | ``subscription_type`` | ``SubscriptionType`` or ``str`` | ``None`` | The subscription type (STREAM or EVENT_STORE), as the enum member or its name. ``None`` uses ``server.default_subscription_type``. |
    | ``subscription_profile`` | ``SubscriptionProfile`` or ``str`` | ``None`` | A built-in profile (PRODUCTION, FAST, BATCH, DEBUG, PROJECTION) as the enum member or its name, or a custom profile name from ``[server.profiles]``. |
    | ``subscription_config`` | ``dict`` | ``{}`` | Custom configuration overrides that take precedence over profile defaults. |
    | ``idempotent`` | ``bool`` | ``False`` | Each handler method records a ``(message_id, handler)`` marker in the same unit of work as its writes. A redelivered event is then applied once on a transactional database. It has no effect on a cache-backed projection. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this projector. |

    Example::

        @domain.projector(projector_for=OrderSummary, aggregates=[Order])
        class OrderSummaryProjector(BaseProjector):

            @on(OrderPlaced)
            def on_order_placed(self, event):
                repo = current_domain.repository_for(OrderSummary)
                repo.add(OrderSummary(
                    order_id=event.order_id,
                    status="placed",
                ))

            @on(OrderShipped)
            def on_order_shipped(self, event):
                repo = current_domain.repository_for(OrderSummary)
                summary = repo.get(event.order_id)
                summary.status = "shipped"
                repo.add(summary)
    """

    element_type = DomainObjects.PROJECTOR

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            projector_for: type | str | None = None,
            aggregates: list[type] | None = None,
            stream_categories: list[str] | None = None,
            retries: int | None = None,
            backoff: str | None = None,
            retry_exceptions: "type | str | Iterable[type | str] | None" = None,
            sequential_by: str | None = None,
            subscription_type: "SubscriptionType | str | None" = None,
            subscription_profile: "SubscriptionProfile | str | None" = None,
            subscription_config: dict[str, Any] | None = None,
            idempotent: bool = False,
            suppress_checks: tuple[str, ...] = (),
            deprecated: "str | dict[str, str] | None" = None,
        ) -> None: ...

    # The factory sets this when ``stream_categories`` comes from
    # ``aggregates``, and ``Domain.init()`` then reads the categories again from
    # the aggregates.
    _stream_categories_from_aggregates: ClassVar[bool] = False

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("projector_for", None),
        ("aggregates", []),
        (
            "stream_categories",
            DerivedDefault(
                lambda cls: [
                    aggregate.meta_.stream_category
                    for aggregate in getattr(cls.meta_, "aggregates", [])
                ]
            ),
        ),
        ("retries", None),
        ("backoff", None),
        ("retry_exceptions", None),
        ("sequential_by", None),
        ("subscription_type", None),
        ("subscription_profile", None),
        ("subscription_config", {}),
        ("idempotent", False),
        ("suppress_checks", ()),
    ]

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is BaseProjector:
            raise NotSupportedError("BaseProjector cannot be instantiated")
        return super().__new__(cls)


_T = TypeVar("_T", bound=OptionsMixin)


def projector_factory(element_cls: type[_T], domain: Any, **opts: Any) -> type[_T]:
    """Build a projector class from ``element_cls`` and the decorator options.

    A stream category without ``::`` gets the domain's prefix.
    """
    element_cls = _derive_element_class(element_cls, BaseProjector, **opts)

    if not element_cls.meta_.projector_for:
        raise IncorrectUsageError(
            f"Projector `{element_cls.__name__}` needs to be associated with a Projection"
        )

    if not (element_cls.meta_.aggregates or element_cls.meta_.stream_categories):
        raise IncorrectUsageError(
            f"Projector `{element_cls.__name__}` needs to be associated with at least one Aggregate or Stream Category"
        )

    cast("type[BaseProjector]", element_cls)._stream_categories_from_aggregates = (
        "stream_categories" not in opts
    )

    # A category without ``::`` names a stream inside this domain, as on an
    # event handler. A category read from a registered aggregate already
    # carries the prefix.
    element_cls.meta_.stream_categories = [
        category
        if category == "$all" or "::" in category
        else f"{domain.normalized_name}::{category}"
        for category in element_cls.meta_.stream_categories
    ]

    return element_cls


on = handle
