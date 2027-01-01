# Persist Aggregates

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Aggregates are saved into the configured database using `add` method of the
repository.

```python hl_lines="23"
--8<-- "guides/change-state/001/domain.py:full"
```

1.  The identity is a `str`, as `PersonId` declares. Protean generates one when you
    leave it out.

```shell
In [1]: domain.repository_for(Person).get("1")
Out[1]: <Person: Person object (person_id: 1)>

In [2]: domain.repository_for(Person).get("1").to_dict()
Out[2]: {'person_id': '1', 'name': 'John Doe', 'email': 'john.doe@localhost', '_version': 0}
```

## Transaction

`add` runs in a Unit of Work, and
[Who opens a Unit of Work](../../concepts/foundations/changing-state.md#who-opens-a-unit-of-work) shows which one. The
following calls are equivalent in behavior:

```python
--8<-- "guides/change-state/persist-aggregates/001/domain.py:version_1"

--8<-- "guides/change-state/persist-aggregates/001/domain.py:version_2_import"
--8<-- "guides/change-state/persist-aggregates/001/domain.py:version_2"
```

## Events

Outside a Unit of Work, `add` commits at once. It stores the events the
aggregate raised in the event store and clears them from the aggregate. Inside
an open Unit of Work, `add` leaves the events on the aggregate, and the Unit of
Work stores them when it commits. A broker receives the events
through the outbox when the outbox is on. See
[What a commit does](../../concepts/foundations/changing-state.md#what-a-commit-does)
for each step of the commit.

```python hl_lines="18"
--8<-- "guides/change-state/003/domain.py:full"
```

```shell hl_lines="13-17 22-23"
In [1]: post = Post(title="Events in Aggregates", body="Lorem ipsum dolor sit amet, consectetur adipiscing...")

In [2]: post.to_dict()
Out[2]:
{'post_id': 'a9ea7763-c5b2-4c8c-9c97-43ba890517d0',
 'title': 'Events in Aggregates',
 'body': 'Lorem ipsum dolor sit amet, consectetur adipiscing...',
 'published': False,
 '_version': -1}

In [3]: post.publish()

In [4]: post._events
Out[4]: [PostPublished(
    post_id='a9ea7763-c5b2-4c8c-9c97-43ba890517d0',
    body='Lorem ipsum dolor sit amet, consectetur adipiscing...'
)]

In [5]: domain.repository_for(Post).add(post)
Out[5]: <Post: Post object (post_id: a9ea7763-c5b2-4c8c-9c97-43ba890517d0)>

In [6]: post._events
Out[6]: []
```

## Updates

Recall that Protean repositories behave like a `set` collection. To update an
aggregate, you mutate it and persist it with `add` again.

```shell hl_lines="15 21 23 26 28"
In [1]: post = Post(
   ...:     post_id="1",
   ...:     title="Events in Aggregates",
   ...:     body="Lorem ipsum dolor sit amet, consectetur adipiscing..."
   ...: )

In [2]: domain.repository_for(Post).add(post)
Out[2]: <Post: Post object (post_id: 1)>

In [3]: domain.repository_for(Post).get("1")
Out[3]: <Post: Post object (post_id: 1)>

In [4]: domain.repository_for(Post).get("1").to_dict()
Out[4]:
{'post_id': '1',
 'title': 'Events in Aggregates',
 'body': 'Lorem ipsum dolor sit amet, consectetur adipiscing...',
 'published': False,
 '_version': 0}

In [5]: post.title = "(Updated Title) Events in Entities"

In [6]: domain.repository_for(Post).add(post)
Out[6]: <Post: Post object (post_id: 1)>

In [7]: domain.repository_for(Post).get("1").to_dict()
Out[7]:
{'post_id': '1',
 'title': '(Updated Title) Events in Entities',
 'body': 'Lorem ipsum dolor sit amet, consectetur adipiscing...',
 'published': False,
 '_version': 1}
```

---

!!! seealso "See also"
    **Concept overview:** [Repositories](../../concepts/building-blocks/repositories.md): The role of repositories in DDD and how Protean implements the pattern.

    **Related guides:**

    - [Repositories](./repositories.md): Define custom repositories with domain-named query methods.
    - [Retrieve Aggregates](./retrieve-aggregates.md): Query, filter, sort, and paginate aggregates.
    - [Unit of Work](./unit-of-work.md): Transactional consistency when persisting multiple changes.
