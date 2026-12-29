---
name: application-service
description: Define a Protean application service, a stateless orchestration layer that coordinates use cases between external callers (API controllers, CLI handlers, background jobs) and the domain model. Application services load aggregates, invoke domain methods, and persist results without containing business logic. They are always associated with one aggregate via part_of and use the @use_case decorator for automatic UnitOfWork wrapping. Unlike command handlers, application services are invoked directly (not via domain.process()) and return values synchronously. Use when you need to define a use case, orchestrate a domain operation, create an application service, implement a use-case method, add an entry point for domain operations, wire an API to domain logic in pure DDD (non-CQRS), or when the user asks to "create an application service", "add a use case", "implement an application service", "orchestrate domain operations". Application services are the DDD approach; for CQRS use command handlers instead.
license: Apache-2.0
compatibility: Requires Python 3.12+, protean framework
metadata:
  author: proteanhq
  version: "0.1"
  category: element
---

# Application Service

## Basic structure

```python
from protean import Aggregate, ApplicationService, Domain, current_domain, use_case
from protean.fields import field

domain = Domain()

class User(Aggregate):
    email: str = field(max_length=254)
    name: str | None = field(max_length=100, default=None)
    status: str = field(max_length=20, default="INACTIVE")

    def activate(self):
        self.status = "ACTIVE"

class UserServices(ApplicationService, part_of=User):
    @use_case
    def register_user(self, email: str, name: str) -> str:
        user = User(email=email, name=name)
        current_domain.repository_for(User).add(user)
        return user.id

    @use_case
    def activate_user(self, user_id: str) -> None:
        user = current_domain.repository_for(User).get(user_id)
        user.activate()
        current_domain.repository_for(User).add(user)
```

## Error handling

Exceptions propagate directly to the caller. The UnitOfWork auto-rolls back. The caller, here an API handler, maps them to responses:

```python
from protean.exceptions import ValidationError

domain.init()

def register_user_endpoint(email: str, name: str):
    with domain.domain_context():
        try:
            user_id = UserServices().register_user(email=email, name=name)
        except ValidationError as exc:
            return 400, exc.messages
    # Other exceptions reach the web framework, which returns a 500
    return 201, {"id": user_id}

status, body = register_user_endpoint(email="john@example.com", name="John")
assert status == 201

status, body = register_user_endpoint(email=None, name="John")
assert status == 400
```

## Key rules

1. **part_of is required**: Every application service must be associated with exactly one aggregate: `class MyService(ApplicationService, part_of=User)`. A string reference (`part_of="User"`) also works and resolves at `init`
2. **Use @use_case decorator**: Mark each use case method with `@use_case` to get automatic UnitOfWork wrapping. Import from `protean`: `from protean import use_case`
3. **Implicit UnitOfWork**: Each `@use_case` method runs within a UnitOfWork automatically. On a provider with transactions (the SQL databases), a Unit of Work is one real database transaction: on success, changes are committed; on exception, everything is rolled back. On the in-memory provider, a rollback discards the changes the Unit of Work has not committed. On Elasticsearch, commit and rollback are not atomic, and a rollback does not undo writes already sent. The events an aggregate raises inside a use case are committed with the aggregate's changes, in the same Unit of Work
4. **Direct invocation inside a domain context**: Instantiate and call directly, after `domain.init()` and inside `with domain.domain_context():`. A use case called with no active domain context raises `ConfigurationError`. NOT dispatched via `domain.process()`
5. **Synchronous return values**: Application services always execute synchronously and return values to the caller immediately
6. **Thin orchestration only**: Load aggregate, call domain method, persist result. No business logic in the service; push decisions into aggregates or domain services
7. **Persist one aggregate**: A use case method should persist only one aggregate, and that includes two instances of the same type. The Unit of Work does not enforce this: it can hold changes to several aggregates. It is a design rule. Change other aggregates through events (see "Persisting multiple aggregates" below)
8. **Use case naming**: Name methods after business operations: `register_user`, `place_order`, `cancel_subscription`
9. **No handle_error hook**: Unlike command/event handlers, exceptions propagate directly to the caller. The UnitOfWork rolls back, then the exception re-raises
10. **No retry**: `@use_case` runs the method once. A version conflict (`ExpectedVersionError`) reaches the caller like any other exception. Command and event handlers retry it; use cases do not

## Quick example: Multiple use cases

```python
domain = Domain(name="MultipleUseCases")

class Account(Aggregate):
    email: str = field(max_length=254)
    status: str = field(max_length=20, default="INACTIVE")

    def activate(self):
        self.status = "ACTIVE"

    def deactivate(self):
        self.status = "INACTIVE"

class AccountServices(ApplicationService, part_of=Account):
    @use_case
    def create_account(self, email: str) -> str:
        account = Account(email=email)
        current_domain.repository_for(Account).add(account)
        return account.id

    @use_case
    def activate_account(self, account_id: str) -> None:
        account = current_domain.repository_for(Account).get(account_id)
        account.activate()
        current_domain.repository_for(Account).add(account)

    @use_case
    def deactivate_account(self, account_id: str) -> None:
        account = current_domain.repository_for(Account).get(account_id)
        account.deactivate()
        current_domain.repository_for(Account).add(account)
```

## Invocation pattern

```python
domain.init()

# Direct instantiation and call (NOT domain.process())
with domain.domain_context():
    svc = AccountServices()
    account_id = svc.create_account(email="user@example.com")
    svc.activate_account(account_id=account_id)
```

In tests, the `test_domain` fixture activates a domain context for you.

## The @use_case decorator

Besides the Unit of Work and the domain context check (Key rules 2 to 4), `@use_case` logs each call at INFO level.

Only `@use_case`-decorated methods get UoW treatment. Regular helper methods do not:

```python
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain(name="UseCaseDecorator")

class Order(Aggregate):
    items: list[str] = field(default_factory=list)

    @classmethod
    def place(cls, items: list) -> "Order":
        if not items:
            raise ValidationError({"items": ["Order must have items"]})
        return cls(items=items)

class OrderServices(ApplicationService, part_of=Order):
    @use_case
    def place_order(self, items: list) -> str:
        # Runs inside UnitOfWork
        order = Order.place(items=self._clean_items(items))
        current_domain.repository_for(Order).add(order)
        return order.id

    def _clean_items(self, items: list) -> list:
        # Regular helper - NO UnitOfWork wrapping
        return [item.strip() for item in items if item.strip()]
```

## Application services vs. command handlers

| Aspect | Application Service | Command Handler |
|--------|-------------------|-----------------|
| Invocation | Direct: `svc.method()` | Via dispatch: `domain.process(cmd)` |
| Return values | Always synchronous | Depends on sync/async mode |
| Error handling | Exceptions propagate to caller | `handle_error` hook available |
| Version conflict | Raised to the caller, no retry | Retried by default |
| Architecture | Pure DDD | CQRS |
| Input | Plain Python arguments | Command DTO |

When evolving to CQRS, application services are replaced by commands + command handlers.

## Common mistakes

### Putting business logic in the service

```python
# fragment
@use_case
def place_order(self, items: list) -> str:
    if len(items) == 0:
        raise ValidationError({"items": ["Order must have items"]})  # Wrong!
    total = sum(i.price * i.quantity for i in items)  # Wrong!
    order = Order(items=items, total=total)
    ...
```

Instead: Push business logic into the aggregate, as `Order.place()` does in the `@use_case` example above.

### Using domain.process() instead of direct invocation

```python
# fragment
# Wrong! Application services are not dispatched via domain.process()
domain.process(some_service_call)
```

Instead: Instantiate and call directly, inside a domain context, as the Invocation pattern shows.

### Wrapping in UnitOfWork manually

```python
# fragment
@use_case
def register_user(self, email, name):
    with UnitOfWork():  # Unnecessary! Already implicit via @use_case
        user = User(email=email, name=name)
        ...
```

The inner Unit of Work joins the one `@use_case` opened, so it adds nothing. Instead: Let `@use_case` handle the UnitOfWork

```python
# fragment
@use_case
def register_user(self, email, name):
    user = User(email=email, name=name)
    current_domain.repository_for(User).add(user)
    return user.id
```

### Persisting multiple aggregates

```python
# fragment
@use_case
def transfer_funds(self, from_id, to_id, amount):
    from_acct = current_domain.repository_for(Account).get(from_id)
    to_acct = current_domain.repository_for(Account).get(to_id)
    from_acct.debit(amount)
    to_acct.credit(amount)
    current_domain.repository_for(Account).add(from_acct)
    current_domain.repository_for(Account).add(to_acct)  # Wrong!
```

This code runs, and the Unit of Work commits both accounts in one transaction. One aggregate per transaction is a design rule you follow yourself, so this code breaks it. Two instances of the same aggregate type count as two aggregates.

Instead: Change one account in the use case. The account raises an event (for example `FundsDebited`). An event handler in Account's cluster reacts to it and issues a command (for example `CreditFunds`). That command's handler credits the other account, and skips a transfer it has already applied, because events can be delivered more than once. The `event-handler` skill's cross-aggregate reference shows this pattern in full.

## Detailed references

### Core concepts
- [The @use_case Decorator](references/use-case-decorator.md): How UnitOfWork wrapping and logging work
- [Unit of Work](references/unit-of-work.md): Transaction semantics in application services
- [Return Values](references/return-values.md): Patterns for returning data from use cases
- [Error Handling](references/error-handling.md): Exception propagation and UoW rollback
- [Anti-patterns](references/anti-patterns.md): Common mistakes and how to avoid them

### Complete examples
- [Simple Service](assets/application_service_simple/domain.py): Basic service with one use case
- [Multiple Use Cases](assets/application_service_multiple_use_cases/domain.py): Service with multiple @use_case methods
- [With Events](assets/application_service_with_events/domain.py): Aggregate raises events during service operations
- [Return Values](assets/application_service_return_values/domain.py): Patterns for synchronous return values
- [Error Handling](assets/application_service_error_handling/domain.py): Exception propagation and rollback

### Related skills
- `aggregate`: Application services orchestrate aggregates
- `command-handler`: CQRS alternative; replaces application services when evolving to CQRS
- `event`: Aggregates may raise events during application service operations
- `repository`: Application services use repositories to load/persist aggregates
- `domain-service`: Cross-aggregate logic invoked from application services

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports
