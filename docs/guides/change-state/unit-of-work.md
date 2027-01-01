# Unit of Work

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to open a Unit of Work (UoW) yourself, keep an external call out of its
transaction, and handle the errors of a commit. Handler methods, `@use_case` methods
and `repository.add()` open one without any code from you. To learn what a UoW
commits and what a rollback undoes, see
[Changing State](../../concepts/foundations/changing-state.md#a-unit-of-work-commits-the-changes-together).

The examples on this page use this `Order` aggregate:

```python
--8<-- "guides/change-state/unit-of-work/001/domain.py:order"
```

## Open a Unit of Work by hand

Open one in a script, a data migration, a shell session or a test that needs
several calls in one transaction. Activate the domain first, for example with
`with domain.domain_context():`. Then put the work in a `with` block:

```python
--8<-- "guides/change-state/unit-of-work/001/domain.py:manual"
```

The block commits when it ends, and rolls back when an exception leaves it. The
exception still reaches your code:

```python
--8<-- "guides/change-state/unit-of-work/002/domain.py:rollback"
```

Call `add()` after the last change to the aggregate.
[The identity map](../../concepts/foundations/changing-state.md#the-identity-map)
describes what a commit leaves out otherwise.

Change one aggregate in each UoW. To change a second one, raise a domain event, and
let an event handler change it in its own UoW.

Do not open a UoW inside another one to commit part of the work. The inner one
[joins the outer transaction](../../concepts/foundations/changing-state.md#nested-units-of-work).
Let an exception from inner work propagate, or do the work that can fail outside the
outer UoW. Write a record that must survive a rollback, such as an audit record,
outside the UoW too.

### Start and commit in separate calls

When a `with` block does not fit your code, call `start()` and `commit()`, and call
`rollback()` on an error:

```python
--8<-- "guides/change-state/unit-of-work/001/domain.py:imperative"
```

Call `commit()` and `rollback()` under the domain context that the UoW started in.
Under another domain's context they raise `TransactionError`, and the UoW stays in
progress. Leave the other context, then call the method again.

## Read the active Unit of Work

`current_uow` returns the outermost active UoW, from anywhere in your code:

```python
--8<-- "guides/change-state/unit-of-work/001/domain.py:current_uow"
```

## Run the work of two domains {#a-unit-of-work-holds-the-work-of-one-domain}

A UoW holds the work of one domain. Inside it, a UoW of another domain, or a read or
write through a repository of another domain, raises `TransactionError`.

Run each domain's work in its own domain context, one UoW after the other:

```python
# fragment
with sales.domain_context():
    with UnitOfWork():
        sales.repository_for(Order).add(order)

with billing.domain_context():
    with UnitOfWork():
        billing.repository_for(Invoice).add(invoice)
```

Each UoW is its own transaction. When the second one fails, the first one stays
committed.

To read or write an aggregate of the other domain inside the open UoW, use a DAO from
[`outside_uow()`](../../reference/adapters/database/index.md#outside-the-unit-of-work).
It works for an aggregate with no child entity field. An aggregate that has such a
field and is not event-sourced reads its stored children through the open UoW when it
is built or loaded, and that read raises `TransactionError`. The constructor reads
nothing for a `list[Child]` field when you pass its children, or for a `Child | None`
field when you pass its child or `None`.

## Call an external system outside a transaction

Put the call in a handler method that uses no repository. That method opens no
transaction and holds no database connection during the call. A method that calls out
after it touched a repository holds row locks and a connection until the call ends.
[Calling External Systems from Handlers](../../patterns/calling-external-systems-from-handlers.md)
shows how to split such a method.

Keep `idempotent=True` off the calling method when the processed-message markers are
in a database. Its marker read
[opens the session](../../concepts/foundations/changing-state.md#when-the-transaction-opens)
before the method body runs.

Run `protean check` to find methods that do both. It reports
[`HANDLER_PERSISTS_AND_CALLS_OUT`](../../reference/fitness-functions.md#handler-persists-and-calls-out).
The check does not read `@use_case` methods and recognises only some calls as I/O, so
read those methods yourself.
[What the source checks cover](../../reference/cli/upgrade.md#what-the-source-checks-cover)
lists its limits.

## Handle a version conflict

A commit raises `ExpectedVersionError` when another transaction changed the same
aggregate first. What you do depends on who opened the UoW:

- **A handler method in its own UoW**: do nothing. Protean
  [runs the method again](../server/error-handling.md#version-conflict-auto-retry)
  in a new UoW, with a growing delay between attempts. After 4 failed calls, the
  default, `ExpectedVersionError` reaches the caller of `domain.process()`. On the
  server, it starts the subscription's
  [error handling](../server/error-handling.md#subscription-error-flows).
- **A handler method inside another UoW**: handle the error where the outermost UoW
  opened. The handler joined that transaction, so Protean does not run the method
  again by itself. When a handler with version retry opened the outermost UoW,
  Protean runs that handler again.
- **A process manager**: do nothing. Protean commits this UoW itself and does not run
  the method again at once. The error goes to the subscription's
  [error handling](../server/error-handling.md#subscription-error-flows).
- **A use case or your own UoW**: catch `ExpectedVersionError`.
  Load the aggregate again in a new UoW and repeat the change, or report the conflict
  to the user.
  [Optimistic Concurrency as a Design Tool](../../patterns/optimistic-concurrency-as-design-tool.md)
  helps you choose.

## Handle a failed commit

Any other database failure during a commit raises `TransactionError`. Read
`extra_info` for the details, and `__cause__` for the original exception:

```python
--8<-- "guides/change-state/unit-of-work/002/domain.py:commit_errors"
```

Check what is stored before you retry. A synchronous event handler that fails after
the commit also raises `TransactionError`, and the changes are stored by then. The
handler's exception is the `__cause__`, `ExpectedVersionError` included. When two or
more handler methods fail, the `__cause__` is an `ExceptionGroup` of their exceptions.
[`TransactionError`](../../reference/exceptions.md#transactionerror) lists every
cause.

A failed database commit raises no error when the events of an event-sourced
aggregate are already in a store with its own connection. Look for
`uow.commit_failed` in the log.
[A stored append is the command's success](../../concepts/foundations/changing-state.md#a-stored-append-is-the-commands-success)
gives the command that rebuilds the lost outbox rows.

---

!!! seealso "See also"
    **Concept overview:** [Changing State](../../concepts/foundations/changing-state.md): What a Unit of Work commits, and what a rollback undoes.

    **Related guides:**

    - [Persist Aggregates](./persist-aggregates.md): Save and update aggregates through repositories.
    - [Command Handlers](./command-handlers.md): Each handler method runs within an implicit Unit of Work.
    - [Application Services](./application-services.md): Use `@use_case` for automatic Unit of Work management.

    **Error handling:**

    - [Error Handling](../server/error-handling.md#version-conflict-auto-retry): Automatic version conflict retry in a handler that is not nested in another Unit of Work.
    - [Optimistic Concurrency as a Design Tool](../../patterns/optimistic-concurrency-as-design-tool.md): Classify version conflicts by business meaning.
