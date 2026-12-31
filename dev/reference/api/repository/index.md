# Repository

Base class for repositories, the persistence abstraction for aggregates. Repositories provide a collection-oriented interface (`add`, `get`, `all`) to load and persist aggregates. The interface hides database details from the domain code.

See [Repositories guide](https://docs.proteanhq.com/dev/guides/change-state/repositories/index.md) for practical usage and [Repositories concept](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md) for design rationale.

Bases: `Element`, `OptionsMixin`

Base class for repositories, which load and persist aggregates.

A repository persists and loads a whole aggregate, with its child entities, inside the active Unit of Work. A custom repository adds query methods named in the language of the domain. A method that overrides `add()` or `get()` should call the parent method first. Repositories have no delete or remove method.

**Meta Options**

| Option            | Type             | Default  | Description                                                                                                                                                                                                                            |
| ----------------- | ---------------- | -------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `abstract`        | `bool`           | `False`  | When `True`, the class is a base for other repositories. A class statement does not register it in a domain.                                                                                                                           |
| `database_type`   | `str`            | `"ALL"`  | The database type this repository serves, as `"ALL"` or the `database_type` of a registered database adapter, such as `"postgresql"`. It is not a provider name. `"ALL"` serves every database type that has no repository of its own. |
| `part_of`         | `type` or `str`  | Required | The aggregate this repository persists, as the class or its name. It must be an aggregate that is not event sourced.                                                                                                                   |
| `suppress_checks` | `tuple` of `str` | `()`     | Diagnostic codes that `protean check` does not report for this repository.                                                                                                                                                             |

| PARAMETER  | DESCRIPTION                                                           |
| ---------- | --------------------------------------------------------------------- |
| `domain`   | The domain the repository belongs to. **TYPE:** `Domain`              |
| `provider` | The database provider that stores the aggregate. **TYPE:** `Database` |

Source code in `src/protean/core/repository.py`

```
def __init__(self, domain: "Domain", provider: "Database") -> None:
    self._domain = domain
    self._provider = provider
```

## query

```
query: QuerySet
```

Return a `QuerySet` that filters the aggregate's data store.

Custom repository methods use it in place of `self._dao.query`::

```
class PersonRepository(Repository, part_of=Person):
    def adults(self):
        return self.query.filter(age__gte=18).all().items
```

## find_by

```
find_by(**kwargs: Any) -> Any
```

Return the one aggregate that matches the keyword criteria.

| RAISES                | DESCRIPTION                           |
| --------------------- | ------------------------------------- |
| `ObjectNotFoundError` | When no aggregate matches.            |
| `TooManyObjectsError` | When more than one aggregate matches. |

Example::

```
class PersonRepository(Repository, part_of=Person):
    def find_by_email(self, email: str) -> Person:
        return self.find_by(email=email)
```

Source code in `src/protean/core/repository.py`

```
def find_by(self, **kwargs: Any) -> Any:
    """Return the one aggregate that matches the keyword criteria.

    Raises:
        ObjectNotFoundError: When no aggregate matches.
        TooManyObjectsError: When more than one aggregate matches.

    Example::

        class PersonRepository(Repository, part_of=Person):
            def find_by_email(self, email: str) -> Person:
                return self.find_by(email=email)
    """
    item = self._dao.find_by(**kwargs)
    self._prewarm_associations(item)
    return item
```

## find

```
find(criteria: Q) -> ResultSet
```

Return a `ResultSet` of the aggregates that match `criteria`.

`Q` objects compose, so a domain-named function can return a reusable criteria expression::

```
from protean.utils.query import Q

def overdue_orders() -> Q:
    return Q(status="pending", due_date__lt=datetime.now(UTC))

results = repo.find(overdue_orders())
results = repo.find(overdue_orders() & Q(total__gte=5000))
```

Source code in `src/protean/core/repository.py`

```
def find(self, criteria: Q) -> "ResultSet":
    """Return a ``ResultSet`` of the aggregates that match ``criteria``.

    ``Q`` objects compose, so a domain-named function can return a
    reusable criteria expression::

        from protean.utils.query import Q

        def overdue_orders() -> Q:
            return Q(status="pending", due_date__lt=datetime.now(UTC))

        results = repo.find(overdue_orders())
        results = repo.find(overdue_orders() & Q(total__gte=5000))
    """
    return self.query.filter(criteria).all()
```

## exists

```
exists(criteria: Q) -> bool
```

Return whether any aggregate matches `criteria`.

It runs the same query as `find()` and counts the returned rows. Every matching aggregate is read from the database::

```
if repo.exists(Q(email="john@example.com")):
    raise ValueError("Email already taken")
```

Source code in `src/protean/core/repository.py`

```
def exists(self, criteria: Q) -> bool:
    """Return whether any aggregate matches ``criteria``.

    It runs the same query as ``find()`` and counts the returned rows.
    Every matching aggregate is read from the database::

        if repo.exists(Q(email="john@example.com")):
            raise ValueError("Email already taken")
    """
    return self.query.filter(criteria).all().total > 0
```

## add

```
add(item: Any) -> Any
```

Persist a new or changed aggregate or projection, with its child entities.

Inside an active Unit of Work, the changes are written in its transaction and committed when it commits. Otherwise they are committed before `add()` returns.

| RETURNS | DESCRIPTION         |
| ------- | ------------------- |
| `Any`   | The item passed in. |

| RAISES                | DESCRIPTION                                                                                                                                                                                                                                               |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | The aggregate is inside an open atomic_change block. Also raised inside a pre invariant that a write to the aggregate runs, and inside a post invariant that a HasOne assignment or a change to a child list runs. No row is written.                     |
| `ValidationError`     | A new object in a HasOne field has the identity of the stored child, and an invariant fails without the stored entities that the save deletes. Also raised when another HasOne field of the same entity still holds that stored child. No row is written. |
| `TransactionError`    | The active Unit of Work started in another domain, or no Unit of Work is active and another domain's context is. No row is written.                                                                                                                       |

Source code in `src/protean/core/repository.py`

```
def add(self, item: Any) -> Any:
    """Persist a new or changed aggregate or projection, with its child entities.

    Inside an active Unit of Work, the changes are written in its
    transaction and committed when it commits. Otherwise they are committed
    before ``add()`` returns.

    Returns:
        The item passed in.

    Raises:
        IncorrectUsageError: The aggregate is inside an open ``atomic_change``
            block. Also raised inside a ``pre`` invariant that a write to the
            aggregate runs, and inside a ``post`` invariant that a ``HasOne``
            assignment or a change to a child list runs. No row is written.
        ValidationError: A new object in a ``HasOne`` field has the identity of
            the stored child, and an invariant fails without the stored
            entities that the save deletes. Also raised when another ``HasOne``
            field of the same entity still holds that stored child. No row is
            written.
        TransactionError: The active Unit of Work started in another
            domain, or no Unit of Work is active and another domain's
            context is. No row is written.
    """
    if has_domain_context():
        g._access_log_repo_saves = getattr(g, "_access_log_repo_saves", 0) + 1

    tracer = self._domain.tracer

    with tracer.start_as_current_span(
        "protean.repository.add",
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        span.set_attribute("protean.aggregate.type", item.__class__.__name__)
        span.set_attribute("protean.provider", self._provider.name)

        try:
            return self._do_add(item)
        except Exception as exc:
            set_span_error(span, exc)
            raise
```

## get

```
get(identifier: Any) -> Any
```

Load the aggregate with `identifier`, together with its child entities.

`identifier` may be the text form of a `UUID` identity, or of an added `id` on an `integer` domain.

| RAISES                | DESCRIPTION                                                                                                                                                                                   |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ObjectNotFoundError` | When no aggregate has identifier.                                                                                                                                                             |
| `ValidationError`     | When the identifier field holds a UUID and identifier is not a UUID, or when it is the added id on an integer domain and identifier is neither an int nor digit text. None does not raise it. |

Source code in `src/protean/core/repository.py`

```
def get(self, identifier: Any) -> Any:
    """Load the aggregate with ``identifier``, together with its child entities.

    ``identifier`` may be the text form of a ``UUID`` identity, or of an
    added ``id`` on an ``integer`` domain.

    Raises:
        ObjectNotFoundError: When no aggregate has ``identifier``.
        ValidationError: When the identifier field holds a ``UUID`` and
            ``identifier`` is not a UUID, or when it is the added ``id`` on
            an ``integer`` domain and ``identifier`` is neither an ``int``
            nor digit text. ``None`` does not raise it.
    """
    if has_domain_context():
        g._access_log_repo_loads = getattr(g, "_access_log_repo_loads", 0) + 1

    tracer = self._domain.tracer

    with tracer.start_as_current_span(
        "protean.repository.get",
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        span.set_attribute("protean.aggregate.type", self.meta_.part_of.__name__)
        span.set_attribute("protean.provider", self._provider.name)

        try:
            item = self._dao.get(identifier)
            self._prewarm_associations(item)
            return item
        except Exception as exc:
            set_span_error(span, exc)
            raise
```

## get_or_none

```
get_or_none(identifier: Any) -> Any | None
```

Load an aggregate as `get()` does, and return None when none matches.

It never raises `ObjectNotFoundError`. Every other error, such as `TooManyObjectsError`, the `ValidationError` that `get()` raises for an `identifier` the field cannot hold, or a provider or connection error, propagates. Use `get()` when a missing identifier is a failure.

Source code in `src/protean/core/repository.py`

```
def get_or_none(self, identifier: Any) -> Any | None:
    """Load an aggregate as ``get()`` does, and return None when none matches.

    It never raises ``ObjectNotFoundError``. Every other error, such as
    ``TooManyObjectsError``, the ``ValidationError`` that ``get()`` raises
    for an ``identifier`` the field cannot hold, or a provider or connection
    error, propagates.
    Use ``get()`` when a missing identifier is a failure.
    """
    if has_domain_context():
        g._access_log_repo_loads = getattr(g, "_access_log_repo_loads", 0) + 1

    tracer = self._domain.tracer

    with tracer.start_as_current_span(
        "protean.repository.get_or_none",
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        span.set_attribute("protean.aggregate.type", self.meta_.part_of.__name__)
        span.set_attribute("protean.provider", self._provider.name)

        try:
            item = self._dao.get(identifier)
            self._prewarm_associations(item)
            return item
        except ObjectNotFoundError:
            return None
        except Exception as exc:
            set_span_error(span, exc)
            raise
```
