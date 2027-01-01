# Persist Aggregates

DDD CQRS ES

Aggregates are saved into the configured database using `add` method of the repository.

```
from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain()


type PersonId = str


class Person(Aggregate):
    person_id: PersonId = auto(identifier=True)
    name: str = field(max_length=50)
    email: str = field(max_length=254)


domain.init()
with domain.domain_context():
    person = Person(
        person_id="1",  # (1)
        name="John Doe",
        email="john.doe@localhost",
    )
    domain.repository_for(Person).add(person)
```

1. The identity is a `str`, as `PersonId` declares. Protean generates one when you leave it out.

```
In [1]: domain.repository_for(Person).get("1")
Out[1]: <Person: Person object (person_id: 1)>

In [2]: domain.repository_for(Person).get("1").to_dict()
Out[2]: {'person_id': '1', 'name': 'John Doe', 'email': 'john.doe@localhost', '_version': 0}
```

## Transaction

`add` runs in a Unit of Work, and [Who opens a Unit of Work](https://docs.proteanhq.com/dev/concepts/foundations/changing-state/#who-opens-a-unit-of-work) shows which one. The following calls are equivalent in behavior:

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

## Events

Outside a Unit of Work, `add` commits at once. It stores the events the aggregate raised in the event store and clears them from the aggregate. Inside an open Unit of Work, `add` leaves the events on the aggregate, and the Unit of Work stores them when it commits. A broker receives the events through the outbox when the outbox is on. See [What a commit does](https://docs.proteanhq.com/dev/concepts/foundations/changing-state/#what-a-commit-does) for each step of the commit.

```
from protean import Aggregate, Domain, Event
from protean.fields import auto, field

domain = Domain()


type PostId = str


class Post(Aggregate):
    post_id: PostId = auto(identifier=True)
    title: str = field(max_length=100)
    body: str | None = None
    published: bool = False

    def publish(self):
        self.published = True
        self.raise_(PostPublished(post_id=self.post_id, body=self.body))


class PostPublished(Event, part_of=Post):
    post_id: PostId
    body: str | None = None
```

```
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

Recall that Protean repositories behave like a `set` collection. To update an aggregate, you mutate it and persist it with `add` again.

```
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

______________________________________________________________________

See also

**Concept overview:** [Repositories](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md): The role of repositories in DDD and how Protean implements the pattern.

**Related guides:**

- [Repositories](https://docs.proteanhq.com/dev/guides/change-state/repositories/index.md): Define custom repositories with domain-named query methods.
- [Retrieve Aggregates](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md): Query, filter, sort, and paginate aggregates.
- [Unit of Work](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md): Transactional consistency when persisting multiple changes.
