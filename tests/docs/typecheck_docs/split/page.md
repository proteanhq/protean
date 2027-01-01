# The order in which a module finds a name

```python
from __future__ import annotations

from protean import Domain

domain = Domain(name="First")


class Repository:
    """The page's own class, with the name of a class of Protean."""


class Order(Aggregate):
    number: str


LIMIT = 1
```

```python
class Order(Aggregate):
    store: Repository
    limit: int = LIMIT


print(domain)
```

```python
import protean

second = protean.Domain(name="Second")


class Store(Repository):
    limit = LIMIT


print(domain, later)
```

```python
later = 1
LIMIT = 2


class Store:
    limit = 2
```
