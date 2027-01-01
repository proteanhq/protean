# Identity

Applies to: DDD · CQRS · Event Sourcing

Every aggregate and entity has one identity field. [Creating Identities Early](https://docs.proteanhq.com/dev/patterns/creating-identities-early/index.md) explains why Protean generates its value when the object is created, and the [Identity guide](https://docs.proteanhq.com/dev/guides/domain-definition/identity/index.md) shows how to set it up.

## Strategies

[`identity_strategy`](https://docs.proteanhq.com/dev/reference/configuration/#identity_strategy) names what produces the value of an `auto()` field and of the added `id`.

| Strategy   | What produces the value                                                                                                                                     |
| ---------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `uuid`     | Protean calls `uuid.uuid4()`.                                                                                                                               |
| `function` | Protean calls the function passed as [`identity_function`](https://docs.proteanhq.com/dev/reference/domain-elements/domain-constructor/#identity_function). |

To use another function for one identifier, declare it with `field(identifier=True, default_factory=...)`. Protean then calls that function in place of the strategy.

## Identity types

[`identity_type`](https://docs.proteanhq.com/dev/reference/configuration/#identity_type) names the type of a generated value. The table shows the Python value that each declaration holds under the `uuid` strategy.

| Type      | Added `id`  | `auto()` field, by annotation         | `to_dict()` and message payloads |
| --------- | ----------- | ------------------------------------- | -------------------------------- |
| `string`  | `str`       | `str`: `str`                          | Text                             |
| `integer` | `int`       | `int`: `int`                          | A number                         |
| `uuid`    | `uuid.UUID` | `uuid.UUID`: `uuid.UUID` `str`: `str` | Text                             |

Under `uuid`, the added `id` of this aggregate is a `uuid.UUID`, and `to_dict()` writes it as text:

```
from protean import Aggregate, Domain

domain = Domain(name="People", config={"identity_type": "uuid"})


class Person(Aggregate):
    name: str
```

```
In [1]: person = Person(name="Jane Doe")

In [2]: person.id
Out[2]: UUID('9cf4ddc4-2919-4021-bd1a-c8083b5fdda7')

In [3]: person.to_dict()
Out[3]: {'name': 'Jane Doe', 'id': '9cf4ddc4-2919-4021-bd1a-c8083b5fdda7', '_version': -1}
```

On a concrete element, `Domain.init()` accepts only the `auto()` annotations that the table lists for the domain's type. On an abstract element, it accepts `str`, `int` and `uuid.UUID` under every type. Any other annotation raises `IncorrectUsageError` when Protean creates the class, or `ConfigurationError` from `Domain.init()`.

Under the `function` strategy, the function has to return a value of the configured type. Under `string`, `Domain.init()` raises `ConfigurationError` for a concrete aggregate, entity or database-backed projection that relies on the added `id`. In every other case, the added `id` treats the returned value as it treats [a passed `id`](#automatic-identity-field). Under `integer`, it converts digit text to an `int` and raises `ValidationError` for any other value that is not an `int`. Under `string`, a value of another type can stay as it is. Pydantic validates the value against the annotation of an `auto()` field.

An adapter with a native UUID column, such as PostgreSQL, stores a `uuid` identity in that column. An `integer` identity on a SQL provider has a limit that [`identity_type`](https://docs.proteanhq.com/dev/reference/configuration/#identity_type) describes.

On the `uuid` strategy, each identifier below gets a `VARCHAR(36)` column when it has no `max_length`:

- the added `id`, on the `string` identity type
- an `auto()` identifier annotated `str`

When the caller passes such an identifier a value over 36 characters, the constructor and `_create_new()` raise `ValidationError`. Declare a `max_length` to accept longer values. The settings of the domain that holds the class decide the limit. The limit also covers a cache-backed projection, which has no column, and an element whose custom database model declares a wider column. An integer counts by the characters of its text, a minus sign included. `model_json_schema()` on the class lists no `maxLength` for the limit.

A projector runs the check when it builds a projection. When a stored event gives the projection a longer identifier, a rebuild logs the error, counts the event as skipped and continues.

The limit does not apply to these values:

- a value that Protean loads from a database, a cache or a snapshot
- a value that an `@apply` handler gives to its own aggregate or to a child of that aggregate

On a SQL provider, the column of a link, such as a child's `order_id`, takes the type of the identifier it points to. On MySQL and MariaDB, the link to a string identifier also takes its length. On the other databases, the link to a string identifier has no length.

### Automatic identity field

When no field sets `identifier=True`, Protean adds a field named `id`. The constructor converts a value the caller passes for it, by the `identity_type` of the active domain:

| Type      | What the constructor does with a passed `id`                                                                                                     |
| --------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| `string`  | Turns a `uuid.UUID` into text.                                                                                                                   |
| `integer` | Turns digit text into an `int`. Raises `ValidationError` for any other value that is not an `int`, such as a `bool`, a `float` or a `uuid.UUID`. |
| `uuid`    | Turns UUID text into a `uuid.UUID`. Raises `ValidationError` for any other value that is not a `uuid.UUID`.                                      |

An `auto()` identifier annotated `uuid.UUID` takes the same values. A repository's `get()` converts its argument as the constructor does. The `ValidationError` names the identifier field.

Digit text holds the digits 0 to 9, with an optional minus sign in front. `"42"` becomes `42`, and `"007"` becomes `7`. Text with a space, a plus sign or an underscore raises `ValidationError`.

Under `integer`, the copy of `id` in a fact event of the domain follows the same rule. A fact event that another domain owns keeps the value it is given.

A repository's `get()` converts its argument as the constructor does. Under `uuid`, it accepts the object or its text. Under `integer`, it accepts the `int` or its digit text. Any other value except `None` raises `ValidationError` under both types.

Under `integer`, these lookups convert digit text to an `int` in a filter on `id`, or on the link to that `id` that a child entity holds:

| Lookup                            | What it converts        |
| --------------------------------- | ----------------------- |
| `exact`, `gt`, `gte`, `lt`, `lte` | The value.              |
| `in`, `any`, `overlap`            | Each value in the list. |

Every other lookup passes the text to the provider unchanged. A SQL provider raises an error for `any` and `overlap` on these fields.

Saving an object whose link holds digit text stores the `int`.

Under `uuid`, compare the identity with a `uuid.UUID`, or compare `str(obj.id)` with text. Under `integer`, compare it with an `int`.

Build and load objects inside `domain.domain_context()`. Outside a domain context, the added `id` keeps the type of the value it is given.

## Declarations that generate a value

| Declaration                                   | Value when the caller passes none                        |
| --------------------------------------------- | -------------------------------------------------------- |
| Added `id`                                    | Generated                                                |
| `auto()`                                      | Generated                                                |
| `field(identifier=True)`                      | None generated: the constructor raises `ValidationError` |
| `field(identifier=True, default_factory=...)` | The return value of the factory                          |

`_create_new()` calls the `default_factory` of the identifier. Of the other factories, it calls `list`, `set` and `dict` alone. A field with any other factory, such as `default_factory=lambda: []`, stays `None`.

## Errors

| Exception             | When it occurs                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `NotSupportedError`   | Two or more fields on the same aggregate are declared `identifier=True`, or a projection declares an identifier under a base that holds the added `id`. The message for two fields is `Multiple identifier fields found in entity Order. Only one identifier field is allowed.` Enforce uniqueness across several attributes in the repository or a domain service.                                                                                                  |
| `ValidationError`     | The constructor gets no value for an identifier that generates none, such as `field(identifier=True)` with no `default_factory`. `_create_new()` raises it too.                                                                                                                                                                                                                                                                                                      |
| `IncorrectUsageError` | A `field(identifier=True)` identifier is annotated with a type other than `str`, `int` or `uuid.UUID`, accepts `None`, or sets a `default`. Raised when the class is created.                                                                                                                                                                                                                                                                                        |
| `IncorrectUsageError` | On a concrete aggregate, entity or database-backed projection, a `str` identifier declared with `field()`, or with `auto()` on the `function` strategy, has no `max_length`. Raised at registration, and again by `Domain.init()`.                                                                                                                                                                                                                                   |
| `ValidationError`     | The caller passes a value over 36 characters to an identifier that Protean stores as UUID text and that has no `max_length`, such as the added `id` on the `string` identity type. Declare the identifier with a `max_length`.                                                                                                                                                                                                                                       |
| `IncorrectUsageError` | `_create_new()` runs on an aggregate with a Pydantic `@field_validator` or `@validator` that names the identifier or `"*"`, or with a `model_config` that differs from the one Protean sets. An inherited validator or setting counts. Check the identity with `field(validators=[...])`, or with `auto(identifier=True, validators=[...])` if Protean generates it. To change the identity, normalize it in a factory method before you pass it to `_create_new()`. |
| `IncorrectUsageError` | An aggregate, an entity or a projection declares a field named `id` without `identifier=True`. Mark `id` with `identifier=True`, or rename the field. Raised when the class is created.                                                                                                                                                                                                                                                                              |
| `ConfigurationError`  | The domain's `identity_strategy` is `"function"` and `Domain(...)` gets no `identity_function`, even when every identifier has a `default_factory`. Raised by `Domain.init()`.                                                                                                                                                                                                                                                                                       |
| `ConfigurationError`  | `Domain(...)` gets an `identity_function`, but the domain's `identity_strategy` is not `"function"`. Raised by `Domain.init()`.                                                                                                                                                                                                                                                                                                                                      |
| `ConfigurationError`  | An unknown `identity_strategy` or `identity_type` value is set in configuration.                                                                                                                                                                                                                                                                                                                                                                                     |
| `ConfigurationError`  | A concrete aggregate, entity or database-backed projection relies on the added `id` on the `function` strategy with the `string` identity type. Raised by `Domain.init()`.                                                                                                                                                                                                                                                                                           |
| `ConfigurationError`  | On a SQL provider, a generated identifier gets an `integer` identity under the `uuid` strategy. Raised by `Domain.init()`.                                                                                                                                                                                                                                                                                                                                           |
