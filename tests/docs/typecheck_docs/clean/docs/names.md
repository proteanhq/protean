# Names from other blocks

The first block uses a class that a later module declares.

```python
def archive(shelf: Shelf) -> str:
    return shelf.label


class Order(Aggregate):
    number: str
```

The second `Order` starts a new module, which takes `archive` from the first.

```python
class Order(Aggregate):
    number: str
    shelf: str | None = None


class Shelf(ValueObject):
    label: str


Order(number="1", shelf=archive(Shelf(label="A")))
```
