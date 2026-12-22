# Persist Aggregates

DDD CQRS ES

Repositories are how aggregates reach the database. Here is how to save one, what a transaction does around it, how events are published on the way out, and how updates differ from inserts.

Aggregates are saved into the configured database using `add` method of the repository.

```
from protean import Aggregate, Domain
from protean.fields import String

domain = Domain()


class Person(Aggregate):
    name: String(required=True, max_length=50)
    email: String(required=True, max_length=254)


domain.init()
with domain.domain_context():
    person = Person(
        id="1",  # (1)
        name="John Doe",
        email="john.doe@localhost",
    )
    domain.repository_for(Person).add(person)
```

1. Identity, by default, is a string.

```
In [1]: domain.repository_for(Person).get("1")
Out[1]: <Person: Person object (id: 1)>

In [2]: domain.repository_for(Person).get("1").to_dict()
Out[2]: {'name': 'John Doe', 'email': 'john.doe@localhost', 'id': '1', '_version': 0}
```

## Transaction

The `add` method is enclosed in a [Unit of Work](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md) context by default. Changes are committed to the persistence store when the Unit of Work context exits.

The following calls are equivalent in behavior:

```
# Version 1
with domain.domain_context():
    domain.repository_for(Person).add(person)

# Version 2
from protean import Aggregate, UnitOfWork

with domain.domain_context():
    with UnitOfWork():
        domain.repository_for(Person).add(person)
```

Changes across the aggregate cluster are therefore committed as a single transaction, when the underlying database supports transactions.

```
from protean import Aggregate, Domain, Entity
from protean.fields import Float, HasMany, String, Text

domain = Domain()


class Post(Aggregate):
    title: String(required=True, max_length=100)
    body: Text()
    comments = HasMany("Comment")


class Comment(Entity, part_of=Post):
    content: String(required=True, max_length=50)
    rating: Float(max_value=5)


domain.init()
with domain.domain_context():
    post = Post(
        id="1",
        title="A Great Post",
        body="This is the body of a great post",
        comments=[
            Comment(id="1", content="Amazing!", rating=5.0),
            Comment(id="2", content="Great!", rating=4.5),
        ],
    )

    # This persists one `Post` record and two `Comment` records
    domain.repository_for(Post).add(post)
```

Note

A single transaction is especially useful in ***Relational databases*** because each entity is a separate table.

## Events

Outside a Unit of Work, `add` commits at once. It stores the events the aggregate raised in the event store and clears them from the aggregate. Inside an open Unit of Work, `add` leaves the events on the aggregate, and the Unit of Work stores them when it commits. A broker receives the events through the outbox when the outbox is on. See the [Unit of Work](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/#what-happens-during-commit) guide for each step of the commit.

```
from protean import Aggregate, Domain, Event
from protean.fields import Boolean, Identifier, String, Text

domain = Domain()


class Post(Aggregate):
    title: String(required=True, max_length=100)
    body: Text()
    published: Boolean(default=False)

    def publish(self):
        self.published = True
        self.raise_(PostPublished(post_id=self.id, body=self.body))


class PostPublished(Event, part_of=Post):
    post_id: Identifier(required=True)
    body: Text()
```

```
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

Recall that Protean repositories behave like a `set` collection. To update an aggregate, you mutate it and persist it with `add` again.

```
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

______________________________________________________________________

See also

**Concept overview:** [Repositories](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md): The role of repositories in DDD and how Protean implements the pattern.

**Related guides:**

- [Repositories](https://docs.proteanhq.com/dev/guides/change-state/repositories/index.md): Define custom repositories with domain-named query methods.
- [Retrieve Aggregates](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md): Query, filter, sort, and paginate aggregates.
- [Unit of Work](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md): Transactional consistency when persisting multiple changes.
