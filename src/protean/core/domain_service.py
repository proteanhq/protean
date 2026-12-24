"""The domain service base class and the factory that registers a domain service."""

import inspect
import logging
from collections import defaultdict
from collections.abc import Callable
from functools import wraps
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast, override

from protean.core.aggregate import BaseAggregate
from protean.core.entity import _invariant_code
from protean.exceptions import IncorrectUsageError, NotSupportedError, ValidationError
from protean.utils import (
    DomainObjects,
    _derive_element_class,
    _register_invariants,
)
from protean.utils.class_form import ADDED_BY_DOMAIN, MixinDeclaration, check_held
from protean.utils.container import Element, OptionsMixin

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)


class BaseDomainService(Element, OptionsMixin):
    """Base class for domain services, which hold business logic spanning aggregates.

    Domain services are stateless. A service instance takes the aggregate
    instances it operates on. The ``part_of`` option must name two or more
    aggregates. When the service class has methods decorated with
    ``@invariant.pre`` or ``@invariant.post``, Protean wraps its public methods
    and ``__call__`` with the pre and post invariant checks.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``abstract`` | ``bool`` | ``False`` | When ``True``, the class is a base for other domain services. A class statement does not register it in a domain. |
    | ``part_of`` | ``list`` | Required | The two or more aggregate classes this service operates on. |
    | ``suppress_checks`` | ``tuple`` of ``str`` | ``()`` | Diagnostic codes that ``protean check`` does not report for this service. |

    Args:
        *aggregates: One or more aggregates to operate on.

    Example::

        @domain.domain_service(part_of=[Order, Inventory])
        class PlaceOrderService(BaseDomainService):

            @invariant.post
            def order_should_have_items(self):
                if not self._aggregates[0].items:
                    raise ValidationError({"items": ["Order must have items"]})

            def __call__(self):
                order, inventory = self._aggregates
                inventory.reserve(order.items)
                order.confirm()
    """

    element_type = DomainObjects.DOMAIN_SERVICE

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            part_of: "list[type | str] | None" = None,
            suppress_checks: tuple[str, ...] = (),
            deprecated: "str | dict[str, str] | None" = None,
        ) -> None: ...
    else:

        @override
        def __init_subclass__(cls, **kwargs: Any) -> None:
            cls._init_domain_service_subclass()
            super().__init_subclass__(**kwargs)

    @classmethod
    def _init_domain_service_subclass(cls) -> None:
        # Set before ``super()``, where a class statement registers the class.
        cls._invariants = defaultdict(dict)

    if TYPE_CHECKING:
        # Declared for static checkers only. ``__init_subclass__`` assigns each
        # subclass its own dict via
        # ``setattr(cls, "_invariants", defaultdict(dict))``. The dict maps an
        # invariant stage ("pre" or "post") to the methods by name.
        _invariants: ClassVar[defaultdict[str, dict[str, Callable[..., Any]]]]

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is BaseDomainService:
            raise NotSupportedError("BaseDomainService cannot be instantiated")
        if not cls.meta_.abstract:
            check_held(cls)
        return super().__new__(cls)

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("part_of", None),
        ("suppress_checks", ()),
    ]

    def __init__(self, *aggregates: BaseAggregate | list[BaseAggregate]):
        self._aggregates = aggregates


def _run_invariants(
    service: "BaseDomainService",
    stage: str,
    errors: dict[str, list[str]],
    codes: list[str],
) -> None:
    """Run the service's ``stage`` invariants and collect their failures.

    Each failing invariant adds its code to ``codes`` and its messages to
    ``errors``, keyed by field name.
    """
    for invariant_method in service._invariants[stage].values():
        try:
            invariant_method(service)
        except ValidationError as err:
            codes.append(_invariant_code(invariant_method, stage))
            err_messages = cast("dict[str, list[str]]", err.messages)
            for field_name in err_messages:
                if field_name not in errors:
                    errors[field_name] = []
                errors[field_name].extend(err_messages[field_name])


def _make_invariant_wrapper(
    original_method: Callable[..., Any],
) -> Callable[..., Any]:
    """Wrap one domain service method with its pre and post invariant checks.

    Each wrapper gets its own ``original_method`` through the function
    parameter. A closure defined inside the loop of
    ``wrap_methods_with_invariant_calls`` would bind the loop variable, and
    every wrapper would call the last method.
    """

    @wraps(original_method)
    def wrapped_call(self: "BaseDomainService", *args: Any, **kwargs: Any) -> Any:
        errors: dict[str, list[str]] = {}
        codes: list[str] = []

        _run_invariants(self, "pre", errors, codes)
        if errors:
            raise ValidationError(errors, codes=codes, location=type(self).__qualname__)

        result = original_method(self, *args, **kwargs)

        _run_invariants(self, "post", errors, codes)
        if errors:
            raise ValidationError(errors, codes=codes, location=type(self).__qualname__)

        return result

    setattr(wrapped_call, ADDED_BY_DOMAIN, True)
    return wrapped_call


def wrap_methods_with_invariant_calls[T](cls: type[T]) -> type[T]:
    """Wrap each public method of ``cls``, and ``__call__``, with invariant checks.

    The wrapper runs the pre invariants before the original method and the
    post invariants after it. When any invariant raises a ``ValidationError``,
    the wrapped method raises one ``ValidationError`` with the collected error
    messages.
    """
    for method_name, method in inspect.getmembers(cls, predicate=inspect.isroutine):
        # ``inspect.isroutine`` accepts a ``field()`` on a plain mixin.
        if isinstance(method, MixinDeclaration):
            continue
        if (
            (
                not (method_name.startswith("__") and method_name.endswith("__"))
                and not method_name.startswith("_")
            )
            or method_name == "__call__"
        ) and not hasattr(method, "__wrapped__"):
            # A method with ``__wrapped__``, which ``@wraps`` sets, was wrapped
            # by an earlier factory call.
            setattr(cls, method_name, _make_invariant_wrapper(method))

    return cls


def domain_service_factory[T](
    element_cls: type[T], domain: Any, **opts: Any
) -> type[T]:
    """Build a domain service class from ``element_cls`` and the decorator options.

    The returned class records its ``@invariant`` methods and runs them around
    each public method and ``__call__``.
    """
    element_cls = _derive_element_class(element_cls, BaseDomainService, **opts)

    # The derived class is always a ``BaseDomainService`` subclass at runtime.
    # The cast lets mypy and pyright see ``meta_`` and ``_invariants``.
    service_cls = cast("type[BaseDomainService]", element_cls)

    if not service_cls.meta_.part_of or len(service_cls.meta_.part_of) < 2:
        raise IncorrectUsageError(
            f"Domain Service `{service_cls.__name__}` needs to be associated with two or more Aggregates"
        )

    _register_invariants(service_cls, service_cls._invariants)
    # A domain service runs its invariants in name order.
    for stage, methods in list(service_cls._invariants.items()):
        service_cls._invariants[stage] = dict(sorted(methods.items()))

    element_cls = wrap_methods_with_invariant_calls(element_cls)

    return element_cls
