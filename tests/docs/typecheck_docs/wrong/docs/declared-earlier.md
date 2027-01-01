# A class from an earlier block

```python
class Order(Aggregate):
    quantity: int
```

The next block uses it.

```python
first = Order(quantity=1)
second = Order(quantity="two")  # expect: mypy=arg-type pyright=reportArgumentType
```

A fragment is code that does not run.

```python
# fragment
Order(quantity="three")
```
