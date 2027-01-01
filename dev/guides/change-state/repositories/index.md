# Repositories

DDD CQRS ES

Here is how to save and load [aggregates](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/index.md) through a repository, and how to add query methods of your own. To learn what a repository is for, see [Repositories](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md).

## Use the default repository

Every aggregate has a repository, so you write no class for it:

```
from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain()


type PersonId = str


class Person(Aggregate):
    person_id: PersonId = auto(identifier=True)
    name: str = field(max_length=50)
    email: str = field(max_length=254)
```

Pass the aggregate class to `domain.repository_for()`. Save with `add()`, and load with `get()`:

```
domain.init()

with domain.domain_context():
    repo = domain.repository_for(Person)
    repo.add(Person(person_id="42", name="John Doe", email="john.doe@example.com"))

    person = repo.get("42")
```

The call is the same for an aggregate with `event_sourced=True`, which gets a repository that reads its events. `add()` commits at once outside a [Unit of Work](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md), and joins the Unit of Work of a handler.

The repository_for reference states which repository you get, and the Repository reference lists every method. To query by a field other than the identity, see [Retrieving Aggregates](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md).

## Define a custom repository

Write a custom repository when a query deserves a name from the language of your domain, combines several conditions, or needs SQL of its own. Subclass `Repository`, and name the aggregate in `part_of`:

```
from protean import Aggregate, Domain, Repository
from protean.fields import auto, field

domain = Domain()


type PersonId = str


class Person(Aggregate):
    person_id: PersonId = auto(identifier=True)
    name: str = field(max_length=50)
    email: str = field(max_length=254)
    age: int = 21


class CustomPersonRepository(Repository, part_of=Person):  # (1)
    def find_by_email(self, email: str) -> Person:
        return self.find_by(email=email)
```

1. `part_of` names the aggregate.

Protean now returns the custom repository whenever you ask for `Person`'s repository:

```
In [1]: repo = domain.repository_for(Person)

In [2]: repo
Out[2]: <__main__.CustomPersonRepository object at 0x1079af290>

In [3]: repo.add(Person(name="John Doe", email="john.doe@example.com"))
Out[3]: <Person: Person object (person_id: 9ba6a890-e783-455e-9a6b-a0a16c0514df)>

In [4]: repo.find_by_email("john.doe@example.com")
Out[4]: <Person: Person object (person_id: 9ba6a890-e783-455e-9a6b-a0a16c0514df)>
```

For an event-sourced aggregate, subclass `EventSourcedRepository` instead. A `Repository` for such an aggregate raises `IncorrectUsageError`.

## Add query methods

Write one method for each question that the domain asks. Name the method after the question: `adults` is a better name than `filter_by_age_gte_18`.

```
from protean import Aggregate, Domain, Repository
from protean.fields import auto, field

domain = Domain()


type PersonId = str


class Person(Aggregate):
    person_id: PersonId = auto(identifier=True)
    name: str = field(max_length=50)
    email: str = field(max_length=254)
    age: int = 21
    country: str | None = field(max_length=2, default=None)


class PersonRepository(Repository, part_of=Person):  # (1)!
    def adults(self) -> list:  # (2)!
        """Find all adults."""
        return self.query.filter(age__gte=18).all().items

    def find_by_email(self, email: str) -> Person:
        """Find a person by email address."""
        return self.find_by(email=email)

    def by_country(self, country_code: str) -> list:
        """Find all people in a given country."""
        return self.query.filter(country=country_code).all().items
```

1. `part_of` names the aggregate.
1. Each method starts a query from `self.query` or `self.find_by()`.

```
In [1]: repo = domain.repository_for(Person)

In [2]: repo.adults()
Out[2]: [<Person: Person object (person_id: ...)>, ...]

In [3]: repo.by_country("CA")
Out[3]: [<Person: Person object (person_id: ...)>]
```

Inside a method, start from one of these:

- `self.query` to filter, sort or page. It returns a [`QuerySet`](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/#queryset).
- `self.find()` with a `Q` expression to get the matches, at most 100 by default.
- `self.find_by()` with field values to get the one match.
- `self.exists()` with a `Q` expression to learn whether there is a match.

```
from protean.utils.query import Q


class PersonRepository(Repository, part_of=Person):
    def adults_in_country(self, country_code: str) -> list:
        return self.find(Q(age__gte=18, country=country_code)).items

    def find_by_email(self, email: str) -> Person:
        return self.find_by(email=email)

    def has_adults(self) -> bool:
        return self.exists(Q(age__gte=18))
```

## Handle a missing aggregate

`get()` and `find_by()` raise when they find nothing. `find_by()` also raises when it finds more than one aggregate:

```
from protean.exceptions import ObjectNotFoundError, TooManyObjectsError


def get_person(person_id: PersonId) -> Person | None:
    repo = domain.repository_for(Person)

    # Raises ObjectNotFoundError if no aggregate matches the identity
    try:
        return repo.get(person_id)
    except ObjectNotFoundError:
        return None


def find_person(email: str) -> Person | None:
    repo = domain.repository_for(Person)

    # Raises ObjectNotFoundError if no match, TooManyObjectsError if multiple
    try:
        return repo.find_by(email=email)
    except ObjectNotFoundError:
        return None
    except TooManyObjectsError as exc:
        raise ValueError(f"More than one person uses {email}") from exc
```

Call `get_or_none()` when a miss is a normal outcome, such as an order whose `referred_by` customer may not exist:

```
def referrer_name(referred_by: str) -> str:
    repo = domain.repository_for(Person)

    # Returns None instead of raising ObjectNotFoundError
    person = repo.get_or_none(referred_by)
    if person is None:
        return "nobody"
    return person.name
```

On an event-sourced aggregate, `get_or_none()` also [takes a version or a time](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/#get-none-for-a-missing-state).

Call `exists()` when you need only a yes or a no:

```
def check_email_is_free(email: str) -> None:
    repo = domain.repository_for(Person)

    if repo.exists(Q(email=email)):
        raise ValueError("Email already taken")
```

## Serve one kind of database

Set `database_type` when an aggregate needs different query code on different databases, for example a raw SQL query that only PostgreSQL understands. Protean uses the repository only when the aggregate is stored in a database of that type. On any other type it uses the generic repository.

The value is a database type, such as `memory`, `sqlite` or `postgresql`. The aggregate's `database` option names the provider from your configuration. Here `Person` is stored in the `reporting` provider, which is a memory database, so `domain.repository_for(Person)` returns `PersonReportingRepository`:

```
from protean import Aggregate, Domain, Repository
from protean.fields import field

domain = Domain(
    config={
        "databases": {
            "default": {"provider": "memory"},
            "reporting": {"provider": "memory"},
        }
    }
)


class Person(Aggregate, database="reporting"):
    name: str = field(max_length=50)
    active: bool = True


class PersonReportingRepository(Repository, part_of=Person, database_type="memory"):
    def active_users_summary(self) -> list:
        return self.query.filter(active=True).all().items
```

The Repository reference states the default of `database_type`.

## Delete a record

A repository has no `delete()` method. When the business ends something, such as an order or a subscription, add a status to the aggregate and a method that changes it. [Repositories do not support hard deletion](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/#repositories-do-not-support-hard-deletion) gives the reasons.

To remove a record in a test teardown or for a right-to-erasure request, call the data access object (DAO) behind the repository:

```
# fragment
repo = domain.repository_for(Person)
repo._dao.delete(person)
```

Keep `_dao` out of your query methods. The leading underscore marks it as internal.

______________________________________________________________________

See also

**Concept overview:** [Repositories](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md): The role of repositories in DDD and how Protean implements the pattern.

**Related guides:**

- [Retrieving Aggregates](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md): QuerySets, filtering, Q objects, and pagination.
- [Persist Aggregates](https://docs.proteanhq.com/dev/guides/change-state/persist-aggregates/index.md): Save and update aggregates through repositories.
- [Unit of Work](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md): Transaction management and commit lifecycle.
