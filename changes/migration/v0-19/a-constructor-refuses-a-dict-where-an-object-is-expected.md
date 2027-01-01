---
section: true
order: 310
checklist: migrate-data
---
## A constructor refuses a dict where an object is expected

In 0.18, a constructor or an assignment built a value object or a child entity
from a plain dict. A dict in one of these fields now raises `ValidationError`.
The message names `from_dict`:

```python
# fragment
Order(shipping_address={"city": "Pune"})
# ValidationError: {'shipping_address': ['Expected an Address object and got a dict. Build it with Address.from_dict(...).']}
```

The refusal covers
[each field that holds a value object or a child entity](../../reference/domain-elements/object-model.md#nested-dicts),
also inside a list, a set or a dict. That section lists the calls that refuse a dict.
A [process manager field](../../reference/fields/container-fields.md#in-place-changes) runs
fewer checks. A field that holds free-form JSON, such as `dict[str, Any]` or
`list[Any]`, still takes a dict.

### Who is affected { #who-passes-a-dict }

- Code that passes a request body to a constructor, as in `PlaceOrder(**payload)`,
  when the body holds a nested dict.
- A command handler that passes the plain dicts of a `list[Any]` field to a list of
  child entities, as in `Order(items=command.items)`.
- An `@apply` method, an enricher or a test that writes a nested value as a dict.
- A `default_factory` that returns a dict for a value object field.
- A call to `dao.create()`, `dao.update()` or `query.update()` that passes a dict
  for a value object field.
- Code that calls `Metadata(**data)` with the metadata dict of a stored message.

### How to migrate { #build-the-object-first }

1. Build the object where the code writes a dict by hand:

    ```python
    # fragment
    # Before
    order = Order(shipping_address={"city": "Pune"})

    # After
    order = Order(shipping_address=Address(city="Pune"))
    ```

2. Call `from_dict` on the outer class where the code receives a nested dict:

    ```python
    # fragment
    # Before
    command = PlaceOrder(**payload)

    # After
    command = PlaceOrder.from_dict(payload)
    ```

    `from_dict` builds every nested dict. See
    [`from_dict`](../../reference/domain-elements/object-model.md#from_dict) for the keys it
    refuses.

3. Add `rebuild=True` when the dict comes from `to_dict()`, as
   [Rebuild an object from `to_dict()`](#rebuild-an-object-from-to_dict) shows.

### Stored messages { #stored-messages-build-in-rebuild-mode }

Protean now builds an event or a command from its stored message in
[rebuild mode](../../reference/domain-elements/object-model.md#rebuild-mode). A stored nested dict
needs no change. A stored message raises `DeserializationError` when it has no value for a
[field that rebuild mode requires](../../reference/domain-elements/object-model.md#rebuild-mode),
such as a `timestamp()` field or an identifier.

When you added such a field after the messages were stored, write an
[upcaster](../consume-state/event-upcasting.md) that adds the value.

A stored process manager can hold the
[dict of a value object that no longer builds](../../reference/domain-elements/element-bases.md#process-manager).
Assign a new value object to the field in a handler to replace the dict.
