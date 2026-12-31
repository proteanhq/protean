---
section: true
order: 360
checklist: migrate-data
---
## A `uuid` identity is a `UUID` object

Before 0.19, a domain with `identity_type = "uuid"` gave the added `id` the
text of a UUID. An `auto()` field annotated `uuid.UUID` already held a
`uuid.UUID` object.

The added `id` now holds a `uuid.UUID` object. An `auto()` field annotated
`str` still holds the text.
`to_dict()` and event and command payloads still write the text, so the data
Protean writes does not change.

```python
# fragment
customer = Customer(name="Jane Doe")

customer.id              # UUID('9cf4ddc4-2919-4021-bd1a-c8083b5fdda7')
customer.to_dict()["id"] # '9cf4ddc4-2919-4021-bd1a-c8083b5fdda7'
```

For a field that holds the object, the constructor and a repository's
`get()` accept the object or its text. Text that is not a UUID raises
`ValidationError`, which names the identifier field.

`_create_new()` now converts the identity as the constructor does. An
identifier annotated `uuid.UUID` gets a `UUID`, where it got text before.

The added `id` takes its form from the active domain's `identity_type`. On
an `integer` domain, a `UUID` passed as `id` now raises `ValidationError`, as
[An `integer` identity is an `int`](#an-integer-identity-is-an-int) describes.
Before 0.19 it became text.

### Who is affected

- **Code that compares a `uuid` identity with text**: A `UUID` never equals
  its text, so `customer.id == "9cf4ddc4-..."` is now `False`. Compare with
  `str(customer.id)` or with a `UUID`.
- **Code that uses the identity as a dict key or in a set beside text**:
  Convert the text with `uuid.UUID(...)`, or the identity with `str(...)`.
- **Code that passes the identity where text is required**, such as string
  concatenation or a library that checks for `str`: Pass `str(customer.id)`.
- **Code that passes the identity to a field annotated `str`** on an event, a
  command or an aggregate: That field raises `ValidationError` ("Input should be
  a valid string"). Annotate the field `uuid.UUID`, or pass `str(customer.id)`.
- **Code that catches `ObjectNotFoundError` from `get()`**, for example to
  return HTTP 404: `get("not-a-uuid")` and `get(5)` now raise
  `ValidationError`, and `get_or_none("not-a-uuid")` raises it too. Catch
  `ValidationError` as well, or check the text with `uuid.UUID(...)` first.
- **Stored identities that are not lower-case UUID text**: Upper-case UUID
  text, or UUID text without hyphens, from an `id` you passed. `get()` turns
  the text into a `UUID`, and Elasticsearch and the event store then look up
  the lower-case text, so they miss such a document or stream. A stored `id`
  that is not a UUID, such as `"ORD-1"`, makes `get("ORD-1")` raise
  `ValidationError`, and loading its row raises it too. SQLite and PostgreSQL
  store the identity in a UUID column and are unaffected. Before you
  upgrade, rewrite each such identity as lower-case UUID text, or set
  `identity_type = "string"`.
- **Code that builds or loads objects outside a domain context**: The added
  `id` keeps the type of the value it is given there, so text stays text. Build and load
  objects inside `domain.domain_context()`.
