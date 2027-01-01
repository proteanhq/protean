# Repositories

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to save and load [aggregates](../domain-definition/aggregates.md) through
a repository, and how to add query methods of your own. To learn what a repository is
for, see [Repositories](../../concepts/building-blocks/repositories.md).

## Use the default repository {#default-repository}

Every aggregate has a repository, so you write no class for it:

```python
--8<-- "guides/change-state/repositories/002/domain.py:default"
```

Pass the aggregate class to `domain.repository_for()`. Save with `add()`, and load
with `get()`:

```python
--8<-- "guides/change-state/repositories/004/domain.py:repository_for"
```

The call is the same for an aggregate with `event_sourced=True`, which gets a
repository that reads its events. `add()` commits at once outside a
[Unit of Work](./unit-of-work.md), and joins the Unit of Work of a handler.

The [`repository_for` reference][protean.domain.Domain.repository_for] states which
repository you get, and the [`Repository` reference][protean.Repository] lists every
method. To query by a
field other than the identity, see [Retrieving Aggregates](./retrieve-aggregates.md).

## Define a custom repository {#defining-a-custom-repository}

Write a custom repository when a query deserves a name from the language of your
domain, combines several conditions, or needs SQL of its own. Subclass `Repository`,
and name the aggregate in `part_of`:

```python hl_lines="18"
--8<-- "guides/change-state/004/domain.py:full"
```

1. `part_of` names the aggregate.

Protean now returns the custom repository whenever you ask for `Person`'s
repository:

```shell hl_lines="3"
In [1]: repo = domain.repository_for(Person)

In [2]: repo
Out[2]: <__main__.CustomPersonRepository object at 0x1079af290>

In [3]: repo.add(Person(name="John Doe", email="john.doe@example.com"))
Out[3]: <Person: Person object (person_id: 9ba6a890-e783-455e-9a6b-a0a16c0514df)>

In [4]: repo.find_by_email("john.doe@example.com")
Out[4]: <Person: Person object (person_id: 9ba6a890-e783-455e-9a6b-a0a16c0514df)>
```

For an event-sourced aggregate, subclass `EventSourcedRepository` instead. A
`Repository` for such an aggregate raises `IncorrectUsageError`.

## Add query methods

Write one method for each question that the domain asks. Name the method after the
question: `adults` is a better name than `filter_by_age_gte_18`.

```python hl_lines="18-29"
--8<-- "guides/change-state/009/domain.py:full"
```

1. `part_of` names the aggregate.
2. Each method starts a query from `self.query` or `self.find_by()`.

```shell
In [1]: repo = domain.repository_for(Person)

In [2]: repo.adults()
Out[2]: [<Person: Person object (person_id: ...)>, ...]

In [3]: repo.by_country("CA")
Out[3]: [<Person: Person object (person_id: ...)>]
```

Inside a method, start from one of these:

- `self.query` to filter, sort or page. It returns a
  [`QuerySet`](./retrieve-aggregates.md#queryset).
- `self.find()` with a `Q` expression to get the matches, at most 100 by default.
- `self.find_by()` with field values to get the one match.
- `self.exists()` with a `Q` expression to learn whether there is a match.

```python
--8<-- "guides/change-state/repositories/003/domain.py:custom_queries"
```

## Handle a missing aggregate

`get()` and `find_by()` raise when they find nothing. `find_by()` also raises when it
finds more than one aggregate:

```python
--8<-- "guides/change-state/repositories/003/domain.py:errors"
```

Call `get_or_none()` when a miss is a normal outcome, such as an order whose
`referred_by` customer may not exist:

```python
--8<-- "guides/change-state/repositories/003/domain.py:get_or_none"
```

On an event-sourced aggregate, `get_or_none()` also
[takes a version or a time](./temporal-queries.md#get-none-for-a-missing-state).

Call `exists()` when you need only a yes or a no:

```python
--8<-- "guides/change-state/repositories/003/domain.py:exists"
```

## Serve one kind of database {#connecting-to-a-specific-database}

Set `database_type` when an aggregate needs different query code on different
databases, for example a raw SQL query that only PostgreSQL understands. Protean uses
the repository only when the aggregate is stored in a database of that type. On any
other type it uses the generic repository.

The value is a database type, such as `memory`, `sqlite` or `postgresql`. The
aggregate's `database` option names the provider from your configuration.
Here `Person` is stored in the `reporting` provider, which is a memory database, so
`domain.repository_for(Person)` returns `PersonReportingRepository`:

```python
--8<-- "guides/change-state/repositories/001/domain.py:reporting"
```

The [`Repository` reference][protean.Repository] states the default of `database_type`.

## Delete a record

A repository has no `delete()` method. When the business ends something, such as an
order or a subscription, add a status to the aggregate and a method that changes it.
[Repositories do not support hard deletion](../../concepts/building-blocks/repositories.md#repositories-do-not-support-hard-deletion)
gives the reasons.

To remove a record in a test teardown or for a right-to-erasure request, call the data
access object (DAO) behind the repository:

```python
# fragment
--8<-- "guides/change-state/repositories/004/domain.py:dao_delete"
```

Keep `_dao` out of your query methods. The leading underscore marks it as internal.

---

!!! seealso "See also"
    **Concept overview:** [Repositories](../../concepts/building-blocks/repositories.md): The role of repositories in DDD and how Protean implements the pattern.

    **Related guides:**

    - [Retrieving Aggregates](./retrieve-aggregates.md): QuerySets, filtering, Q objects, and pagination.
    - [Persist Aggregates](./persist-aggregates.md): Save and update aggregates through repositories.
    - [Unit of Work](./unit-of-work.md): Transaction management and commit lifecycle.
