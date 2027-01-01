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
class OrderService(ApplicationService, part_of=Order):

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

The `UnitOfWork` commits when the method returns, and the caller gets the method's return value. When the method raises, the `UnitOfWork` rolls back and the exception reaches the caller. Inside an active `UnitOfWork` of the same domain, the method joins it, and the outermost one commits.

Decorate a regular method. The body of an `async def` or a generator method runs after the `UnitOfWork` has committed, outside it.

Each call logs `Executing use case: <method name>` at the INFO level.

| RAISES                 | DESCRIPTION                                                                                                                   |
| ---------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `ConfigurationError`   | If no domain context is active.                                                                                               |
| `ExpectedVersionError` | If the commit finds a version conflict.                                                                                       |
| `TransactionError`     | If a UnitOfWork of another domain is active, or the commit fails on another database error or in a synchronous event handler. |

Source code in `src/protean/core/application_service.py`

```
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
```

______________________________________________________________________

## DomainService

```
DomainService(*aggregates: Aggregate | list[Aggregate])
```

Bases: `Element`, `OptionsMixin`

Base class for domain services, which hold business logic spanning aggregates.

Domain services are stateless. A service instance takes the aggregate instances it operates on. The `part_of` option must name two or more aggregates.

Protean wraps each public method and `__call__`. A call runs every `@invariant.pre` method, then the method itself, then every `@invariant.post` method. When a `pre` invariant fails, the call raises `ValidationError` before the method runs. A method whose name starts with `_`, other than `__call__`, runs no checks. A public method that calls another public method of the same instance runs the checks again around the inner call. An invariant must therefore call only the `_` methods of its own service.

Protean does not wrap a property, or a method under a decorator built with `functools.wraps`. Neither runs a check. On an `async def` or generator method, the `post` invariants run before the body does.

A class method or static method does not run the service's invariants. Call it on the class and pass an aggregate first, because Protean runs the first argument's own invariants around the call. A list as the first argument raises `AttributeError`. A call on an instance runs the service's invariants and passes the instance ahead of the call's own arguments. When the `pre` invariants pass and the signature does not accept the extra argument, the call raises `TypeError`.

**Meta Options**

| Option            | Type             | Default  | Description                                                                                                     |
| ----------------- | ---------------- | -------- | --------------------------------------------------------------------------------------------------------------- |
| `abstract`        | `bool`           | `False`  | When `True`, the class is a base for other domain services. A class statement does not register it in a domain. |
| `part_of`         | `list`           | Required | The two or more aggregate classes this service operates on.                                                     |
| `suppress_checks` | `tuple` of `str` | `()`     | Diagnostic codes that `protean check` does not report for this service.                                         |

| PARAMETER     | DESCRIPTION                                                 |
| ------------- | ----------------------------------------------------------- |
| `*aggregates` | One or more aggregates to operate on. **TYPE:** \`Aggregate |

Example::

```
class PlaceOrderService(DomainService, part_of=[Order, Inventory]):

    @invariant.pre
    def stock_should_cover_the_order(self):
        order, inventory = self._aggregates
        if inventory.quantity < order.quantity:
            raise ValidationError({"_service": ["Out of stock"]})

    def __call__(self):
        order, _ = self._aggregates
        order.confirm()
```

Source code in `src/protean/core/domain_service.py`

```
def __init__(self, *aggregates: Aggregate | list[Aggregate]):
    self._aggregates = aggregates
```
