"""The query handler base class and the factory that registers a query handler."""

from typing import TYPE_CHECKING, Any, ClassVar, Self, TypeVar

from typing_extensions import override

from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.utils import DomainObjects, _check_part_of_kind, _derive_element_class
from protean.utils.container import Element, OptionsMixin
from protean.utils.mixins import HandlerMixin

if TYPE_CHECKING:
    from protean.domain import Domain


class BaseQueryHandler(Element, HandlerMixin, OptionsMixin):
    """Base class for query handlers, which process queries for one projection and return the result.

    A query handler runs synchronously, with no stream category, no
    subscription configuration and no ``UnitOfWork``. Callers run a query with
    ``domain.dispatch()``.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other query handlers. A class statement does not register it in a domain. |
    | ``part_of`` | ``type`` or ``str`` | Required | The projection whose queries this handler answers, as the class or its name. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this handler. |

    Example::

        @domain.query_handler(part_of=OrderSummary)
        class OrderSummaryQueryHandler(BaseQueryHandler):
            @read(GetOrdersByCustomer)
            def get_by_customer(self, query):
                view = current_domain.view_for(OrderSummary)
                return view.query.filter(
                    customer_id=query.customer_id
                ).all()

        result = domain.dispatch(GetOrdersByCustomer(customer_id="123"))
    """

    element_type = DomainObjects.QUERY_HANDLER

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            part_of: type | str | None = None,
            suppress_checks: tuple[str, ...] = (),
            deprecated: "str | dict[str, str] | None" = None,
        ) -> None: ...

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("part_of", None),
        ("suppress_checks", ()),
    ]

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is BaseQueryHandler:
            raise NotSupportedError("BaseQueryHandler cannot be instantiated")
        return super().__new__(cls)


_T = TypeVar("_T", bound=BaseQueryHandler)


def query_handler_factory(element_cls: type[_T], domain: Any, **opts: Any) -> type[_T]:
    """Build a query handler class from ``element_cls`` and the decorator options."""
    element_cls = _derive_element_class(element_cls, BaseQueryHandler, **opts)

    if not element_cls.meta_.part_of:
        raise IncorrectUsageError(
            f"Query Handler `{element_cls.__name__}` needs to be associated with a Projection"
        )

    _check_part_of_kind(element_cls)

    return element_cls
