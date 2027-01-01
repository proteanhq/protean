# Application Services

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to define an application service, call its use cases from your API
layer, and test them. To learn what an application service is for, see
[Application Services](../../concepts/building-blocks/application-services.md).

## Define the service

Subclass `ApplicationService`, and name its aggregate in `part_of`. The option is
required and names one aggregate:

```python hl_lines="36 38 45"
--8<-- "guides/change-state/008/domain.py:full"
```

The [`ApplicationService` reference][protean.ApplicationService] lists each class
keyword.

## Mark each use case with `@use_case`

Import the decorator from `protean`:

```python
--8<-- "guides/change-state/application-services/001/domain.py:import"
```

Write one method for each use case. Load the aggregate or create it, call its
method, and save it with `add()`:

```python
# fragment
--8<-- "guides/change-state/application-services/001/domain.py:service"
```

Protean runs the method in a [Unit of Work](unit-of-work.md). Change one aggregate
in each use case, because the Unit of Work commits every aggregate that `add()`
saved in it.
[One transaction, one aggregate](../../concepts/foundations/changing-state.md#one-transaction-one-aggregate)
names the warning that the commit logs otherwise.

Leave the decorator off a helper method. A helper that a use case calls runs in the
Unit of Work of that use case. A helper that you call directly opens no Unit of
Work.

The [`use_case` reference][protean.core.application_service.use_case] lists what the
decorator does on each call.

## Call a use case

Create the service, and call the method:

```python
--8<-- "guides/change-state/008/domain.py:call"
```

Initialize the domain first, as the last line of the first example does. Make the
call inside a domain context, such as `with auth.domain_context():`. Without an
active context, the call raises `ConfigurationError`.

## Return a value to the caller

Return the value from the method. The caller gets it when the call ends:

```python
# fragment
--8<-- "guides/change-state/application-services/002/domain.py:service"
```

## Handle errors in the API layer

Let an exception leave the use case. The Unit of Work rolls back, and the same
exception reaches the caller. Catch it in the API layer, and turn it into a
response:

```python
# fragment
--8<-- "guides/change-state/application-services/003/domain.py:errors"
```

Raise the errors of a business rule in the aggregate, and log a failed operation in
the API layer. An application service has no `handle_error` method.

[What a rollback undoes](../../concepts/foundations/changing-state.md#what-a-rollback-undoes)
lists the writes that a rollback keeps.

## Test a use case

Call the method, and check the return value and the saved aggregate:

```python
# fragment
--8<-- "guides/change-state/application-services/002/domain.py:tests"
```

A use case always runs in the caller's process, so the test needs no processing
setting.

---

!!! seealso "See also"
    **Concept overview:** [Application Services](../../concepts/building-blocks/application-services.md): Orchestrating use cases between external callers and the domain model.

    **Related guides:**

    - [Command Handlers](./command-handlers.md): The async alternative for fire-and-forget command processing.
    - [Repositories](./repositories.md): Persisting and retrieving aggregates.
    - [Unit of Work](./unit-of-work.md): Transaction management and commit lifecycle.

    **Patterns:**

    - [Application Service vs Command Handler](../../patterns/application-service-vs-command-handler.md): When to use which, with decision tree and comparison table.
    - [Thin Handlers, Rich Domain](../../patterns/thin-handlers-rich-domain.md): Keeping application services thin by delegating to domain logic.
