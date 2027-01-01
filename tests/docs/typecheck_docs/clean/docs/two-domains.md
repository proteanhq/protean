# Two domains

```python
from protean import Aggregate, Domain

shop = Domain(name="Shop")

limit = 10


class Order(Aggregate):
    count: int


Order(count=limit)
```

```python
from protean import Aggregate, Domain

library = Domain(name="Library")

limit = "ten"


class Loan(Aggregate):
    count: str


Loan(count=limit)
```
