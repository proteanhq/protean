# Services

Application services orchestrate use cases for external callers. Domain services encapsulate business rules that span multiple aggregates.

**Guides:** [Application Services](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md) · [Domain Services](https://docs.proteanhq.com/dev/guides/domain-behavior/domain-services/index.md)

______________________________________________________________________

## ApplicationService

Bases: `Element`, `OptionsMixin`

Base class for application services, which run one aggregate's use cases.

API endpoints, CLI commands and background jobs call a use-case method directly and get its return value. A use-case method loads aggregates, calls their methods and saves the results. Business logic stays in the domain model. Mark each use-case method with `@use_case` to run it inside a `UnitOfWork`.

**Meta Options**

| Option            | Type             | Default  | Description                                                                                                          |
| ----------------- | ---------------- | -------- | -------------------------------------------------------------------------------------------------------------------- |
| `abstract`        | `bool`           | `False`  | When `True`, the class is a base for other application services. A class statement does not register it in a domain. |
| `part_of`         | `type` or `str`  | Required | The aggregate whose use cases this service runs, as the class or its name.                                           |
| `suppress_checks` | `tuple` of `str` | `()`     | Diagnostic codes that `protean check` does not report for this service.                                              |

Example::

```
@domain.application_service(part_of=Order)
class OrderService(BaseApplicationService):

    @use_case
    def place_order(self, order_data: dict) -> Order:
        order = Order(**order_data)
        repo = domain.repository_for(Order)
        repo.add(order)
        return order
```

## use_case

```
use_case(func: Callable[..., Any]) -> Callable[..., Any]
```

Run the decorated application service method inside a `UnitOfWork`.

Source code in `src/protean/core/application_service.py`

```
def use_case(func: Callable[..., Any]) -> Callable[..., Any]:
    """Run the decorated application service method inside a ``UnitOfWork``."""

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
```

______________________________________________________________________

## DomainService

```
DomainService(*aggregates: BaseAggregate | list[BaseAggregate])
```

Bases: `Element`, `OptionsMixin`

Base class for domain services, which hold business logic spanning aggregates.

Domain services are stateless. A service instance takes the aggregate instances it operates on. The `part_of` option must name two or more aggregates. When the service class has methods decorated with `@invariant.pre` or `@invariant.post`, Protean wraps its public methods and `__call__` with the pre and post invariant checks.

**Meta Options**

| Option            | Type             | Default  | Description                                                                                                     |
| ----------------- | ---------------- | -------- | --------------------------------------------------------------------------------------------------------------- |
| `abstract`        | `bool`           | `False`  | When `True`, the class is a base for other domain services. A class statement does not register it in a domain. |
| `part_of`         | `list`           | Required | The two or more aggregate classes this service operates on.                                                     |
| `suppress_checks` | `tuple` of `str` | `()`     | Diagnostic codes that `protean check` does not report for this service.                                         |

| PARAMETER     | DESCRIPTION                                                     |
| ------------- | --------------------------------------------------------------- |
| `*aggregates` | One or more aggregates to operate on. **TYPE:** \`BaseAggregate |

Example::

```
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
```

Source code in `src/protean/core/domain_service.py`

```
def __init__(self, *aggregates: BaseAggregate | list[BaseAggregate]):
    self._aggregates = aggregates
```
