# A class declared twice

```python
class User(Aggregate):
    email: str


User(email="a@example.com")
```

```python
class Email(ValueObject):
    address: str


class User(Aggregate):
    email: Email


User(email=Email(address="a@example.com"))
```
