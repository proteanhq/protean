# Persist Aggregates

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Repositories are how aggregates reach the database. Here is how to save one,
what a transaction does around it, how events are published on the way out,
and how updates differ from inserts.

Aggregates are saved into the configured database using `add` method of the
repository.

```python hl_lines="19"
--8<-- "guides/change-state/001/domain.py:full"
```

1.  Identity, by default, is a string.

```shell
In [1]: domain.repository_for(Person).get("1")
Out[1]: <Person: Person object (id: 1)>

In [2]: domain.repository_for(Person).get("1").to_dict()
Out[2]: {'name': 'John Doe', 'email': 'john.doe@localhost', 'id': '1', '_version': 0}
```

## Transaction

The `add` method is enclosed in a [Unit of Work](unit-of-work.md) context by
default. Changes are committed to the persistence store when the Unit of Work
context exits.

The following calls are equivalent in behavior:

```python
--8<-- "guides/change-state/persist-aggregates/001/domain.py:version_1"

--8<-- "guides/change-state/persist-aggregates/001/domain.py:version_2_import"
--8<-- "guides/change-state/persist-aggregates/001/domain.py:version_2"
```

Changes across the aggregate cluster are therefore committed as a single
transaction, when the underlying database supports transactions.

```python hl_lines="20-28 31"
--8<-- "guides/change-state/002/domain.py:full"
```

!!!note
    A single transaction is especially useful in ***Relational databases***
    because each entity is a separate table.

## Events

Outside a Unit of Work, `add` commits at once. It stores the events the
aggregate raised in the event store and clears them from the aggregate. Inside
an open Unit of Work, `add` leaves the events on the aggregate, and the Unit of
Work stores them when it commits. A broker receives the events
through the outbox when the outbox is on. See the
[Unit of Work](unit-of-work.md#what-happens-during-commit) guide for each step of
the commit.

```python hl_lines="14"
--8<-- "guides/change-state/003/domain.py:full"
```

```shell hl_lines="13-17 22-23"
In [1]: post = Post(title="Events in Aggregates", body="Lorem ipsum dolor sit amet, consectetur adipiscing...")

In [2]: post.to_dict()
Out[2]:
{'title': 'Events in Aggregates',
 'body': 'Lorem ipsum dolor sit amet, consectetur adipiscing...',
 'published': False,
 'id': 'a9ea7763-c5b2-4c8c-9c97-43ba890517d0',
 '_version': -1}

In [3]: post.publish()

In [4]: post._events
Out[4]: [PostPublished(
    post_id='a9ea7763-c5b2-4c8c-9c97-43ba890517d0',
    body='Lorem ipsum dolor sit amet, consectetur adipiscing...'
)]

In [5]: domain.repository_for(Post).add(post)
Out[5]: <Post: Post object (id: a9ea7763-c5b2-4c8c-9c97-43ba890517d0)>

In [6]: post._events
Out[6]: []
```

## Updates

Recall that Protean repositories behave like a `set` collection. To update an
aggregate, you mutate it and persist it with `add` again.

```shell hl_lines="15 21 23 26 28"
In [1]: post = Post(
   ...:     id="1",
   ...:     title="Events in Aggregates",
   ...:     body="Lorem ipsum dolor sit amet, consectetur adipiscing..."
   ...: )

In [2]: domain.repository_for(Post).add(post)
Out[2]: <Post: Post object (id: 1)>

In [3]: domain.repository_for(Post).get("1")
Out[3]: <Post: Post object (id: 1)>

In [4]: domain.repository_for(Post).get("1").to_dict()
Out[4]:
{'title': 'Events in Aggregates',
 'body': 'Lorem ipsum dolor sit amet, consectetur adipiscing...',
 'published': False,
 'id': '1',
 '_version': 0}

In [5]: post.title = "(Updated Title) Events in Entities"

In [6]: domain.repository_for(Post).add(post)
Out[6]: <Post: Post object (id: 1)>

In [7]: domain.repository_for(Post).get("1").to_dict()
Out[7]:
{'title': '(Updated Title) Events in Entities',
 'body': 'Lorem ipsum dolor sit amet, consectetur adipiscing...',
 'published': False,
 'id': '1',
 '_version': 1}
```

---

!!! seealso "See also"
    **Concept overview:** [Repositories](../../concepts/building-blocks/repositories.md): The role of repositories in DDD and how Protean implements the pattern.

    **Related guides:**

    - [Repositories](./repositories.md): Define custom repositories with domain-named query methods.
    - [Retrieve Aggregates](./retrieve-aggregates.md): Query, filter, sort, and paginate aggregates.
    - [Unit of Work](./unit-of-work.md): Transactional consistency when persisting multiple changes.
