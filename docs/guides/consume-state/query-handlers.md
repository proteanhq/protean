# Query Handlers

<span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to define a [query](../../concepts/building-blocks/queries.md), write the class
that answers it from a [projection](./projections.md), and send it. To learn when to use a
query handler, see [Query Handlers](../../concepts/building-blocks/query-handlers.md).

## Define a query {#defining-queries}

Subclass `Query`, and name the projection in `part_of`. Add a field for each parameter of
the read:

```python
--8<-- "guides/consume-state/query-handlers/001/domain.py:query"
```

Give a parameter a default to make it optional. Set a constraint such as `max_length` or
`choices` to check a value before the query reaches its handler.
[Queries are named for what they return](../../concepts/building-blocks/queries.md#queries-are-named-for-what-they-return)
lists name patterns.

The [`Query` reference][protean.Query] lists every class keyword.

## Define a query handler {#defining-a-query-handler}

Subclass `QueryHandler`, and name the same projection in `part_of`. Write one method for
each query, and decorate it with `@read`. Read through `current_domain.view_for()`, and
return the result:

```python
--8<-- "guides/consume-state/query-handlers/001/domain.py:handler"
```

Use `@read` on every method. `@handle` on a query handler makes `domain.init()` raise
`IncorrectUsageError`. Two query handlers that read the same query raise it too.

The [`QueryHandler` reference][protean.QueryHandler] lists every class keyword. To read a
projection without a query, see
[Choose an entry point for the read](./projections.md#three-levels-of-read-access).

## Dispatch a query {#dispatching-queries}

Pass the query to `domain.dispatch()`. It returns what the handler method returns:

```python
--8<-- "guides/consume-state/query-handlers/001/domain.py:dispatch"
```

### Declare the result type {#typing-the-dispatch-result}

Put the type that the handler returns in square brackets after `Query`. A type checker
then knows the type of the result:

```python hl_lines="13 30-31"
--8<-- "guides/consume-state/query-handlers/002/domain.py:typed"
```

Protean does not compare the declared type with the value the handler returns. Without a
declared type, the type checker sees `Any`.

## Handle an error {#error-handling}

Catch the exception around `domain.dispatch()`. The exception of the handler method
reaches that call:

```python
--8<-- "guides/consume-state/query-handlers/002/domain.py:errors"
```

A query with an invalid value raises `ValidationError` when you create it, before the
dispatch. The [`Domain.dispatch` reference][protean.domain.Domain.dispatch] and the
[`ReadView` reference][protean.core.view.ReadView] list the other exceptions.

---

!!! seealso "See also"
    **Concept overview:** [Query Handlers](../../concepts/building-blocks/query-handlers.md): How query handlers process read intents in CQRS.

    **Related guides:**

    - [Projections](./projections.md): The read models that query handlers operate on.
    - [Event Handlers](./event-handlers.md): The write-side consumer counterpart.
