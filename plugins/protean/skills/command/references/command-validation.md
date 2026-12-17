# Command Validation

A command validates its data when you build it, from its field definitions, before it is processed. Invalid data raises `protean.exceptions.ValidationError` with an error message for each failing field.

## Code

The complete implementation is in [assets/command_validation/domain.py](../assets/command_validation/domain.py).

## Field Validation Types

Each example below builds its own domain, with the aggregate the example's command belongs to. Each example catches `ValidationError` from `protean.exceptions`, initializes the domain, and builds commands inside a domain context.

### Required Fields

Fields marked `required=True` must be provided:

```python
from protean.exceptions import ValidationError

domain = Domain(name="RequiredFields")

class User(Aggregate):
    email: String(required=True)

class RegisterUser(Command, part_of="User"):
    user_id: Identifier(required=True)
    email: String(required=True)
    nickname: String()  # Optional - defaults to None

domain.init()

with domain.domain_context():
    # OK
    RegisterUser(user_id="USER-001", email="alice@example.com")

    # Fails: missing required email
    try:
        RegisterUser(user_id="USER-001")
    except ValidationError as e:
        assert e.messages == {'email': ['is required']}
    else:
        raise AssertionError("expected a ValidationError")
```

### String max_length

```python
from protean.exceptions import ValidationError

domain = Domain(name="MaxLength")

class User(Aggregate):
    email: String(required=True)

class RegisterUser(Command, part_of="User"):
    username: String(required=True, max_length=50)

domain.init()

with domain.domain_context():
    # OK
    RegisterUser(username="alice_smith")

    # Fails: exceeds max_length
    try:
        RegisterUser(username="a" * 51)
    except ValidationError as e:
        assert e.messages == {'username': ['String should have at most 50 characters']}
    else:
        raise AssertionError("expected a ValidationError")
```

### Numeric min_value / max_value

```python
from protean.exceptions import ValidationError

domain = Domain(name="MinMaxValue")

class Product(Aggregate):
    name: String(required=True)

class UpdatePricing(Command, part_of="Product"):
    product_id: Identifier(required=True)
    new_price: Decimal(precision=19, scale=4, required=True, min_value=0.01)
    discount: Float(min_value=0.0, max_value=100.0)

domain.init()

with domain.domain_context():
    try:
        UpdatePricing(product_id="PROD-001", new_price=0.0)
    except ValidationError as e:
        assert e.messages == {'new_price': ['Input should be greater than or equal to 0.01']}
    else:
        raise AssertionError("expected a ValidationError")
```

### Default Values

Fields with defaults are optional:

```python
domain = Domain(name="DefaultValues")

class User(Aggregate):
    email: String(required=True)

class RegisterUser(Command, part_of="User"):
    user_id: Identifier(required=True)
    email: String(required=True)
    age: Integer(default=21)

domain.init()

with domain.domain_context():
    cmd = RegisterUser(user_id="USER-001", email="a@b.com")
    assert cmd.age == 21  # Default applied
```

## Unknown Field Rejection

Commands reject fields that are not defined in the class:

```python
from protean.exceptions import ValidationError

domain = Domain(name="UnknownField")

class User(Aggregate):
    email: String(required=True)

class RegisterUser(Command, part_of="User"):
    email: String(required=True)

domain.init()

with domain.domain_context():
    try:
        RegisterUser(email="alice@example.com", foo="bar")
    except ValidationError as e:
        assert e.messages == {'foo': ['Extra inputs are not permitted']}
    else:
        raise AssertionError("expected a ValidationError")
```

## Error Message Format

`ValidationError` has a `messages` dict. Each key is a field name, and each value is a list of error strings for that field. One error reports every field that failed:

```python
from protean.exceptions import ValidationError

domain = Domain(name="ErrorMessageFormat")

class User(Aggregate):
    email: String(required=True)

class RegisterUser(Command, part_of="User"):
    user_id: Identifier(required=True)
    email: String(required=True, max_length=250)
    username: String(required=True, max_length=50)
    password: String(required=True, max_length=255)

domain.init()

with domain.domain_context():
    try:
        RegisterUser(user_id="USER-001")
    except ValidationError as e:
        assert e.messages == {'email': ['is required'], 'username': ['is required'], 'password': ['is required']}
    else:
        raise AssertionError("expected a ValidationError")
```

## Related

- [Commands with Value Objects](./with-value-objects.md): Value object validation
- [Anti-patterns](./anti-patterns.md): Common validation mistakes
