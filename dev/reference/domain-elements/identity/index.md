# Identity

Applies to: DDD · CQRS · Event Sourcing

Protean generates identities close to the point of element creation. Generating an identity at the point of creation is a best practice as it ensures consistency, aligns with domain rules, simplifies logic, and supports distributed systems.

Protean requires every element to satisfy all its invariants from the moment you create it, and generating identities on element creation helps meet this requirement.

## Configuration

Identity options are specified at the Domain level with [configuration attributes](https://docs.proteanhq.com/dev/reference/configuration/#identity_strategy). Protean uses the identity strategy and the identity type together to generate identity values.

```
# domain.toml
identity_strategy = "uuid"
identity_type = "string"
```

### Strategy

The strategy for generating identity values.

Since aggregates are essentially consistency boundaries, it is best to generate identities without external dependencies. UUIDs are the best mechanism to accomplish this without a central coordinating system, and are especially useful in distributed systems.

The following strategies are supported for identity generation:

- **uuid**: Identity is a uuid4 identifier. This is the default and preferred strategy.
- **function**: Protean calls a function to generate identity values. You supply the function as [`identity_function`](https://docs.proteanhq.com/dev/reference/domain-elements/domain-constructor/#identity_function) when you construct the domain object.

### Type

The type of the generated identity value. Supported identity types are `integer`, `string`, and `uuid`. Default is `string`.

- **`string`**: Everything that is castable to a string value is accepted. So UUIDs, integers, and string values like `user-234232234` are allowed.
- **`integer`**: Anything that is castable to an integer is accepted. Strings like `1` are allowed. So are UUIDs because they can be represented as integer values. A SQL provider cannot store a UUID's 128-bit integer, so on SQL an `integer` identity needs the `function` strategy or an identifier declared as `field(identifier=True, default_factory=...)` (see [`identity_type`](https://docs.proteanhq.com/dev/reference/configuration/#identity_type)).

```
In [1]: import uuid

In [2]: uuid.uuid4().int
Out[2]: 154702789254628181204690697941965130883
```

- **`uuid`**: The added `id` and an `auto()` field annotated `uuid.UUID` hold a `uuid.UUID` object in Python. An `auto()` field annotated `str`, an `Auto` field and an `Identifier` field hold the UUID's text. `to_dict()`, event and command payloads write the text. For a field that holds the object, a constructor and a repository's `get()` accept the object or its text, and text that is not a UUID raises `ValidationError`. Compare an identity with a `UUID` or with `str(obj.id)`. Adapters that support a native UUID column store the identity as a UUID. For example, PostgreSQL has a built-in `UUID` data type (a 128-bit value, typically shown as a 36-character string), and the SQLAlchemy adapter maps this type to it for storage and indexing.

Note

Identity Strategy and Identity Type values have to be configured to work together. For example, the configured `identity_function` has to return values that match the type configured in `identity_type`.

An `auto()` field reads `identity_strategy` and `identity_type` whenever it generates a value. It reads `identity_function` under the `function` strategy. `Domain.init()` checks the field's annotation against `identity_type`: `str` fits `string`, `int` fits `integer`, and `uuid.UUID` or `str` fits `uuid`. Pydantic validates the generated value against the annotation.

## Fields

Protean holds identity values in `auto()` declarations and in `Auto` and `Identifier` fields.

When the caller passes no value, Protean generates one for an `Auto` field and for an `Identifier(identifier=True)` field. A field with a `default` or a `default_factory` takes its default instead. A plain `Identifier()` with no default holds `None`. `Identifier` takes no `identity_*` options.

Each entity and aggregate in Protean has to have a unique identity field. A field can be designated as the identity by setting `identifier=True` in its properties.

```
from protean import Aggregate, Domain
from protean.fields import Auto, String

domain = Domain()


class User(Aggregate):
    user_id: Auto(identifier=True)
    name: String(required=True)
```

```
In [1]: from protean.utils.reflection import attributes, declared_fields, id_field

In [2]: list(declared_fields(User))
Out[2]: ['user_id', 'name']

In [3]: id_field(User).field_name
Out[3]: 'user_id'

In [4]: list(attributes(User))
Out[4]: ['user_id', 'name', '_version']

In [5]: user = User(name="John Doe")

In [6]: user.to_dict()
Out[6]: {'user_id': '9cf4ddc4-2919-4021-bd1a-c8083b5fdda7', 'name': 'John Doe', '_version': -1}
```

### Automatic Identity field

When no field sets `identifier=True`, Protean adds a field named `id` to the entity. Under the `uuid` strategy, the value it generates is a `str` under `identity_type = "string"`, an `int` under `"integer"` and a `uuid.UUID` under `"uuid"`. Protean converts a value the caller passes: UUID text becomes a `uuid.UUID` under `"uuid"`, and a `uuid.UUID` becomes text under `"string"`. Under `"integer"` the value keeps its type.

```
from protean import Aggregate, Domain
from protean.fields import String

domain = Domain()


class Person(Aggregate):
    name: String(required=True, min_length=2, max_length=50, sanitize=True)
```

```
In [1]: from protean.utils.reflection import declared_fields, id_field

In [2]: list(declared_fields(Person))
Out[2]: ['name', 'id']

In [3]: id_field(Person).field_name
Out[3]: 'id'
```

### No Composite keys

Protean does not support composite keys. A `NotSupportedError` is thrown when multiple identifier fields are found.

```
In [9]: from protean import Aggregate

In [10]: from protean.fields import Auto, Identifier

In [11]: class Order(Aggregate):
    ...:     order_id = Auto(identifier=True)
    ...:     customer_id = Identifier(identifier=True)
    ...:
---------------------------------------------------------------------------
...
NotSupportedError: {'_entity': ['Multiple identifier fields found in entity Order. Only one identifier field is allowed.']}
```

## Element-level Identity Customization

The identity of an aggregate or entity element can be customized by explicit configuration of an `Auto` or `Identifier`:

```
import time

from protean import Aggregate, Domain
from protean.fields import Auto, String

domain = Domain()


def gen_id():  # (1)
    return int(time.time() * 1000)


class User(Aggregate):
    user_id: Auto(
        identifier=True,
        identity_strategy="function",  # (2)
        identity_function=gen_id,
        identity_type="integer",
    )
    name: String(required=True)
```

1. A custom function that generates identity in the form of epoch time
1. Arguments to `Auto` field control how the identity is generated.

```
In [1]: user = User(name="John Doe")

In [2]: user.to_dict()
Out[2]: {'user_id': '1718139167980', 'name': 'John Doe', '_version': -1}
```

The function returns an integer, and the `Auto` field holds it as a string of digits.
