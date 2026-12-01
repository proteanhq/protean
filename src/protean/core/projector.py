"""The projector base class, the factory that registers a projector, and ``on``."""

from typing import Any, ClassVar, Self, TypeVar

from typing_extensions import override

from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.utils import DomainObjects, _derive_element_class
from protean.utils.container import DerivedDefault, Element, OptionsMixin
from protean.utils.mixins import HandlerMixin, handle


class BaseProjector(Element, HandlerMixin, OptionsMixin):
    """Base class for projectors, which keep a projection up to date from domain events.

    A projector names its projection with ``projector_for`` and can listen to
    events from several aggregates. The ``@handle`` decorator, or its alias
    ``@on``, maps an event type to a handler method. A handler method receives
    the event as its only argument and creates, updates or deletes the
    projection record. See the Projectors guide for a walk-through.

    **Meta Options**

    | Option | Type | Description |
    |--------|------|-------------|
    | ``projector_for`` | ``type`` | The projection class this projector maintains. Required. |
    | ``aggregates`` | ``list`` | Aggregate classes whose events this projector listens to. |
    | ``stream_categories`` | ``list`` | Explicit stream categories to subscribe to. Overrides ``aggregates``. A value without ``::`` gets the domain prefix. ``$all`` stays as written. |
    | ``retries`` | ``int`` | Max retry attempts on transient exceptions. Overrides ``server.transient_retry``. ``None`` defers to it. |
    | ``backoff`` | ``str`` | Retry delay strategy: ``"exponential"``, ``"linear"``, or ``"fixed"``. |
    | ``retry_exceptions`` | ``list`` | Exception types (classes or dotted paths) treated as transient for retry. |
    | ``sequential_by`` | ``str`` | A direct attribute on every handled event. Protean partitions each handled stream category by it, for per-key sequential processing (ADR-0028). ``None`` turns partitioning off. |
    | ``subscription_type`` | ``str`` | ``"stream"`` or ``"event_store"``. ``None`` uses the domain default. |
    | ``subscription_profile`` | ``str`` | Named subscription profile, such as ``"projection"``. |
    | ``subscription_config`` | ``dict`` | Custom subscription settings that override the profile. |
    | ``idempotent`` | ``bool`` | Each handler method records a ``(message_id, handler)`` marker in the same unit of work as its writes, so a redelivered event is applied once on a transactional database (ADR-0017). |
    | ``suppress_checks`` | ``tuple`` | Diagnostic codes ``protean check`` should not report for this projector. |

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

    _default_options: ClassVar[list[tuple[str, Any]]] = [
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

    # A category without ``::`` names a stream inside this domain, as on an
    # event handler. A category taken from a registered aggregate already
    # carries the prefix.
    element_cls.meta_.stream_categories = [
        category
        if category == "$all" or "::" in category
        else f"{domain.normalized_name}::{category}"
        for category in element_cls.meta_.stream_categories
    ]

    return element_cls


on = handle
