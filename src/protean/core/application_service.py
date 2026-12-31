"""The application service base class, its factory and the ``use_case`` decorator."""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, ClassVar, Self, override

from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.utils import DomainObjects, _check_part_of_kind, _derive_element_class
from protean.utils.class_form import check_held
from protean.utils.container import Element, OptionsMixin

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)


class ApplicationService(Element, OptionsMixin):
    """Base class for application services, which run one aggregate's use cases.

    API endpoints, CLI commands and background jobs call a use-case method
    directly and get its return value. A use-case method loads aggregates,
    calls their methods and saves the results. Business logic stays in the
    domain model. Mark each use-case method with ``@use_case`` to run it
    inside a ``UnitOfWork``.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other application services. A class statement does not register it in a domain. |
    | ``part_of`` | ``type`` or ``str`` | Required | The aggregate whose use cases this service runs, as the class or its name. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this service. |

    Example::

        class OrderService(ApplicationService, part_of=Order):

            @use_case
            def place_order(self, order_data: dict) -> Order:
                order = Order(**order_data)
                repo = domain.repository_for(Order)
                repo.add(order)
                return order
    """

    element_type = DomainObjects.APPLICATION_SERVICE

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: Domain | None = None,
            abstract: bool = False,
            part_of: type | str | None = None,
            suppress_checks: tuple[str, ...] = (),
            deprecated: str | dict[str, str] | None = None,
        ) -> None: ...

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is ApplicationService:
            raise NotSupportedError("ApplicationService cannot be instantiated")
        if not cls.meta_.abstract:
            check_held(cls)
        # `object.__new__` takes only the class. Forwarding the caller's
        # arguments raises `TypeError: object.__new__() takes exactly one
        # argument` for any application service that defines `__init__`, and
        # that message names neither the class nor `__init__`.
        return object.__new__(cls)

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("part_of", None),
        ("suppress_checks", ()),
    ]


def application_service_factory[T: ApplicationService](
    element_cls: type[T], domain: Any, **opts: Any
) -> type[T]:
    """Build an application service class from ``element_cls`` and its options."""
    element_cls = _derive_element_class(element_cls, ApplicationService, **opts)

    if not element_cls.meta_.part_of:
        raise IncorrectUsageError(
            f"Application Service `{element_cls.__name__}` needs to be associated with an aggregate"
        )

    _check_part_of_kind(element_cls)

    return element_cls


def use_case(func: Callable[..., Any]) -> Callable[..., Any]:
    """Run the decorated application service method inside a ``UnitOfWork``.

    The ``UnitOfWork`` commits when the method returns, and the caller gets the
    method's return value. When the method raises, the ``UnitOfWork`` rolls back
    and the exception reaches the caller. Inside an active ``UnitOfWork`` of the
    same domain, the method joins it, and the outermost one commits.

    Decorate a regular method. The body of an ``async def`` or a generator
    method runs after the ``UnitOfWork`` has committed, outside it.

    Each call logs ``Executing use case: <method name>`` at the INFO level.

    Raises:
        ConfigurationError: If no domain context is active.
        ExpectedVersionError: If the commit finds a version conflict.
        TransactionError: If a ``UnitOfWork`` of another domain is active, or
            the commit fails on another database error or in a synchronous
            event handler.
    """

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        logger.info(f"Executing use case: {func.__name__}")

        # Without an active domain context, the Unit of Work raises
        # `AttributeError: 'NoneType' object has no attribute 'databases'`, and
        # that message names neither the use case nor the missing context.
        # The import is local because `protean.domain.context` imports this
        # module through the element registry.
        from protean.domain.context import has_domain_context  # noqa: PLC0415

        if not has_domain_context():
            raise ConfigurationError(
                f"Use case `{func.__qualname__}` needs an active domain "
                "context, because it runs inside a Unit of Work. Wrap the call "
                "in `with domain.domain_context():`, or use the `test_domain` "
                "fixture, which activates one for you."
            )

        with UnitOfWork():
            return func(*args, **kwargs)

    setattr(wrapper, "_use_case", True)
    return wrapper
