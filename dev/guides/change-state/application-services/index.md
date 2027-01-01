# Application Services

DDD CQRS ES

Here is how to define an application service, call its use cases from your API layer, and test them. To learn what an application service is for, see [Application Services](https://docs.proteanhq.com/dev/concepts/building-blocks/application-services/index.md).

## Define the service

Subclass `ApplicationService`, and name its aggregate in `part_of`. The option is required and names one aggregate:

```
from protean import (
    Aggregate,
    ApplicationService,
    Domain,
    Event,
    current_domain,
    use_case,
)
from protean.fields import auto, field

auth = Domain(name="Auth")


type UserId = str


class User(Aggregate):
    user_id: UserId = auto(identifier=True)
    email: str | None = None
    name: str | None = None
    status: str = field(choices=["INACTIVE", "ACTIVE", "ARCHIVED"], default="INACTIVE")

    @classmethod
    def register(cls, email: str, name: str):
        user = cls(email=email, name=name)
        user.raise_(Registered(user_id=user.user_id, email=user.email, name=user.name))

        return user

    def activate(self):
        self.status = "ACTIVE"


class Registered(Event, part_of=User):
    user_id: UserId
    email: str | None = None
    name: str | None = None


class UserApplicationServices(ApplicationService, part_of=User):
    @use_case
    def register_user(self, email: str, name: str) -> UserId:
        user = User.register(email, name)
        current_domain.repository_for(User).add(user)

        return user.user_id

    @use_case
    def activate_user(self, user_id: UserId) -> None:
        user = current_domain.repository_for(User).get(user_id)
        user.activate()
        current_domain.repository_for(User).add(user)


auth.init()
```

The ApplicationService reference lists each class keyword.

## Mark each use case with `@use_case`

Import the decorator from `protean`:

```
from protean import Aggregate, ApplicationService, use_case
```

Write one method for each use case. Load the aggregate or create it, call its method, and save it with `add()`:

```
# fragment
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    items: list[str] = field(default_factory=list)

    @classmethod
    def create(cls, customer_id: str, items: list) -> "Order":
        return cls(customer_id=customer_id, items=items)


class OrderApplicationServices(ApplicationService, part_of=Order):
    @use_case
    def place_order(self, customer_id: str, items: list) -> OrderId:
        # Everything inside here runs within a UnitOfWork
        order = Order.create(customer_id=customer_id, items=items)
        current_domain.repository_for(Order).add(order)
        return order.order_id
```

Protean runs the method in a [Unit of Work](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md). Change one aggregate in each use case, because the Unit of Work commits every aggregate that `add()` saved in it. [One transaction, one aggregate](https://docs.proteanhq.com/dev/concepts/foundations/changing-state/#one-transaction-one-aggregate) names the warning that the commit logs otherwise.

Leave the decorator off a helper method. A helper that a use case calls runs in the Unit of Work of that use case. A helper that you call directly opens no Unit of Work.

The use_case reference lists what the decorator does on each call.

## Call a use case

Create the service, and call the method:

```
def register_and_activate():
    user_service = UserApplicationServices()
    user_id = user_service.register_user(email="john@example.com", name="John Doe")
    user_service.activate_user(user_id=user_id)
    return user_id
```

Initialize the domain first, as the last line of the first example does. Make the call inside a domain context, such as `with auth.domain_context():`. Without an active context, the call raises `ConfigurationError`.

## Return a value to the caller

Return the value from the method. The caller gets it when the call ends:

```
# fragment
class UserApplicationServices(ApplicationService, part_of=User):
    @use_case
    def register_user(self, email: str, name: str) -> UserId:
        user = User.register(email, name)
        current_domain.repository_for(User).add(user)
        return user.user_id  # Return the new entity's identifier

    @use_case
    def activate_user(self, user_id: UserId) -> None:
        user = current_domain.repository_for(User).get(user_id)
        user.activate()
        current_domain.repository_for(User).add(user)
        # No return value needed for mutative operations

    @use_case
    def get_user(self, user_id: UserId) -> User:
        return current_domain.repository_for(User).get(user_id)
```

## Handle errors in the API layer

Let an exception leave the use case. The Unit of Work rolls back, and the same exception reaches the caller. Catch it in the API layer, and turn it into a response:

```
# fragment
from protean.exceptions import ValidationError


class UserApplicationServices(ApplicationService, part_of=User):
    @use_case
    def register_user(self, email: str, name: str) -> UserId:
        user = User.register(email, name)
        current_domain.repository_for(User).add(user)
        return user.user_id


# In the API layer
def register_john():
    try:
        user_service = UserApplicationServices()
        user_id = user_service.register_user(email="john@example.com", name="John Doe")
        return 201, user_id
    except ValidationError as exc:
        # The input broke a rule, such as a taken email
        return 400, exc.messages
    except Exception:
        # Anything else is unexpected
        return 500, "Internal server error"
```

Raise the errors of a business rule in the aggregate, and log a failed operation in the API layer. An application service has no `handle_error` method.

[What a rollback undoes](https://docs.proteanhq.com/dev/concepts/foundations/changing-state/#what-a-rollback-undoes) lists the writes that a rollback keeps.

## Test a use case

Call the method, and check the return value and the saved aggregate:

```
# fragment
def test_register_user(test_domain):
    service = UserApplicationServices()
    user_id = service.register_user(email="jane@example.com", name="Jane Doe")

    assert user_id is not None
    user = test_domain.repository_for(User).get(user_id)
    assert user.email == "jane@example.com"
    assert user.status == "INACTIVE"
```

A use case always runs in the caller's process, so the test needs no processing setting.

______________________________________________________________________

See also

**Concept overview:** [Application Services](https://docs.proteanhq.com/dev/concepts/building-blocks/application-services/index.md): Orchestrating use cases between external callers and the domain model.

**Related guides:**

- [Command Handlers](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md): The async alternative for fire-and-forget command processing.
- [Repositories](https://docs.proteanhq.com/dev/guides/change-state/repositories/index.md): Persisting and retrieving aggregates.
- [Unit of Work](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md): Transaction management and commit lifecycle.

**Patterns:**

- [Application Service vs Command Handler](https://docs.proteanhq.com/dev/patterns/application-service-vs-command-handler/index.md): When to use which, with decision tree and comparison table.
- [Thin Handlers, Rich Domain](https://docs.proteanhq.com/dev/patterns/thin-handlers-rich-domain/index.md): Keeping application services thin by delegating to domain logic.
